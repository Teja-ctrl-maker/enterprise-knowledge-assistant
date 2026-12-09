\set VERBOSITY terse
\set SHOW_CONTEXT never
\getenv request GITLAB_VECTOR_REQUEST
BEGIN READ ONLY;
SET LOCAL statement_timeout = '12s';
SET LOCAL search_path = pg_catalog, enterprise;
WITH request AS (
    SELECT * FROM jsonb_to_record(:'request'::jsonb) AS r(
        model text, model_hash text, snapshot_hash text, query text, kinds text[], excluded text[], project bigint
    )
), matches AS (
    SELECT k.source_key, e.embedding OPERATOR(public.<=>) r.query::public.vector(384) AS distance
    FROM request r JOIN retrieval.models m ON m.model_id = r.model AND m.model_sha256 = r.model_hash
                                   AND m.snapshot_sha256 = r.snapshot_hash
    JOIN retrieval.document_embeddings e ON e.model_id = r.model
    JOIN knowledge_items k ON k.id = e.item_id AND e.content_hash IS NOT DISTINCT FROM k.content_hash
    LEFT JOIN projects p ON p.id = k.project_id
    WHERE (r.kinds IS NULL OR k.kind = ANY(r.kinds))
      AND NOT (k.source_key = ANY(r.excluded))
      AND (r.project IS NULL OR p.gitlab_project_id = r.project)
    ORDER BY distance, k.source_key COLLATE "C" LIMIT 30
)
SELECT coalesce(jsonb_agg(source_key ORDER BY distance, source_key COLLATE "C"), '[]'::jsonb) FROM matches;
COMMIT;
