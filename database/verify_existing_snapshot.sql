\set VERBOSITY terse
\set SHOW_CONTEXT never
BEGIN READ ONLY;
SET LOCAL search_path = pg_catalog, enterprise;
DO $verify$
BEGIN
    IF current_user <> 'app_user'
       OR current_setting('default_transaction_read_only') <> 'on'
       OR has_schema_privilege(current_user, 'enterprise', 'CREATE')
       OR has_database_privilege(current_user, current_database(), 'CREATE,TEMP') THEN
        RAISE EXCEPTION 'Application role is not read-only';
    END IF;
    IF (SELECT count(*) FROM ingestion_runs) <> 7
       OR (SELECT count(DISTINCT snapshot_id) FROM ingestion_runs) <> 1
       OR (SELECT count(DISTINCT snapshot_sha256) FROM ingestion_runs) <> 1
       OR EXISTS (
            SELECT FROM ingestion_runs r JOIN sources s ON s.id = r.source_id
            WHERE r.status <> CASE WHEN s.source_key = 'note' THEN 'unavailable' ELSE 'loaded' END
               OR (r.counts->>'items')::bigint IS DISTINCT FROM (
                    SELECT count(*) FROM knowledge_items k WHERE k.source_id = s.id
               )
       ) THEN
        RAISE EXCEPTION 'Loaded snapshot metadata or source counts are inconsistent';
    END IF;
    IF EXISTS (
        SELECT FROM knowledge_items k JOIN sources s ON s.id = k.source_id
        WHERE s.source_key <> k.kind OR k.fetched_at IS NULL OR nullif(k.source_version, '') IS NULL
           OR k.canonical_url NOT LIKE 'https://%' OR k.source_url NOT LIKE 'https://%'
           OR nullif(k.raw_metadata #>> '{raw_ref,file}', '') IS NULL
           OR k.content_hash IS DISTINCT FROM encode(sha256(convert_to(k.body, 'UTF8')), 'hex')
    ) THEN
        RAISE EXCEPTION 'Stored source provenance or content checksum is inconsistent';
    END IF;
    IF NOT EXISTS (SELECT FROM pg_indexes WHERE schemaname = 'enterprise'
                   AND indexname = 'knowledge_items_search' AND indexdef LIKE '%USING gin%')
       OR NOT EXISTS (SELECT FROM pg_extension WHERE extname = 'vector') THEN
        RAISE EXCEPTION 'Search indexes are not configured';
    END IF;
END
$verify$;
SELECT jsonb_build_object(
    'snapshot_id', min(snapshot_id),
    'snapshot_sha256', min(snapshot_sha256),
    'sources', (SELECT count(*) FROM sources),
    'items', (SELECT count(*) FROM knowledge_items),
    'contributors', (SELECT count(*) FROM contributors),
    'item_contributors', (SELECT count(*) FROM item_contributors),
    'relationships', (SELECT count(*) FROM entity_relationships),
    'read_only', current_setting('default_transaction_read_only')
) AS verified_snapshot
FROM ingestion_runs;
COMMIT;
