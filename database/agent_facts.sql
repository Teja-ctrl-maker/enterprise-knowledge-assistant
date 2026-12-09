\set VERBOSITY terse
\set SHOW_CONTEXT never
\getenv request GITLAB_AGENT_FACTS
BEGIN READ ONLY;
SET LOCAL statement_timeout = '8s';
SET LOCAL search_path = pg_catalog, enterprise;
WITH RECURSIVE request AS (
    SELECT * FROM jsonb_to_record(:'request'::jsonb) AS r(
        mode text, keys text[], kinds text[], excluded text[], project bigint, from_date date, until_date date
    )
), scoped AS (
    SELECT k.id,k.source_key,k.kind,k.title,k.canonical_url,k.source_version
    FROM knowledge_items k CROSS JOIN request r LEFT JOIN projects p ON p.id = k.project_id
    WHERE (r.kinds IS NULL OR k.kind = ANY(r.kinds)) AND NOT (k.source_key = ANY(r.excluded))
      AND (r.project IS NULL OR p.gitlab_project_id = r.project)
), eligible AS (
    SELECT k.* FROM scoped k CROSS JOIN request r
    WHERE r.keys IS NULL OR k.source_key = ANY(r.keys)
), activity AS (
    SELECT k.source_key, k.kind, k.title, k.canonical_url, c.public_username,
           c.public_profile_url, e.role, e.evidence, m.state AS merge_state,
           coalesce(m.updated_at,i.updated_at) AS updated_at
    FROM eligible k JOIN item_contributors e ON e.item_id = k.id
    JOIN contributors c ON c.id = e.contributor_id
    LEFT JOIN merge_requests m ON m.item_id = k.id LEFT JOIN issues i ON i.item_id = k.id
    WHERE (SELECT mode FROM request) = 'contributors'
    ORDER BY k.source_key,c.public_username,e.role LIMIT 80
), incidents_by_severity AS (
    SELECT coalesce(n.severity,'UNKNOWN') AS severity, count(*) AS items
    FROM eligible k JOIN incidents n ON n.issue_item_id = k.id JOIN issues i ON i.item_id = k.id
    CROSS JOIN request r
    WHERE r.mode = 'incidents' AND (r.from_date IS NULL OR i.created_at >= r.from_date::timestamp AT TIME ZONE 'UTC')
      AND (r.until_date IS NULL OR i.created_at < r.until_date::timestamp AT TIME ZONE 'UTC')
    GROUP BY 1
), snapshot AS (
    SELECT DISTINCT snapshot_id,snapshot_sha256 FROM ingestion_runs LIMIT 1
), walk AS (
    SELECT id AS item, ARRAY[id] AS path, 0 AS depth, NULL::bigint AS edge_id
    FROM eligible WHERE (SELECT mode FROM request) = 'related'
    UNION ALL
    SELECT next_item.item, walk.path || next_item.item, walk.depth + 1, next_item.edge_id
    FROM walk CROSS JOIN LATERAL (
        SELECT k.id AS item, e.id AS edge_id FROM entity_relationships e JOIN scoped k ON k.id = e.to_item_id
        WHERE e.from_item_id = walk.item AND NOT (k.id = ANY(walk.path))
        ORDER BY (e.relation_type = 'explicit_product_reference') DESC, e.id LIMIT 4
    ) next_item WHERE walk.depth < 2
), links AS (
    SELECT DISTINCT ON (e.id) walk.depth, origin.source_key AS "from", target.source_key AS "to",
           e.relation_type AS type, e.verification_status, e.description_line, e.evidence
    FROM walk JOIN entity_relationships e ON e.id = walk.edge_id
    JOIN scoped origin ON origin.id = e.from_item_id JOIN scoped target ON target.id = e.to_item_id
    ORDER BY e.id, walk.depth
)
SELECT jsonb_build_object(
    'activity', coalesce((SELECT jsonb_agg(to_jsonb(a)) FROM activity a), '[]'::jsonb),
    'severity', coalesce((SELECT jsonb_object_agg(severity,items) FROM incidents_by_severity), '{}'::jsonb),
    'snapshot', (SELECT to_jsonb(s) FROM snapshot s),
    'related', coalesce((SELECT jsonb_agg(to_jsonb(l) ORDER BY l.depth,l."from",l."to") FROM (
        SELECT * FROM links ORDER BY depth, ("type" = 'explicit_product_reference') DESC, "from", "to" LIMIT 12
    ) l), '[]'::jsonb)
);
COMMIT;
