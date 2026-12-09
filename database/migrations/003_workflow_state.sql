\set VERBOSITY terse
\set SHOW_CONTEXT never
\getenv migration_hash GITLAB_WORKFLOW_MIGRATION_SHA256
\getenv workflow_verifier GITLAB_WORKFLOW_VERIFIER
BEGIN;
SELECT pg_advisory_xact_lock(hashtext('enterprise.workflow_state'));
SELECT set_config('enterprise.workflow_migration_hash', :'migration_hash', true) AS ignored \gset
DO $$
BEGIN
    IF EXISTS (SELECT FROM enterprise.schema_migrations WHERE version = 3
        AND file_sha256 <> current_setting('enterprise.workflow_migration_hash')) THEN
        RAISE EXCEPTION 'Migration 003 checksum differs from the applied file';
    END IF;
END $$;
SELECT 'CREATE ROLE workflow_runtime LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS'
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'workflow_runtime') \gexec
ALTER ROLE workflow_runtime PASSWORD :'workflow_verifier';
CREATE SCHEMA IF NOT EXISTS workflow AUTHORIZATION bootstrap_admin;
REVOKE ALL ON SCHEMA workflow FROM PUBLIC;
CREATE TABLE IF NOT EXISTS workflow.drafts (
    action_id uuid PRIMARY KEY,
    payload jsonb NOT NULL,
    payload_sha256 text NOT NULL CHECK (payload_sha256 ~ '^[0-9a-f]{64}$'),
    external_requested boolean NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz NOT NULL DEFAULT clock_timestamp() + interval '15 minutes',
    approved_at timestamptz
);
CREATE OR REPLACE FUNCTION workflow.save_draft(action_key uuid, draft jsonb, digest text, external boolean)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, workflow AS $$
BEGIN
    PERFORM pg_advisory_xact_lock(hashtext('enterprise.workflow_drafts'));
    IF (SELECT count(*) FROM workflow.drafts WHERE expires_at > clock_timestamp()) >= 100 THEN
        RAISE EXCEPTION 'Local draft queue is full';
    END IF;
    INSERT INTO workflow.drafts (action_id, payload, payload_sha256, external_requested)
    VALUES (action_key, draft, digest, external);
    RETURN jsonb_build_object('action_id', action_key, 'payload', draft, 'payload_sha256', digest,
                              'status', 'awaiting_local_approval', 'external_requested', external,
                              'external_execution', 'disabled');
END $$;
CREATE OR REPLACE FUNCTION workflow.approve_draft(action_key uuid, digest text)
RETURNS jsonb LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, workflow AS $$
    UPDATE workflow.drafts SET approved_at = coalesce(approved_at, clock_timestamp())
    WHERE action_id = action_key AND payload_sha256 = digest AND expires_at > clock_timestamp()
    RETURNING jsonb_build_object('action_id', action_id, 'payload_sha256', payload_sha256,
        'status', 'approved_for_local_use', 'external_execution', 'disabled', 'approved_at', approved_at)
$$;
REVOKE ALL ON FUNCTION workflow.save_draft(uuid,jsonb,text,boolean) FROM PUBLIC;
REVOKE ALL ON FUNCTION workflow.approve_draft(uuid,text) FROM PUBLIC;
GRANT CONNECT ON DATABASE enterprise_knowledge TO workflow_runtime;
GRANT USAGE ON SCHEMA workflow TO workflow_runtime;
GRANT EXECUTE ON FUNCTION workflow.save_draft(uuid,jsonb,text,boolean) TO workflow_runtime;
GRANT EXECUTE ON FUNCTION workflow.approve_draft(uuid,text) TO workflow_runtime;
INSERT INTO enterprise.schema_migrations (version, file_sha256) VALUES (3, :'migration_hash')
ON CONFLICT (version) DO NOTHING;
COMMIT;
