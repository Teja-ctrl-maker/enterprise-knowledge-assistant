# Enterprise Knowledge Assistant project structure

```text
enterprise_knowledge_assistant/
├── .dockerignore
├── .env.example
├── .gitattributes
├── .gitignore
├── .venv/
├── Dockerfile
├── README.md
├── railway_start.py
├── compose.yaml
├── requirements.txt
├── config/
│   └── sources.yaml
├── database/
│   ├── bootstrap.sh
│   ├── load_phase_5.sql
│   ├── reset_phase_5.sql
│   ├── migrations/
│   │   └── 001_gitlab_schema.sql
│   ├── verify_phase_4.sql
│   ├── verify_phase_5.sql
│   └── verify_phase_6.sql
├── data/
│   ├── backups/
│   ├── manifests/
│   │   ├── phase_1_handbook.json
│   │   ├── phase_2_gitlab.json
│   │   ├── phase_3_gitlab.json
│   │   └── phase_2_catalog/
│   ├── raw/
│   │   ├── handbook/
│   │   ├── incidents/
│   │   ├── issues/
│   │   ├── merge_requests/
│   │   ├── product_docs/
│   │   ├── relationships/
│   │   ├── manifest.json
│   │   └── 13 original Markdown files
│   ├── processed/
│   │   ├── gitlab_incidents.sqlite3
│   │   └── phase_3_gitlab/
│   │       ├── contributors.jsonl
│   │       ├── item_contributors.jsonl
│   │       ├── items.jsonl
│   │       └── relationships.jsonl
│   └── quarantine/
│       └── phase_3_gitlab/
│           └── review_ledger.jsonl
├── docs/
│   ├── GITLAB_DATA_ACQUISITION_AND_DATABASE_SETUP.md
│   ├── data_dictionary.md
│   └── PROJECT_STRUCTURE.md
├── evaluation/
│   ├── evaluate_bm25.py
│   ├── gitlab_questions.json
│   └── reports/
│       ├── bm25_baseline.md
│       └── review_section_comparison.md
├── pipelines/
│   └── prepare_gitlab_data.py
├── reports/
│   ├── database_validation.md
│   ├── data_profile.json
│   ├── data_profile.md
│   ├── final_data_inventory.json
│   ├── handover.md
│   ├── phase_1_source_validation.md
│   ├── phase_2_collection.md
│   ├── phase_4_database_setup.md
│   └── phase_5_database_load.md
├── src/
│   ├── database/
│   │   ├── load_gitlab.py
│   │   └── validate_handover.py
│   ├── ingestion/
│   │   └── collect_gitlab.py
│   └── processing/
│       ├── normalize_gitlab.py
│       ├── profile_gitlab.py
│       └── text_cleaning.py
└── tests/
    ├── ingestion/
    │   └── test_collect_gitlab.py
    └── processing/
        └── test_normalize_gitlab.py
```

## Phase 1 GitLab acquisition checkpoint

The [execution specification](GITLAB_DATA_ACQUISITION_AND_DATABASE_SETUP.md) governs the expanded data foundation. The [Phase 1 report](../reports/phase_1_source_validation.md) records the exact public requests, observations, and access gaps. The current milestone stores the pinned GitLab Handbook under `data/raw/handbook/` and identifies the snapshot and license evidence in `data/manifests/phase_1_handbook.json`. The original incident snapshot still feeds the separate SQLite retrieval benchmark.

`.venv` is the project-local Python environment. `requirements.txt` pins the YAML parser used for the handbook front-matter sample and Phase 2 configuration. On Windows, use `& '.venv/Scripts/python.exe' -B -m pip check` to verify the installed dependencies.

## Phase 2 bounded public collection

`config/sources.yaml` defines the two approved GitLab projects, the collection window, the pinned documentation revision, and request, record, and disk caps. `src/ingestion/collect_gitlab.py` fetches public records, checks project and public visibility fields, and writes each completed batch atomically. The first JSONL line is request metadata. Each following line contains one accepted API record with its original fields. Product Markdown remains in the file API response until the normalization phase.

`data/manifests/phase_2_gitlab.json` records request outcomes, pagination, stored-file checksums, observed links, and coverage gaps. The documentation catalog stores bounded tree responses. The Phase 2 handbook selection points into the existing Phase 1 checkout. [Phase 2 collection report](../reports/phase_2_collection.md)

From the project root, use:

```powershell
& '.venv/Scripts/python.exe' -B 'src/ingestion/collect_gitlab.py' collect
& '.venv/Scripts/python.exe' -B 'src/ingestion/collect_gitlab.py' verify
& '.venv/Scripts/python.exe' -B -m unittest discover -s tests/ingestion -v
```

The same `collect` command resumes an incomplete snapshot by reusing saved batches. The `verify` command checks stored hashes, counts, and duplicates using local data.

## Phase 3 profiling and normalization

`normalize_gitlab.py` verifies the pinned raw snapshot and writes normalized items, public contributor evidence, and explicit relationships into `data/processed/phase_3_gitlab/`. `text_cleaning.py` handles Markdown and redaction. `profile_gitlab.py` reports observed quality and coverage and estimates chunk sizes for planning. [Data dictionary](data_dictionary.md) · [Data profile](../reports/data_profile.md)

The review ledger in `data/quarantine/phase_3_gitlab/` contains event counts and raw locators. `data/manifests/phase_3_gitlab.json` records source and output checksums. Use these Windows commands from the project root:

```powershell
& '.venv/Scripts/python.exe' -B 'src/processing/normalize_gitlab.py' run
& '.venv/Scripts/python.exe' -B 'src/processing/normalize_gitlab.py' verify
& '.venv/Scripts/python.exe' -B -m unittest discover -s tests/processing -v
```

## Phase 4 local PostgreSQL

`compose.yaml` defines the project database `enterprise_knowledge` on `127.0.0.1:55432` and its persistent Docker volume. `database/bootstrap.sh` initializes pgvector and the limited application login. `database/verify_phase_4.sql` checks vector distance, database access, and the application role's restrictions. The ignored local `.env` supplies passwords to Compose secrets. `.env.example` contains the connection template.

See the [Phase 4 setup report](../reports/phase_4_database_setup.md) for the verified versions and the commands to start and test the database.

## Phase 5 PostgreSQL schema and load

`src/database/load_gitlab.py` runs the installed `psql` client against the local Compose database. `migrate` applies `database/migrations/001_gitlab_schema.sql` and records its checksum. `load` checks the Phase 3 manifest, then runs `database/load_phase_5.sql` to stage the four JSONL files and insert them in one transaction using the scoped loader role. `verify` runs `database/verify_phase_5.sql` as `app_user` to check the committed data and test that the database rejects an update.

Run from the project root while the Compose database is healthy.

```powershell
& '.venv/Scripts/python.exe' -B 'src/database/load_gitlab.py' migrate
& '.venv/Scripts/python.exe' -B 'src/database/load_gitlab.py' load
& '.venv/Scripts/python.exe' -B 'src/database/load_gitlab.py' verify
```

Use the [database mapping](data_dictionary.md#phase-5-postgresql-mapping) to find the normalized fields in SQL. The [Phase 5 results](../reports/phase_5_database_load.md) record the load counts, search, access checks, and gaps.

## Phase 6 acceptance and handover

`src/database/validate_handover.py verify` runs the earlier access and integrity checks, then executes `database/verify_phase_6.sql` for table fingerprints, foreign-key checks, and citation samples. The `recovery-test` command writes a local archive to `data/backups/`, restarts the Compose service, and verifies a restore into a separate local database.

See the [setup and command guide](../README.md), [database validation](../reports/database_validation.md), [machine-readable inventory](../reports/final_data_inventory.json), and [handover](../reports/handover.md). The GitLab snapshot and archives remain in the locally restricted `data/` directory.

## Retrieval and orchestration

```text
config/agents.json
database/
  agent_facts.sql
  search_gitlab.sql
  vector_search.sql
  migrations/002_retrieval_vectors.sql
  migrations/003_workflow_state.sql
evaluation/
  compare_retrieval_modes.py
  evaluate_postgres.py
  postgres_questions.json
  reports/postgres_retrieval.md
  reports/hybrid_retrieval.md
frontend/
  index.html
  workspace.css
  workspace.js
models/artifacts/minilm/
src/
  agents/
    actions.py
    contracts.py
    model.py
    server.py
    specialists.py
    workflow.py
  retrieval/
    embedding.py
    hybrid.py
    search_gitlab.py
tests/agents/test_workflow.py
```

## Railway deployment

`Dockerfile` packages the Python workspace and PostgreSQL command-line client. `railway_start.py` initializes the persistent `/app/data` snapshot, creates restricted database roles, applies the schema, loads normalized records, checks the read-only app login, and starts the HTTP service. When `RAILWAY_REPLACE_SNAPSHOT=1`, it first creates and validates a custom-format PostgreSQL backup under `data/backups/`, then runs `database/reset_phase_5.sql` before loading the new snapshot. The reset leaves workflow drafts and schema migration records intact. Railway variables carry the internal database URLs and browser password; none are stored in Git.

The browser and CLI run the same orchestrator. Retrieval and controlled facts use the local knowledge database. Semantic model files are generated under the ignored model directory, and draft approvals live in the PostgreSQL workflow schema. The [orchestration design](ORCHESTRATION.md) maps responsibilities, data flow, and operational settings. The [validation report](../reports/orchestration_validation.md) records the measured results.

## Data preparation

`prepare_gitlab_data.py` is the entry point. It uses Python's standard library and SQLite FTS5. FTS5 finds passages by matching and ranking words in the question.

- `download` retrieves six linked incident-and-review pairs from the public GitLab Issues API and GitLab's Engineer On Call checklist. The raw directory holds the original issue descriptions and the original runbook Markdown. The manifest records source URLs, retrieval time, and the SHA-256 checksum of each file. Repeat runs reuse the existing snapshot.
- `build` checks the raw checksums and creates a fresh local database. It removes hidden comments, image markup, link destinations, and repeated issue templates from the search text. It keeps source titles, canonical links, section headings, and original line ranges for citations. The new file replaces the previous index only after verification.
- `verify` opens the database with SQLite's `mode=ro` and checks database integrity, source coverage, expected search results, and rejection of a write.

From the project root, run:

```powershell
python pipelines/prepare_gitlab_data.py download
python pipelines/prepare_gitlab_data.py build
python pipelines/prepare_gitlab_data.py verify
```

The SQLite `sources` table records source metadata and provenance. The FTS5 `passages` table stores the cleaned text and connects it to `sources` through the source ID. Future application connections should use `mode=ro`. The pipeline writes to a staging file during an explicit build.

## Cleaning method and inclusion rules

The pipeline applies explicit text rules to a copy of each original GitLab Markdown document. The rules use the document type, headings, and Markdown patterns. The original files in `data/raw` retain the downloaded text and are checked against their SHA-256 checksums before each build.

### Which sources enter the dataset

The incident and review records must come from the GitLab Production project, match the expected issue ID, be marked public, and have a non-empty description. Each review must reference its paired incident in its title or description. The checklist comes from GitLab's public runbook repository and must have the expected opening heading. The index covers those issue descriptions and the checklist text.

### What changes before indexing

| What the rule matches | What the cleaner does | Why |
| --- | --- | --- |
| Hidden HTML comments, from `<!--` through `-->` or the end of the file | Replaces the comment text with whitespace and preserves line breaks. | Template instructions can match unrelated questions. Keeping line breaks preserves source line numbers. |
| Inline Markdown image references, Markdown link destinations, reference-definition lines, and bare HTTP or HTTPS URLs | Removes supported image references and link targets. Keeps visible link labels and stores the document's canonical GitLab URL in its source record. | URL fragments and image markup add search noise. Readable labels and the source URL still help a reviewer verify evidence. |
| Opening and closing `details` and `summary` tags | Removes the tags and keeps the visible text inside them. | A collapsed timeline can still contain useful evidence. |
| Exact review headings `Guidelines` and `Review Guidelines`, or exact incident headings `:books: References and helpful links` and `Deployment Guidance` | Skips the matched section and its subsections, then resumes at the next heading of the same or higher level. | These sections repeat process instructions or navigation links across the sampled issues. Incident facts and outcomes are easier to find when the repeated text is outside the search index. |
| Blank lines and lines containing only two or more dots, with an optional numbered-list marker | Leaves them out of the indexed passage. | Placeholders such as `1. ...` carry no incident evidence. |
| Markdown section boundaries or a passage reaching its 1,600-character limit | Groups neighboring lines under the same heading, splitting longer text as needed. Each passage records its source ID, section, and inclusive original line range. | Search can return a focused excerpt that the operator can trace back to the original record. |

For example, GitLab issue **#15997** retains the `Customer Impact` passage at original lines **5–8**, including that background jobs were degraded until **19:00 UTC**. Its repeated references and deployment guidance are excluded from the index and remain in the raw file. [GitLab incident #15997](https://gitlab.com/gitlab-com/gl-infra/production/-/issues/15997)

The finished index contains 81 passages with zero exact duplicate passage bodies. All 13 source hashes matched, and every source produced searchable text. The cleaning rules cover the observed GitLab formats. Evidence contained only in linked documents, screenshots, issue comments, or attachments falls outside this index.

## Storage and current checkpoint

The snapshot contains 6 incidents, 6 reviews, and 1 on-call checklist. The index contains 81 passages. All 13 raw checksums matched, and all documents have indexed passages. The two July 2023 outage passages were checked against the original Markdown lines. Three search checks passed, and SQLite rejected an attempted write through the read-only connection.

The `data` directory and published database are owned by the current Windows account. Their NTFS permissions grant access to that account, SYSTEM, and local administrators. The directory is ignored by Git. This snapshot includes the public issue descriptions and checklist. Issue comments, attachments, and private sources are outside this dataset. Drive encryption status is unverified.

## Retrieval evaluation

`evaluation/gitlab_questions.json` holds the 20 reference questions, expected answers, and evidence line ranges. `evaluation/evaluate_bm25.py` verifies the references against the original files and runs retrieval through a read-only SQLite connection. The [BM25 baseline](../evaluation/reports/bm25_baseline.md) records each question and its original ranks. The [review-section comparison](../evaluation/reports/review_section_comparison.md) gives the before-and-after results, regressions, and source-filter checks.

The review-section rule improved complete top-five evidence from 11 to 12 of 12 answerable questions and from 4 to 5 of 5 missing-information or ambiguity cases. The other 18 rankings matched the baseline, and all five simulated source filters passed. Generated answers and enterprise identity checks are outside this evaluation.

From the project root, run:

```powershell
python evaluation/evaluate_bm25.py verify-gold
python evaluation/evaluate_bm25.py run
python evaluation/evaluate_bm25.py compare
```
