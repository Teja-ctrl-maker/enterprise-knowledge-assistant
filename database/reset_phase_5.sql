\set VERBOSITY terse
\set SHOW_CONTEXT never
BEGIN;
SELECT pg_advisory_xact_lock(hashtext('enterprise.phase_5'));
TRUNCATE TABLE
    enterprise.ingestion_runs,
    enterprise.document_chunks,
    enterprise.entity_relationships,
    enterprise.item_contributors,
    enterprise.item_labels,
    enterprise.notes,
    enterprise.teams,
    enterprise.incidents,
    enterprise.issues,
    enterprise.merge_requests,
    enterprise.documents,
    enterprise.knowledge_items,
    enterprise.labels,
    enterprise.contributors,
    enterprise.projects,
    enterprise.sources,
    retrieval.models
RESTART IDENTITY CASCADE;
COMMIT;
