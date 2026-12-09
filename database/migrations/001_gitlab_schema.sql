\set VERBOSITY terse
\set SHOW_CONTEXT never
BEGIN;
SELECT pg_advisory_xact_lock(hashtext('enterprise.phase_5'));
CREATE SCHEMA IF NOT EXISTS enterprise AUTHORIZATION bootstrap_admin;
CREATE TABLE IF NOT EXISTS enterprise.schema_migrations (
    version integer PRIMARY KEY,
    file_sha256 text NOT NULL CHECK (file_sha256 ~ '^[0-9a-f]{64}$'),
    applied_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
SELECT set_config('enterprise.migration_sha256', :'migration_sha256', true) AS hash \gset
DO $migration$
BEGIN
    IF EXISTS (SELECT 1 FROM enterprise.schema_migrations WHERE version = 1
               AND file_sha256 <> current_setting('enterprise.migration_sha256')) THEN
        RAISE EXCEPTION 'Migration 001 already exists with a different checksum';
    END IF;
END
$migration$;
SELECT NOT EXISTS (SELECT FROM enterprise.schema_migrations WHERE version = 1) AS apply_migration \gset
\if :apply_migration

CREATE ROLE knowledge_loader NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
REVOKE ALL ON SCHEMA enterprise FROM PUBLIC;

CREATE TABLE enterprise.sources (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_key text NOT NULL UNIQUE,
    url text NOT NULL,
    source_type text NOT NULL,
    license text
);
CREATE TABLE enterprise.ingestion_runs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_id bigint NOT NULL REFERENCES enterprise.sources,
    snapshot_id text NOT NULL,
    snapshot_sha256 text NOT NULL CHECK (snapshot_sha256 ~ '^[0-9a-f]{64}$'),
    started_at timestamptz NOT NULL,
    finished_at timestamptz NOT NULL,
    status text NOT NULL CHECK (status IN ('loaded', 'unavailable')),
    parameters jsonb NOT NULL,
    counts jsonb NOT NULL,
    UNIQUE (source_id, snapshot_id),
    CHECK (finished_at >= started_at)
);
CREATE TABLE enterprise.projects (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    gitlab_project_id bigint NOT NULL UNIQUE,
    path text NOT NULL UNIQUE,
    web_url text NOT NULL
);
CREATE TABLE enterprise.contributors (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    gitlab_user_id bigint NOT NULL UNIQUE,
    contributor_key text NOT NULL UNIQUE,
    public_username text NOT NULL,
    public_profile_url text NOT NULL
);
CREATE TABLE enterprise.knowledge_items (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_id bigint NOT NULL REFERENCES enterprise.sources,
    project_id bigint REFERENCES enterprise.projects,
    source_key text NOT NULL UNIQUE,
    kind text NOT NULL CHECK (kind IN ('handbook','product_docs','incident','incident_review','issue','merge_request','note')),
    title text,
    body text,
    canonical_url text NOT NULL,
    source_url text NOT NULL,
    source_version text,
    fetched_at timestamptz,
    content_hash text CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    raw_metadata jsonb NOT NULL,
    search_document tsvector GENERATED ALWAYS AS (
        to_tsvector('simple'::regconfig, coalesce(title, '') || ' ' || coalesce(body, ''))
    ) STORED
);
CREATE TABLE enterprise.documents (
    item_id bigint PRIMARY KEY REFERENCES enterprise.knowledge_items,
    file_path text NOT NULL,
    department text,
    language text,
    commit_sha text NOT NULL CHECK (commit_sha ~ '^[0-9a-f]{40}$'),
    headings jsonb NOT NULL CHECK (jsonb_typeof(headings) = 'array')
);
CREATE TABLE enterprise.issues (
    item_id bigint PRIMARY KEY REFERENCES enterprise.knowledge_items,
    project_id bigint NOT NULL REFERENCES enterprise.projects,
    iid bigint NOT NULL,
    global_id bigint NOT NULL UNIQUE,
    author_id bigint REFERENCES enterprise.contributors,
    state text,
    created_at timestamptz,
    updated_at timestamptz,
    closed_at timestamptz,
    issue_type text,
    UNIQUE (project_id, iid)
);
CREATE TABLE enterprise.incidents (
    issue_item_id bigint PRIMARY KEY REFERENCES enterprise.issues,
    severity text,
    classification_evidence jsonb NOT NULL,
    documented_root_cause text,
    corrective_actions jsonb
);
CREATE TABLE enterprise.merge_requests (
    item_id bigint PRIMARY KEY REFERENCES enterprise.knowledge_items,
    project_id bigint NOT NULL REFERENCES enterprise.projects,
    iid bigint NOT NULL,
    global_id bigint NOT NULL UNIQUE,
    author_id bigint REFERENCES enterprise.contributors,
    state text,
    created_at timestamptz,
    updated_at timestamptz,
    closed_at timestamptz,
    merged_at timestamptz,
    merge_status text,
    detailed_merge_status text,
    draft boolean,
    UNIQUE (project_id, iid)
);
CREATE TABLE enterprise.notes (
    item_id bigint PRIMARY KEY REFERENCES enterprise.knowledge_items,
    parent_item_id bigint NOT NULL REFERENCES enterprise.knowledge_items,
    external_note_id bigint NOT NULL,
    author_id bigint REFERENCES enterprise.contributors,
    created_at timestamptz,
    system_note boolean,
    UNIQUE (parent_item_id, external_note_id)
);
CREATE TABLE enterprise.labels (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id bigint NOT NULL REFERENCES enterprise.projects,
    name text COLLATE "C" NOT NULL,
    UNIQUE (project_id, name)
);
CREATE TABLE enterprise.item_labels (
    item_id bigint NOT NULL REFERENCES enterprise.knowledge_items,
    label_id bigint NOT NULL REFERENCES enterprise.labels,
    PRIMARY KEY (item_id, label_id)
);
CREATE TABLE enterprise.teams (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    documented_name text NOT NULL,
    source_item_id bigint NOT NULL REFERENCES enterprise.knowledge_items,
    description text,
    UNIQUE (documented_name, source_item_id)
);
CREATE TABLE enterprise.item_contributors (
    item_id bigint NOT NULL REFERENCES enterprise.knowledge_items,
    contributor_id bigint NOT NULL REFERENCES enterprise.contributors,
    role text NOT NULL CHECK (role IN ('author', 'assignee', 'reviewer', 'closer', 'merger')),
    evidence_item_id bigint NOT NULL REFERENCES enterprise.knowledge_items,
    source_field text NOT NULL,
    evidence jsonb NOT NULL,
    PRIMARY KEY (item_id, contributor_id, role)
);
CREATE TABLE enterprise.entity_relationships (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    from_item_id bigint NOT NULL REFERENCES enterprise.knowledge_items,
    to_item_id bigint REFERENCES enterprise.knowledge_items,
    target_source_key text NOT NULL,
    relation_type text NOT NULL CHECK (relation_type IN ('explicit_product_reference', 'explicit_document_link')),
    evidence_item_id bigint NOT NULL REFERENCES enterprise.knowledge_items,
    verification_status text NOT NULL CHECK (verification_status IN ('explicit_link', 'exact_url_match')),
    evidence_url text NOT NULL,
    evidence jsonb NOT NULL,
    description_line integer CHECK (description_line > 0),
    UNIQUE (from_item_id, target_source_key, relation_type, evidence_url)
);
CREATE TABLE enterprise.document_chunks (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    item_id bigint NOT NULL REFERENCES enterprise.knowledge_items,
    chunk_index integer NOT NULL CHECK (chunk_index >= 0),
    heading_path jsonb NOT NULL CHECK (jsonb_typeof(heading_path) = 'array'),
    body text NOT NULL,
    token_count integer NOT NULL CHECK (token_count >= 0),
    content_hash text NOT NULL CHECK (content_hash ~ '^[0-9a-f]{64}$'),
    UNIQUE (item_id, chunk_index)
);

CREATE INDEX knowledge_items_source ON enterprise.knowledge_items (source_id);
CREATE INDEX knowledge_items_kind_fetched ON enterprise.knowledge_items (kind, fetched_at);
CREATE INDEX knowledge_items_search ON enterprise.knowledge_items USING gin (search_document);
CREATE INDEX issues_state_created ON enterprise.issues (state, created_at);
CREATE INDEX issues_updated ON enterprise.issues (updated_at);
CREATE INDEX incidents_severity ON enterprise.incidents (severity);
CREATE INDEX merge_requests_state_created ON enterprise.merge_requests (state, created_at);
CREATE INDEX merge_requests_merged ON enterprise.merge_requests (merged_at);
CREATE INDEX entity_relationships_target ON enterprise.entity_relationships (to_item_id);
CREATE INDEX item_labels_reverse ON enterprise.item_labels (label_id, item_id);
CREATE INDEX item_contributors_reverse ON enterprise.item_contributors (contributor_id, item_id);

GRANT USAGE ON SCHEMA enterprise TO app_user, knowledge_loader;
GRANT SELECT ON ALL TABLES IN SCHEMA enterprise TO app_user, knowledge_loader;
GRANT INSERT, UPDATE ON enterprise.sources, enterprise.ingestion_runs, enterprise.projects,
    enterprise.contributors, enterprise.knowledge_items, enterprise.documents, enterprise.issues,
    enterprise.incidents, enterprise.merge_requests, enterprise.labels, enterprise.item_labels,
    enterprise.item_contributors, enterprise.entity_relationships TO knowledge_loader;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA enterprise TO knowledge_loader;
GRANT TEMPORARY ON DATABASE enterprise_knowledge TO knowledge_loader;

INSERT INTO enterprise.schema_migrations (version, file_sha256) VALUES (1, :'migration_sha256');
\echo 'Applied migration 001'
\else
\echo 'Migration 001 already applied with the same checksum'
\endif
COMMIT;
