\set VERBOSITY terse
\set SHOW_CONTEXT never
BEGIN READ ONLY;
SET LOCAL search_path = pg_catalog, enterprise;
SELECT set_config('enterprise.expected_counts', :'snapshot_counts', true) AS expected_counts,
       set_config('enterprise.snapshot_hash', :'snapshot_sha256', true) AS snapshot_hash,
       set_config('enterprise.snapshot_id', :'snapshot_id', true) AS snapshot_id,
       set_config('enterprise.migration_hash', :'migration_sha256', true) AS migration_hash \gset

DO $verify$
BEGIN
    IF current_user <> 'app_user' OR current_setting('default_transaction_read_only') <> 'on'
       OR has_schema_privilege(current_user, 'enterprise', 'CREATE')
       OR has_database_privilege(current_user, current_database(), 'CREATE,TEMP')
       OR EXISTS (
            SELECT FROM pg_tables WHERE schemaname = 'enterprise'
            AND (NOT has_table_privilege(current_user, format('%I.%I', schemaname, tablename), 'SELECT')
                OR has_table_privilege(current_user, format('%I.%I', schemaname, tablename),
                                       'INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES'))
       ) THEN
        RAISE EXCEPTION 'Unexpected application role permissions';
    END IF;
    IF NOT EXISTS (SELECT FROM schema_migrations WHERE version = 1
                   AND file_sha256 = current_setting('enterprise.migration_hash'))
       OR (SELECT count(*) FROM ingestion_runs) <> 7
       OR (SELECT count(*) FROM sources) <> 7
       OR (SELECT count(*) FROM projects WHERE gitlab_project_id IN (7444821,278964)) <> 2
       OR (SELECT count(*) FROM projects) <> 2
       OR EXISTS (
            SELECT FROM ingestion_runs r JOIN sources s ON s.id = r.source_id
            WHERE r.snapshot_id <> current_setting('enterprise.snapshot_id')
               OR r.snapshot_sha256 <> current_setting('enterprise.snapshot_hash')
               OR r.status <> CASE WHEN s.source_key = 'note' THEN 'unavailable' ELSE 'loaded' END
               OR (r.counts->>'items')::bigint IS DISTINCT FROM (
                    SELECT count(*) FROM knowledge_items k WHERE k.source_id = s.id
               )
       ) THEN
        RAISE EXCEPTION 'Snapshot or migration provenance mismatch';
    END IF;
    IF jsonb_build_object(
        'items', (SELECT count(*) FROM knowledge_items),
        'contributors', (SELECT count(*) FROM contributors),
        'item_contributors', (SELECT count(*) FROM item_contributors),
        'relationships', (SELECT count(*) FROM entity_relationships)
    ) <> current_setting('enterprise.expected_counts')::jsonb
       OR (SELECT jsonb_object_agg(kind, n) FROM
           (SELECT kind, count(*) AS n FROM knowledge_items GROUP BY kind) AS totals) <>
          '{"handbook":4194,"product_docs":300,"incident":225,"incident_review":25,"issue":500,"merge_request":500}'::jsonb
       OR (SELECT count(*) FROM documents) <> 4494
       OR (SELECT count(*) FROM issues) <> 750
       OR (SELECT count(*) FROM incidents) <> 225
       OR (SELECT count(*) FROM merge_requests) <> 500
       OR (SELECT count(*) FROM labels) <> 704
       OR (SELECT count(*) FROM item_labels) <> 12213
       OR EXISTS (SELECT FROM notes UNION ALL SELECT FROM teams UNION ALL SELECT FROM document_chunks) THEN
        RAISE EXCEPTION 'Stored counts differ from the approved Phase 3 snapshot';
    END IF;
    IF EXISTS (
        SELECT FROM knowledge_items k JOIN sources s ON s.id = k.source_id
        WHERE s.source_key <> k.kind OR k.fetched_at IS NULL OR nullif(k.source_version, '') IS NULL
           OR k.canonical_url NOT LIKE 'https://%' OR k.source_url NOT LIKE 'https://%'
           OR nullif(k.raw_metadata #>> '{raw_ref,file}', '') IS NULL
           OR k.content_hash IS DISTINCT FROM encode(sha256(convert_to(k.body, 'UTF8')), 'hex')
    ) THEN
        RAISE EXCEPTION 'Stored text checksum or source provenance mismatch';
    END IF;
    IF (SELECT count(*) FROM entity_relationships WHERE to_item_id IS NULL) <> 22
       OR (SELECT count(*) FROM entity_relationships WHERE relation_type = 'explicit_product_reference') <> 67
       OR EXISTS (
           SELECT FROM entity_relationships r LEFT JOIN knowledge_items k ON k.id = r.to_item_id
           WHERE r.evidence_item_id <> r.from_item_id
              OR (r.to_item_id IS NOT NULL AND k.source_key IS DISTINCT FROM r.target_source_key)
              OR (r.to_item_id IS NULL AND EXISTS
                   (SELECT FROM knowledge_items target WHERE target.source_key = r.target_source_key))
       )
       OR EXISTS (SELECT FROM incidents c JOIN issues i ON i.item_id = c.issue_item_id
                  WHERE i.issue_type IS DISTINCT FROM 'incident')
       OR EXISTS (SELECT FROM item_labels il JOIN labels l ON l.id = il.label_id
                  JOIN knowledge_items k ON k.id = il.item_id WHERE l.project_id <> k.project_id) THEN
        RAISE EXCEPTION 'Relationship, incident classification, or label scope mismatch';
    END IF;
    IF NOT EXISTS (SELECT FROM pg_indexes WHERE schemaname = 'enterprise'
                   AND indexname = 'knowledge_items_search' AND indexdef LIKE '%USING gin%')
       OR NOT EXISTS (
           SELECT FROM knowledge_items WHERE source_key = 'gitlab:7444821:issue:19373'
           AND search_document @@ phraseto_tsquery('simple', 'Sidekiq increased error ratio')
       ) THEN
        RAISE EXCEPTION 'Full-text index or GitLab Sidekiq search check failed';
    END IF;
    RAISE NOTICE 'App role, snapshot counts, provenance, links, labels, and full-text assertions passed';
END
$verify$;

SELECT current_user AS login, current_setting('server_version') AS postgres_version,
       (SELECT extversion FROM pg_extension WHERE extname = 'vector') AS pgvector,
       current_setting('default_transaction_read_only') AS default_read_only,
       pg_size_pretty(pg_total_relation_size('enterprise.knowledge_items')) AS knowledge_items_storage;
SELECT version, file_sha256, applied_at AT TIME ZONE 'UTC' AS applied_utc FROM schema_migrations;
SELECT s.source_key, r.status, r.counts->>'items' AS items, r.snapshot_sha256,
       r.finished_at AT TIME ZONE 'UTC' AS loaded_utc
FROM sources s JOIN ingestion_runs r ON r.source_id = s.id
ORDER BY s.source_key;
SELECT 'sources' AS table_name, count(*) FROM sources
UNION ALL SELECT 'projects', count(*) FROM projects
UNION ALL SELECT 'ingestion_runs', count(*) FROM ingestion_runs
UNION ALL SELECT 'knowledge_items', count(*) FROM knowledge_items
UNION ALL SELECT 'documents', count(*) FROM documents
UNION ALL SELECT 'issues', count(*) FROM issues
UNION ALL SELECT 'incidents', count(*) FROM incidents
UNION ALL SELECT 'merge_requests', count(*) FROM merge_requests
UNION ALL SELECT 'notes', count(*) FROM notes
UNION ALL SELECT 'labels', count(*) FROM labels
UNION ALL SELECT 'item_labels', count(*) FROM item_labels
UNION ALL SELECT 'teams', count(*) FROM teams
UNION ALL SELECT 'contributors', count(*) FROM contributors
UNION ALL SELECT 'item_contributors', count(*) FROM item_contributors
UNION ALL SELECT 'entity_relationships', count(*) FROM entity_relationships
UNION ALL SELECT 'document_chunks', count(*) FROM document_chunks;
SELECT relation_type, count(*) AS total, count(to_item_id) AS resolved,
       count(*) FILTER (WHERE to_item_id IS NULL) AS unresolved
FROM entity_relationships GROUP BY relation_type ORDER BY relation_type;
SELECT source_key, canonical_url FROM knowledge_items WHERE source_key = 'gitlab:7444821:issue:19373'
AND search_document @@ phraseto_tsquery('simple', 'Sidekiq increased error ratio');
COMMIT;

BEGIN READ WRITE;
DO $acl$
BEGIN
    UPDATE enterprise.knowledge_items SET title = title WHERE false;
    RAISE EXCEPTION 'Application role unexpectedly passed the UPDATE permission check';
EXCEPTION WHEN insufficient_privilege THEN
    RAISE NOTICE 'Application UPDATE denied (SQLSTATE %) in a read-write transaction', SQLSTATE;
END
$acl$;
ROLLBACK;
