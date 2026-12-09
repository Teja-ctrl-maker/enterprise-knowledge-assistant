# Data foundation handover

The local GitLab data foundation completed acceptance on 9 December 2026. It contains 5,744 queryable GitLab records, native incident classifications, explicit relationship evidence, and citation locators. PostgreSQL 16.16 with pgvector 1.0.0 runs on `127.0.0.1:55432`. The application role `app_user` has read access to the `enterprise` schema in `enterprise_knowledge`.

| Artifact | Use |
| --- | --- |
| [README](../README.md) | Run the database, verify the snapshots, and reproduce the load and recovery test. |
| [Database validation](database_validation.md) | Review live-source checks, SQL results, restart and restore measurements, and the corrected client mismatch. |
| [Final inventory](final_data_inventory.json) | Read exact counts, source outcomes, hashes, and recovery identifiers from software. |
| [Data dictionary](../docs/data_dictionary.md) | Map public source fields, evidence locators, and nullable values to SQL. |
| [Project structure](../docs/PROJECT_STRUCTURE.md) | Find the approved source, raw, processed, database, test, and report directories. |

## What to retain

- Keep `data/raw/`, `data/manifests/`, and `data/processed/phase_3_gitlab/` together. The manifest hashes and raw locators make database citations independently verifiable.
- Keep the verified archive `data/backups/enterprise_knowledge_20261209_174700_403573.dump` under the restricted local directory. Validate its SHA-256 against the final inventory before restoring it. The recovery test preserves the primary database and uses a separate local test database.
- The archive restores tables, indexes, and schema-level grants. A fresh cluster also needs the same pgvector extension files and the `bootstrap_admin`, `app_user`, and `knowledge_loader` roles. Provision new passwords through restricted local secrets. Reapply the database-level access settings for the chosen database name, including `app_user` database `CONNECT`, its read-only default, and the loader's temporary-table privilege. [Bootstrap and application grant reference](../database/bootstrap.sh) · [Migration grant reference](../database/migrations/001_gitlab_schema.sql)

## Hackathon coverage

| Scenario | What the database provides | Remaining work |
| --- | --- | --- |
| Incident investigation | Production incidents, reviews, product issues and merge requests, and explicit links | Rank citation evidence and evaluate investigation answers. |
| Onboarding and policy lookup | Handbook pages, named sections, and citation locators | Define answer criteria and evaluate grounded onboarding and policy responses. |
| Knowledge discovery and expert finder | Public author, assignee, reviewer, closer, and merger evidence when available | Define evidence requirements and validate ownership and expertise. Team extraction remains pending. |
| Architecture Q&A | Product documentation and linked engineering records | Design retrieval and measure citation accuracy. |
| Search, summarization, and orchestration | Read-only SQL and full-text search over the approved corpus | Approve retrieval design, any embedding model, and the application evaluation plan. |
| Action agent | Public workflow documentation | Define the authorized sandbox and audit flow in a later approved stage. |

## Coverage gaps and approvals

- Anonymous comment and discussion endpoints returned HTTP 401. The observed GitLab note counters sum to 9,670, while zero note bodies were collected. Twenty-two explicit references point outside the snapshot. The optional status feed and private enterprise sources remain outside the approved collection.
- This exercise tested restart and a point-in-time logical restore on one machine. Off-machine recovery, automatic backups, live private systems, embeddings, and AI answer quality remain unverified.
- The next proposed stage is a separately approved read-only retrieval design and evaluation plan. Choose its acceptance questions, evidence requirements, and baseline before implementing the assistant. The approved data acquisition and database setup stage ends with this handover.
