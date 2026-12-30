\set VERBOSITY terse
\set SHOW_CONTEXT never
\getenv migration_sha256 GITLAB_VECTOR_MIGRATION_SHA256
BEGIN;
SELECT pg_advisory_xact_lock(hashtext('enterprise.vector_build'));
SELECT set_config('enterprise.vector_migration_hash', :'migration_sha256', true) AS hash \gset
CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;
DO $$
BEGIN
    IF EXISTS (SELECT FROM enterprise.schema_migrations WHERE version = 2
        AND file_sha256 <> current_setting('enterprise.vector_migration_hash')) THEN
        RAISE EXCEPTION 'Migration 002 checksum differs from the applied file';
    END IF;
END $$;
CREATE SCHEMA IF NOT EXISTS retrieval AUTHORIZATION bootstrap_admin;
REVOKE ALL ON SCHEMA retrieval FROM PUBLIC;
CREATE TABLE IF NOT EXISTS retrieval.models (
    model_id text PRIMARY KEY,
    snapshot_sha256 text NOT NULL CHECK (snapshot_sha256 ~ '^[0-9a-f]{64}$'),
    model_sha256 text NOT NULL CHECK (model_sha256 ~ '^[0-9a-f]{64}$'),
    rows_indexed integer NOT NULL CHECK (rows_indexed >= 0),
    indexed_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE IF NOT EXISTS retrieval.document_embeddings (
    model_id text NOT NULL REFERENCES retrieval.models,
    item_id bigint NOT NULL REFERENCES enterprise.knowledge_items,
    content_hash text CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    projection_hash text NOT NULL CHECK (projection_hash ~ '^[0-9a-f]{64}$'),
    embedding public.vector(384) NOT NULL,
    PRIMARY KEY (model_id, item_id)
);
GRANT USAGE ON SCHEMA retrieval TO app_user;
GRANT SELECT ON ALL TABLES IN SCHEMA retrieval TO app_user;
INSERT INTO enterprise.schema_migrations (version, file_sha256)
VALUES (2, :'migration_sha256') ON CONFLICT (version) DO NOTHING;
COMMIT;
