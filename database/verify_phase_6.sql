\set VERBOSITY terse
\set SHOW_CONTEXT never
BEGIN READ ONLY;
SET LOCAL search_path = pg_catalog, enterprise;
SET LOCAL timezone = 'UTC';
SET LOCAL datestyle = 'ISO, YMD';

SELECT jsonb_build_object('type', 'server', 'database', current_database(),
    'started_utc', pg_postmaster_start_time(), 'version', current_setting('server_version'),
    'vector', (SELECT extversion FROM pg_extension WHERE extname = 'vector'),
    'vector_distance', '[1,2,3]'::public.vector OPERATOR(public.<->) '[1,2,4]'::public.vector);

-- Hash full rows in order-independent form without returning their text.
SELECT format(
    'SELECT jsonb_build_object(''type'',''table'',''name'',%L,''rows'',count(*),''sha256'',
      encode(sha256(convert_to(coalesce(string_agg(h, '''' ORDER BY h COLLATE "C"), ''''), ''UTF8'')), ''hex''))
     FROM (SELECT encode(sha256(convert_to(to_jsonb(t)::text,''UTF8'')), ''hex'') AS h
           FROM enterprise.%I t) digests',
    tablename, tablename)
FROM pg_tables WHERE schemaname = 'enterprise' ORDER BY tablename
\gexec

DO $constraints$
BEGIN
    IF EXISTS (SELECT FROM pg_constraint WHERE connamespace = 'enterprise'::regnamespace
               AND contype = 'f' AND (NOT convalidated OR cardinality(conkey) <> 1)) THEN
        RAISE EXCEPTION 'Unexpected unvalidated or composite foreign key';
    END IF;
END
$constraints$;
SELECT format(
    'SELECT jsonb_build_object(''type'',''foreign_key'',''name'',%L,''orphans'',count(*))
     FROM %s o LEFT JOIN %s t ON o.%I = t.%I WHERE o.%I IS NOT NULL AND t.%I IS NULL',
    c.conname, c.conrelid::regclass, c.confrelid::regclass, a.attname, b.attname, a.attname, b.attname)
FROM pg_constraint c
JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
JOIN pg_attribute b ON b.attrelid = c.confrelid AND b.attnum = c.confkey[1]
WHERE c.connamespace = 'enterprise'::regnamespace AND c.contype = 'f'
ORDER BY c.conrelid::regclass::text, c.conname
\gexec

WITH per_parent_notes AS (
    SELECT k.id, count(n.item_id) AS notes
    FROM knowledge_items k LEFT JOIN notes n ON n.parent_item_id = k.id
    WHERE k.kind IN ('incident', 'incident_review', 'issue', 'merge_request')
    GROUP BY k.id
)
SELECT jsonb_build_object('type','profile',
    'duplicate_source_keys', (SELECT count(*) FROM (SELECT source_key FROM knowledge_items GROUP BY 1 HAVING count(*) > 1) x),
    'issue_states', (SELECT jsonb_agg(to_jsonb(x) ORDER BY kind, state) FROM (
        SELECT k.kind, i.state, count(*) AS rows FROM issues i JOIN knowledge_items k ON k.id = i.item_id GROUP BY 1,2) x),
    'incident_severity', (SELECT jsonb_agg(to_jsonb(x) ORDER BY severity) FROM (
        SELECT coalesce(nullif(severity,''), 'unknown') AS severity, count(*) AS rows FROM incidents GROUP BY 1) x),
    'merge_request_states', (SELECT jsonb_object_agg(state, rows) FROM (
        SELECT coalesce(state,'unknown') AS state, count(*) AS rows FROM merge_requests GROUP BY 1) x),
    'notes', (SELECT jsonb_build_object('bodies', count(n.item_id), 'items_with_bodies', count(DISTINCT n.parent_item_id),
        'parents_by_collected_note_count', (SELECT jsonb_object_agg(notes, parents) FROM (
            SELECT notes, count(*) AS parents FROM per_parent_notes GROUP BY notes) x),
        'gitlab_reported', (SELECT sum((raw_metadata #>> '{metadata,notes_reported_by_gitlab}')::int)
            FROM knowledge_items)) FROM notes n),
    'links', (SELECT jsonb_agg(to_jsonb(x) ORDER BY relation_type, verification_status) FROM (
        SELECT relation_type, verification_status, count(*) AS rows, count(to_item_id) AS resolved
        FROM entity_relationships GROUP BY 1,2) x),
    'fts_matches', (SELECT jsonb_agg(source_key ORDER BY source_key) FROM knowledge_items
        WHERE search_document @@ phraseto_tsquery('simple', 'Sidekiq increased error ratio'))
);

SELECT jsonb_build_object('type','source_rows','items',jsonb_object_agg(kinds.source_key, kinds.items))
FROM (SELECT s.source_key, count(k.id) AS items FROM sources s LEFT JOIN knowledge_items k ON k.source_id = s.id GROUP BY 1) kinds;

SELECT jsonb_build_object('type','sample', 'key', source_key, 'url', canonical_url,
    'origin', source_url, 'version', source_version, 'hash', content_hash, 'locator', raw_metadata->'raw_ref')
FROM knowledge_items WHERE source_key IN (
    'gitlab:handbook:content/handbook/about/handbook-usage.md',
    'gitlab:product_docs:doc/development/_index.md',
    'gitlab:7444821:issue:19373',
    'gitlab:7444821:issue:23353',
    'gitlab:278964:issue:607703',
    'gitlab:278964:merge_request:247205'
) ORDER BY source_key;
COMMIT;
