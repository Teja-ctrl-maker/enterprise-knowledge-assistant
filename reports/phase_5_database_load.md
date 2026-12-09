# Phase 5 PostgreSQL schema migration and GitLab load

Phase 5 completed on 9 December 2026. Migration 001 applied to the `enterprise` schema of the local `enterprise_knowledge` database on `127.0.0.1:55432`. Docker reported the project container healthy. PostgreSQL reported version 16.16 and pgvector 1.0.0. The `knowledge_items` table, including its indexes and out-of-line text storage, occupied 111 MB at validation.

## How the load works

The Python entry point checks the normalized file checksums and uses the existing `psql` client. PostgreSQL copies each JSONL file into a temporary table and joins records by stable GitLab identifiers. The database commits the rows and the ingestion ledger together after reconciling counts. If reconciliation fails, `psql` stops and PostgreSQL rolls back the transaction. The scoped `knowledge_loader` role has no login. The operator switches to it for the load, while `app_user` reads the committed tables.

The pinned snapshot is `phase-3:gitlab-phase-2-2026-12-09`. Its manifest SHA-256 is `dc0c725ddd70ecf3e16bc616304b77e0955fdc9472cd37c74de76ce9ff640baa`. Migration 001 has SHA-256 `b5f82ecf7bb7fd3dd1d5eaff304baa6c873d8240079d2bf57dd40614d8b28d38`. The migration and load use a database lock to serialize attempts. A matching snapshot retry skips writes. This loader is scoped to this single approved snapshot. A new snapshot needs an explicit versioning and update rule.

## Actual counts

| Item kind | Rows |
| --- | ---: |
| Handbook pages | 4,194 |
| Product documentation pages | 300 |
| Production incidents | 225 |
| Production incident reviews | 25 |
| Product issues | 500 |
| Product merge requests | 500 |
| Note bodies | 0 |
| **Knowledge items** | **5,744** |

| Table | Rows |
| --- | ---: |
| `documents` | 4,494 |
| `issues` | 750, including the 225 incidents and 25 reviews |
| `incidents` | 225 |
| `merge_requests` | 500 |
| `contributors` | 493 |
| `item_contributors` | 4,066 |
| `labels` | 704 |
| `item_labels` | 12,213 |
| `entity_relationships` | 358 |
| `projects` | 2 |
| `sources` and `ingestion_runs` | 7 each |
| `notes`, `teams`, and `document_chunks` | 0 each |

The counts reconcile to the four Phase 3 exports. There were zero Phase 5 row rejections. The existing Phase 3 review ledger contains 43 quarantine events and stays in its designated local directory.

## Validation results

| Check | Observed result |
| --- | --- |
| Raw and normalized snapshot integrity | The Phase 3 verifier passed checks for 4,584 raw inputs and seven outputs before and after the load. |
| Content and provenance | PostgreSQL recomputed each of the 5,744 body SHA-256 hashes. All matched. Source keys, timestamps, versions, URLs, and raw-file locators passed the stored-record assertions. |
| Labels and classification | All 12,213 label associations matched the item's project. All 225 incident rows had an explicit GitLab `issue_type` of `incident`. |
| Relationship evidence | 336 of 358 linked to loaded targets. This includes all 291 document links and 45 of 67 incident-to-product references. The 22 remaining explicit references kept their target key, evidence URL and locator, and a null target row ID. |
| Full-text search | The phrase `Sidekiq increased error ratio` returned one row, production incident #19373. `EXPLAIN` showed a bitmap scan on the `knowledge_items_search` GIN index. [GitLab incident #19373](https://gitlab.com/gitlab-com/gl-infra/production/-/issues/19373) |
| Read-only access | `app_user` could query the schema. PostgreSQL denied a test `UPDATE` with SQLSTATE `42501` even in an explicitly read-write transaction. The verifier also checked table and schema grants. |
| Retry | Migration 001 reported its existing checksum and the loader reported `No rows changed`. Complete verification query output, including ingestion timestamps and counts, was identical after the retry. |
| Regression tests | Six normalization tests and five ingestion tests passed. |

## Files and reproducibility

| File | Purpose |
| --- | --- |
| `database/migrations/001_gitlab_schema.sql` | Creates the versioned schema, constraints, indexes, and scoped grants. |
| `database/load_phase_5.sql` | Stages the four approved inputs, loads typed records and provenance, and checks counts before commit. |
| `database/verify_phase_5.sql` | Reconciles the committed snapshot and tests application access. |
| `src/database/load_gitlab.py` | Verifies file hashes and runs the SQL through the local client. It passes each role's password only to the client process environment. |
| `docs/PROJECT_STRUCTURE.md` and `docs/data_dictionary.md` | Document entry points and the mapping from JSONL to SQL. |
| `.gitattributes` | Keeps migration SQL line endings stable so its byte checksum survives a Git checkout. |

A project-local Git repository records the Phase 5 implementation in commit `c6d394c` on `codex/phase-5-postgres`. The earlier Git lookup resolved to the Windows home directory and encountered directory-access warnings. The dedicated repository scopes the migration checkpoint to this project. Git confirmed `.env`, `.venv`, and the data directory are ignored. The checkpoint has no configured remote.

These commands ran from the project root.

```powershell
docker --context desktop-linux compose ps
& '.venv/Scripts/python.exe' -B 'src/processing/normalize_gitlab.py' verify
& '.venv/Scripts/python.exe' -B 'src/database/load_gitlab.py' migrate
& '.venv/Scripts/python.exe' -B 'src/database/load_gitlab.py' load
& '.venv/Scripts/python.exe' -B 'src/database/load_gitlab.py' verify
& '.venv/Scripts/python.exe' -B -m unittest discover -s tests/processing -v
& '.venv/Scripts/python.exe' -B -m unittest discover -s tests/ingestion -v
```

The retry repeated `migrate`, `load`, and `verify`, with a byte comparison of the verification output. A separate `psql` query as `app_user` ran `EXPLAIN` on the unfiltered phrase search. Git checks included `git rev-parse`, `git check-ignore`, `git diff --cached --check`, and `git ls-files --eol`.

## Errors, limits, and next approval

No migration, load, or SQL validation errors occurred. The `42501` denial was expected. Git reported standard Windows line-ending warnings on the unrestricted text files and verified that the migration is stored and checked out with LF.

The Phase 2 anonymous note and discussion probes returned HTTP 401. PostgreSQL records notes as `unavailable`, so the zero count describes collection coverage. The bounded snapshot does not contain the 22 missing relationship targets. The approved dataset has no extracted teams, populated chunks, or embeddings. The full-text check measured one known phrase and its query plan.

Phase 6 awaits explicit approval. Its acceptance work includes manual source sampling, restart persistence, handover documentation, and a backup-and-restore test if approved.
