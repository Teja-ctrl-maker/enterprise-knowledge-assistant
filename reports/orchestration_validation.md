# Local orchestration validation and handover

The GitLab knowledge workspace runs locally on `127.0.0.1:8790`. The approved PostgreSQL retrieval, application workflow, and persistent local approval checks passed. [Open the workspace](http://127.0.0.1:8790/) · [Run instructions](../README.md#run-the-workflow-workspace) · [Architecture and file responsibilities](../docs/ORCHESTRATION.md)

## Actual results

| Area | Result |
| --- | --- |
| Keyword baseline | Complete top-five document evidence improved from **7/12** with assisted keywords to **12/12**. The implementation also returned supporting original excerpts for all 12, including **4/4** cross-source cases. |
| Controls and citations | **5/5** missing or ambiguous cases and **3/3** simulated exclusions passed. The last evaluation verified **360** excerpts against pinned source bodies and found unique raw spans for all of them. |
| Semantic index | PostgreSQL stored **5,740** verified 384-dimensional projections for the pinned model. Four source records had no title or body text for embedding. |
| Strategy comparison | Keyword **12/12**, semantic **7/12**, hybrid **9/12** complete cited answers in the 12-question suite. Measured warm sequential medians were **462 ms**, **348 ms**, and **844 ms**, respectively. Keyword remains the default. |
| Incident workflow | In the browser, investigation of production review #23353 completed in **311 ms**. Search, Summary, and Expert Finder shared **5** scoped records, with four explicit outbound product links. |
| Structured analytics | The real snapshot contains **225** native incidents. The scoped 2025 UTC query returned **202** of them. |
| Duration validation | The summary for review #21208 preserved the reported **4 h 53 min** and calculated **5 h 14 min** from its two UTC endpoints. [GitLab review](https://gitlab.com/gitlab-com/gl-infra/production/-/work_items/21208) |
| Action boundaries | The browser displayed the exact preview. A separate CLI workflow created a PostgreSQL-backed draft, and the running API approved it twice with one receipt. A wrong hash was rejected. Live execution reported disabled. |
| Database roles | `app_user` had a read-only default, could query vectors, and could not update knowledge or invoke draft approval. `workflow_runtime` lacked knowledge schema and direct draft-table privileges, and could invoke the approved draft function. |
| Automated tests | **11** agent, API, retrieval-scope, and approval tests, **5** ingestion tests, and **6** normalization tests passed. The project-local dependency check passed. |

See the [20-case evaluation](../evaluation/reports/postgres_retrieval.md) and the [strategy comparison](../evaluation/reports/hybrid_retrieval.md) for per-question ranks and metrics.

## Commands executed

```powershell
docker desktop start --detach
docker --context desktop-linux compose up -d --wait db
& '.venv/Scripts/python.exe' -m pip install --only-binary=:all: onnxruntime==1.32.0 tokenizers==0.23.3
& '.venv/Scripts/python.exe' -B -m src.retrieval.embedding build
& '.venv/Scripts/python.exe' -B -m src.agents.actions setup
& '.venv/Scripts/python.exe' -B -m src.agents.server --port 8790
& '.venv/Scripts/python.exe' -B -m unittest discover -s tests/agents -v
& '.venv/Scripts/python.exe' -B -m unittest discover -s tests/ingestion -v
& '.venv/Scripts/python.exe' -B -m unittest discover -s tests/processing -v
& '.venv/Scripts/python.exe' -B -m evaluation.evaluate_postgres --write-report
& '.venv/Scripts/python.exe' -B -m evaluation.compare_retrieval_modes --write-report
& '.venv/Scripts/python.exe' -m pip check
```

Separate checks compared PostgreSQL migration versions 1–3, counted vectors and dimensions, checked schema privileges, inspected the local `.env` ACL, and verified that credentials, model binaries, and the data directory are ignored by Git. The 5,744-row knowledge fingerprint still matched the Phase 6 inventory after integration.

## Recovered issues

- Docker Desktop was stopped at the start. Starting the existing Linux engine and Compose service restored the approved database.
- The first keyword run retrieved both records for P09 while its citation preview missed the relevant probe-and-restart line. Scoring excerpts with the appropriate question clause and cause signal recovered that evidence without dropping the earlier assisted hits.
- The first draft-role assertion asked PostgreSQL to resolve a table name inside a schema the role cannot use. The denial was expected for the role. Using a catalog object ID let the test inspect the privilege without trying to access the forbidden schema.

## Limits and recovery

The evaluation questions were used while developing ranking and excerpt selection. These results establish regression performance on that fixed set. Held-out accuracy, business impact, the optional local chat endpoint, enterprise authentication, and live GitLab writes remain untested or unconfigured. Public notes, out-of-snapshot records, and current team ownership remain coverage gaps. The previous Phase 6 archive predates the vector and workflow migrations. The documented rebuild applies those migrations after restoring or loading the knowledge snapshot.
