\set VERBOSITY terse
\set SHOW_CONTEXT never
BEGIN;
SET LOCAL client_min_messages = warning;
SELECT pg_advisory_xact_lock(hashtext('enterprise.phase_5'));
SET LOCAL ROLE knowledge_loader;
SET LOCAL search_path = pg_catalog, enterprise;
SELECT set_config('enterprise.snapshot_hash', :'snapshot_sha256', true) AS snapshot_hash,
       set_config('enterprise.snapshot_id', :'snapshot_id', true) AS snapshot_id,
       set_config('enterprise.expected_counts', :'snapshot_counts', true) AS expected_counts,
       set_config('enterprise.migration_hash', :'migration_sha256', true) AS migration_hash \gset
DO $preflight$
BEGIN
    IF NOT EXISTS (SELECT FROM schema_migrations WHERE version = 1
                   AND file_sha256 = current_setting('enterprise.migration_hash')) THEN
        RAISE EXCEPTION 'Apply migration 001 before loading';
    END IF;
    IF EXISTS (
        SELECT FROM ingestion_runs
        WHERE snapshot_id <> current_setting('enterprise.snapshot_id')
           OR snapshot_sha256 <> current_setting('enterprise.snapshot_hash')
    ) THEN
        RAISE EXCEPTION 'This phase accepts only the already pinned snapshot';
    END IF;
    IF (SELECT count(*) FROM ingestion_runs) NOT IN (0, 7)
       OR (NOT EXISTS (SELECT FROM ingestion_runs) AND EXISTS (SELECT FROM knowledge_items)) THEN
        RAISE EXCEPTION 'Unexpected partial load or pre-existing items';
    END IF;
END
$preflight$;
SELECT NOT EXISTS (SELECT FROM ingestion_runs) AS load_snapshot \gset
\if :load_snapshot

CREATE TEMP TABLE stg_items (payload jsonb NOT NULL) ON COMMIT DROP;
CREATE TEMP TABLE stg_people (payload jsonb NOT NULL) ON COMMIT DROP;
CREATE TEMP TABLE stg_roles (payload jsonb NOT NULL) ON COMMIT DROP;
CREATE TEMP TABLE stg_links (payload jsonb NOT NULL) ON COMMIT DROP;
-- JSON escapes these two control characters. CSV mode preserves JSON backslashes.
\copy stg_items FROM 'data/processed/phase_3_gitlab/items.jsonl' WITH (FORMAT csv, DELIMITER E'\x01', QUOTE E'\x02', ESCAPE E'\x02', ENCODING 'UTF8')
\copy stg_people FROM 'data/processed/phase_3_gitlab/contributors.jsonl' WITH (FORMAT csv, DELIMITER E'\x01', QUOTE E'\x02', ESCAPE E'\x02', ENCODING 'UTF8')
\copy stg_roles FROM 'data/processed/phase_3_gitlab/item_contributors.jsonl' WITH (FORMAT csv, DELIMITER E'\x01', QUOTE E'\x02', ESCAPE E'\x02', ENCODING 'UTF8')
\copy stg_links FROM 'data/processed/phase_3_gitlab/relationships.jsonl' WITH (FORMAT csv, DELIMITER E'\x01', QUOTE E'\x02', ESCAPE E'\x02', ENCODING 'UTF8')

DO $staging$
BEGIN
    IF jsonb_build_object(
        'items', (SELECT count(*) FROM stg_items),
        'contributors', (SELECT count(*) FROM stg_people),
        'item_contributors', (SELECT count(*) FROM stg_roles),
        'relationships', (SELECT count(*) FROM stg_links)
    ) <> current_setting('enterprise.expected_counts')::jsonb THEN
        RAISE EXCEPTION 'Staged row counts differ from the Phase 3 manifest';
    END IF;
END
$staging$;

INSERT INTO sources (source_key, url, source_type, license) VALUES
    ('handbook', 'https://handbook.gitlab.com/', 'repository_markdown', 'CC BY-SA 4.0'),
    ('product_docs', 'https://docs.gitlab.com/', 'repository_markdown', 'CC BY-SA 4.0'),
    ('incident', 'https://gitlab.com/gitlab-com/gl-infra/production/-/issues', 'issues_api', NULL),
    ('incident_review', 'https://gitlab.com/gitlab-com/gl-infra/production/-/issues', 'issues_api', NULL),
    ('issue', 'https://gitlab.com/gitlab-org/gitlab/-/issues', 'issues_api', NULL),
    ('merge_request', 'https://gitlab.com/gitlab-org/gitlab/-/merge_requests', 'merge_requests_api', NULL),
    ('note', 'https://docs.gitlab.com/api/notes/', 'notes_api', NULL)
ON CONFLICT (source_key) DO NOTHING;

INSERT INTO projects (gitlab_project_id, path, web_url) VALUES
    (7444821, 'gitlab-com/gl-infra/production', 'https://gitlab.com/gitlab-com/gl-infra/production'),
    (278964, 'gitlab-org/gitlab', 'https://gitlab.com/gitlab-org/gitlab')
ON CONFLICT (gitlab_project_id) DO NOTHING;

INSERT INTO contributors (gitlab_user_id, contributor_key, public_username, public_profile_url)
SELECT (payload->>'gitlab_user_id')::bigint, payload->>'contributor_key',
       payload->>'public_username', payload->>'public_profile_url'
FROM stg_people
ON CONFLICT (gitlab_user_id) DO NOTHING;

INSERT INTO knowledge_items (source_id, project_id, source_key, kind, title, body, canonical_url,
                             source_url, source_version, fetched_at, content_hash, raw_metadata)
SELECT s.id, p.id, payload->>'source_key', payload->>'kind', payload->>'title', payload->>'body',
       payload->>'canonical_url', payload->>'source_url', payload->>'source_version',
       (payload->>'fetched_at_utc')::timestamptz, payload->>'content_sha256',
       payload - ARRAY['source_key','kind','title','body','canonical_url','source_url',
                       'source_version','fetched_at_utc','content_sha256']
FROM stg_items
JOIN sources s ON s.source_key = payload->>'kind'
LEFT JOIN projects p ON p.gitlab_project_id = (payload->>'project_id')::bigint
ON CONFLICT (source_key) DO NOTHING;

CREATE TEMP VIEW stg_item_fields AS
SELECT id, source_key, project_id, kind, source_version, raw_metadata,
       raw_metadata->'metadata' AS metadata
FROM knowledge_items;
CREATE TEMP VIEW stg_authors AS
SELECT payload->>'item_key' AS item_key, c.id AS author_id
FROM stg_roles JOIN contributors c ON c.contributor_key = payload->>'contributor_key'
WHERE payload->>'role' = 'author';

INSERT INTO documents (item_id, file_path, language, commit_sha, headings)
SELECT id, metadata->>'file_path', raw_metadata->>'language', source_version, raw_metadata->'headings'
FROM stg_item_fields WHERE kind IN ('handbook', 'product_docs')
ON CONFLICT (item_id) DO NOTHING;

INSERT INTO issues (item_id, project_id, iid, global_id, author_id, state, created_at,
                    updated_at, closed_at, issue_type)
SELECT k.id, k.project_id, (k.raw_metadata->>'iid')::bigint, (k.raw_metadata->>'source_id')::bigint,
       a.author_id, k.metadata->>'state', (k.metadata->>'created_at_utc')::timestamptz,
       (k.metadata->>'updated_at_utc')::timestamptz, (k.metadata->>'closed_at_utc')::timestamptz,
       k.metadata->>'issue_type'
FROM stg_item_fields k LEFT JOIN stg_authors a ON a.item_key = k.source_key
WHERE k.kind IN ('incident', 'incident_review', 'issue')
ON CONFLICT (item_id) DO NOTHING;

INSERT INTO incidents (issue_item_id, severity, classification_evidence)
SELECT k.id, k.metadata->>'severity', jsonb_build_object('issue_type', i.issue_type, 'raw_ref', k.raw_metadata->'raw_ref')
FROM stg_item_fields k JOIN issues i ON i.item_id = k.id
WHERE k.kind = 'incident' AND i.issue_type = 'incident'
ON CONFLICT (issue_item_id) DO NOTHING;

INSERT INTO merge_requests (item_id, project_id, iid, global_id, author_id, state, created_at,
                            updated_at, closed_at, merged_at, merge_status, detailed_merge_status, draft)
SELECT k.id, k.project_id, (k.raw_metadata->>'iid')::bigint, (k.raw_metadata->>'source_id')::bigint,
       a.author_id, k.metadata->>'state', (k.metadata->>'created_at_utc')::timestamptz,
       (k.metadata->>'updated_at_utc')::timestamptz, (k.metadata->>'closed_at_utc')::timestamptz,
       (k.metadata->>'merged_at_utc')::timestamptz, k.metadata->>'merge_status',
       k.metadata->>'detailed_merge_status', (k.metadata->>'draft')::boolean
FROM stg_item_fields k LEFT JOIN stg_authors a ON a.item_key = k.source_key
WHERE k.kind = 'merge_request'
ON CONFLICT (item_id) DO NOTHING;

CREATE TEMP VIEW stg_labels AS
SELECT k.id AS item_id, k.project_id, label.name COLLATE "C" AS name
FROM stg_item_fields k CROSS JOIN LATERAL jsonb_array_elements_text(
    CASE WHEN jsonb_typeof(k.metadata->'labels') = 'array' THEN k.metadata->'labels' ELSE '[]'::jsonb END
) label(name);
INSERT INTO labels (project_id, name)
SELECT DISTINCT project_id, name FROM stg_labels
ON CONFLICT (project_id, name) DO NOTHING;
INSERT INTO item_labels (item_id, label_id)
SELECT x.item_id, l.id FROM stg_labels x JOIN labels l USING (project_id, name)
ON CONFLICT (item_id, label_id) DO NOTHING;

INSERT INTO item_contributors (item_id, contributor_id, role, evidence_item_id, source_field, evidence)
SELECT k.id, c.id, payload->>'role', k.id, payload->>'source_field', payload->'evidence'
FROM stg_roles
JOIN knowledge_items k ON k.source_key = payload->>'item_key'
JOIN contributors c ON c.contributor_key = payload->>'contributor_key'
ON CONFLICT (item_id, contributor_id, role) DO NOTHING;

INSERT INTO entity_relationships (from_item_id, to_item_id, target_source_key, relation_type, evidence_item_id,
                                  verification_status, evidence_url, evidence, description_line)
SELECT origin.id, target.id, payload->>'target_source_key', payload->>'type', origin.id,
       payload->>'verification', payload->>'evidence_url', payload->'evidence',
       (payload->>'description_line')::integer
FROM stg_links
JOIN knowledge_items origin ON origin.source_key = payload->>'from_key'
LEFT JOIN knowledge_items target ON target.source_key = payload->>'to_key'
ON CONFLICT (from_item_id, target_source_key, relation_type, evidence_url) DO NOTHING;

DO $reconcile$
BEGIN
    IF (SELECT count(*) FROM knowledge_items) <> (SELECT count(*) FROM stg_items)
       OR (SELECT count(*) FROM contributors) <> (SELECT count(*) FROM stg_people)
       OR (SELECT count(*) FROM item_contributors) <> (SELECT count(*) FROM stg_roles)
       OR (SELECT count(*) FROM entity_relationships) <> (SELECT count(*) FROM stg_links)
       OR (SELECT count(*) FROM documents) <> (SELECT count(*) FROM stg_item_fields WHERE kind IN ('handbook','product_docs'))
       OR (SELECT count(*) FROM issues) <> (SELECT count(*) FROM stg_item_fields WHERE kind IN ('incident','incident_review','issue'))
       OR (SELECT count(*) FROM incidents) <> (SELECT count(*) FROM stg_item_fields WHERE kind = 'incident')
       OR (SELECT count(*) FROM merge_requests) <> (SELECT count(*) FROM stg_item_fields WHERE kind = 'merge_request')
       OR (SELECT count(*) FROM entity_relationships WHERE to_item_id IS NULL)
           <> (SELECT count(*) FROM stg_links WHERE payload->>'to_key' IS NULL)
       OR EXISTS (
            SELECT FROM stg_items x JOIN knowledge_items i ON i.source_key = x.payload->>'source_key'
            LEFT JOIN projects p ON p.id = i.project_id
            WHERE p.gitlab_project_id IS DISTINCT FROM (x.payload->>'project_id')::bigint
       ) THEN
        RAISE EXCEPTION 'Load reconciliation failed. Transaction rolled back';
    END IF;
END
$reconcile$;

INSERT INTO ingestion_runs (source_id, snapshot_id, snapshot_sha256, started_at, finished_at, status, parameters, counts)
SELECT s.id, :'snapshot_id', :'snapshot_sha256', transaction_timestamp(), clock_timestamp(),
       CASE WHEN s.source_key = 'note' THEN 'unavailable' ELSE 'loaded' END,
       :'snapshot_parameters'::jsonb || CASE WHEN s.source_key = 'note'
           THEN '{"coverage":"Anonymous GitLab note and discussion probes denied"}'::jsonb ELSE '{}'::jsonb END,
       jsonb_build_object('items', count(k.id))
FROM sources s LEFT JOIN knowledge_items k ON k.source_id = s.id
GROUP BY s.id
ON CONFLICT (source_id, snapshot_id) DO NOTHING;
\else
\echo 'Snapshot already committed with the same checksum. No rows changed.'
\endif
COMMIT;
