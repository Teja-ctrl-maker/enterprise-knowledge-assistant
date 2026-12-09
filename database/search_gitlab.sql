\set VERBOSITY terse
\set SHOW_CONTEXT never
\getenv request GITLAB_SEARCH_REQUEST
BEGIN READ ONLY;
SET LOCAL statement_timeout = '15s';
SET LOCAL client_min_messages = warning;
SET LOCAL search_path = pg_catalog, enterprise;
WITH request AS (
    SELECT * FROM jsonb_to_record(:'request'::jsonb) AS r(
        mode text, clauses jsonb, kinds text[], excluded text[], project bigint, included text[], max_items int
    )
), eligible AS NOT MATERIALIZED (
    SELECT k.* FROM knowledge_items k LEFT JOIN projects p ON p.id = k.project_id CROSS JOIN request r
    WHERE (r.kinds IS NULL OR k.kind = ANY(r.kinds))
      AND NOT (k.source_key = ANY(r.excluded))
      AND (r.included IS NULL OR k.source_key = ANY(r.included))
      AND (r.project IS NULL OR p.gitlab_project_id = r.project)
), clauses AS (
    SELECT c.*, r.mode, q.lexical, q.words
    FROM request r CROSS JOIN LATERAL jsonb_to_recordset(r.clauses) AS c(
        part int, phrase text, terms text[], preferred text[], iid bigint, ref_type text, ref_project text
    )
    CROSS JOIN LATERAL (
        SELECT string_agg(nullif(plainto_tsquery('simple', term)::text, ''), ' | ')::tsquery AS lexical,
               array_agg(plainto_tsquery('simple', term)) AS words
        FROM unnest(c.terms) term
    ) q
), refs AS (
    SELECT c.part, k.id, k.source_key, 0::real AS score
    FROM clauses c JOIN eligible k ON c.iid IS NOT NULL
    JOIN projects p ON p.id = k.project_id AND (c.ref_project IS NULL OR p.path = c.ref_project)
    WHERE (c.ref_type = 'issue' AND EXISTS (
            SELECT FROM issues i WHERE i.item_id = k.id AND i.iid = c.iid
          )) OR (c.ref_type = 'merge_request' AND EXISTS (
            SELECT FROM merge_requests m WHERE m.item_id = k.id AND m.iid = c.iid
          ))
), lexical_matches AS (
    SELECT c.part, k.id, k.source_key,
        CASE WHEN c.mode = 'baseline' THEN ts_rank_cd(k.search_document, query.tsq)
        ELSE
            CASE WHEN strpos(normal_title.title, ' ') > 0
                      AND strpos(c.phrase, ' ' || normal_title.title || ' ') > 0 THEN 24 ELSE 0 END
            + CASE WHEN k.kind = ANY(c.preferred) THEN 5 ELSE 0 END
            + CASE WHEN k.kind = 'product_docs' AND k.kind = ANY(c.preferred)
                   AND k.raw_metadata #>> '{metadata,file_path}' ~ '^doc/[^/]+/_index\.md$'
                   THEN 5 ELSE 0 END
            + 2.8 * (SELECT count(*) FROM unnest(c.terms) t
                     WHERE numnode(plainto_tsquery('english', t)) > 0
                       AND to_tsvector('english', coalesce(k.title, '')) @@ plainto_tsquery('english', t))
            + 1.3 * (SELECT count(*) FROM unnest(c.words) w WHERE k.search_document @@ w)
            + 5 * ts_rank_cd(k.search_document, query.tsq, 33)
        END AS score
    FROM clauses c
    CROSS JOIN LATERAL (SELECT CASE WHEN c.mode = 'baseline'
                          THEN websearch_to_tsquery('simple', c.phrase) ELSE c.lexical END AS tsq) query
    JOIN eligible k ON c.mode <> 'keys' AND c.iid IS NULL AND k.search_document @@ query.tsq
    CROSS JOIN LATERAL (
        SELECT btrim(regexp_replace(lower(coalesce(k.title, '')), '[^[:alnum:]_]+', ' ', 'g')) AS title
    ) normal_title
), candidates AS (
    SELECT * FROM lexical_matches UNION ALL SELECT * FROM refs
    UNION ALL
    SELECT 0, k.id, k.source_key, -array_position(r.included, k.source_key)::real
    FROM eligible k CROSS JOIN request r WHERE r.mode = 'keys'
), anchors AS (
    SELECT DISTINCT ON (part) part, id
    FROM candidates ORDER BY part, score DESC, source_key COLLATE "C"
), ranked AS (
    SELECT m.*, row_number() OVER (PARTITION BY m.part ORDER BY
        m.score + CASE WHEN r.mode <> 'baseline' AND EXISTS (
            SELECT FROM anchors a JOIN entity_relationships e ON
                (e.from_item_id = a.id AND e.to_item_id = m.id) OR (e.to_item_id = a.id AND e.from_item_id = m.id)
            WHERE a.part <> m.part
        ) THEN 4 ELSE 0 END DESC, m.source_key COLLATE "C") AS position
    FROM candidates m CROSS JOIN request r
), deduplicated AS (
    SELECT DISTINCT ON (id) id, part, position, source_key
    FROM ranked ORDER BY id, position, part
), selected AS (
    SELECT * FROM deduplicated ORDER BY position, part, source_key COLLATE "C"
    LIMIT (SELECT max_items FROM request)
)
SELECT jsonb_build_object(
    'results', coalesce((SELECT jsonb_agg(jsonb_build_object(
        'source_key', k.source_key, 'kind', k.kind, 'title', k.title, 'part', s.part,
        'url', k.canonical_url, 'origin', k.source_url, 'version', k.source_version, 'collected_at', k.fetched_at,
        'body', k.body, 'sha256', k.content_hash, 'locator', k.raw_metadata->'raw_ref',
        'source_id', k.raw_metadata->'source_id', 'iid', k.raw_metadata->'iid',
        'project_id', k.raw_metadata->'project_id', 'headings', k.raw_metadata->'headings'
    ) ORDER BY s.position, s.part, s.source_key COLLATE "C") FROM selected s JOIN eligible k USING (id)), '[]'::jsonb),
    'relationships', coalesce((SELECT jsonb_agg(jsonb_build_object(
        'from', a.source_key, 'to', b.source_key, 'type', e.relation_type,
        'description_line', e.description_line
    ) ORDER BY a.source_key, b.source_key, e.id)
      FROM entity_relationships e JOIN selected a ON a.id = e.from_item_id
      JOIN selected b ON b.id = e.to_item_id), '[]'::jsonb),
    'ambiguous_reference', EXISTS (SELECT FROM refs GROUP BY part HAVING count(*) > 1),
    'unmatched_reference', EXISTS (SELECT FROM clauses c WHERE c.iid IS NOT NULL
                                   AND NOT EXISTS (SELECT FROM refs f WHERE f.part = c.part)),
    'notes_available', EXISTS (SELECT FROM eligible WHERE kind = 'note')
);
COMMIT;
