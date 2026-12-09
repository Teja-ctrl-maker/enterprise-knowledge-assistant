# Local GitLab agent workflow

The workspace routes a request to a small set of specialist tasks. PostgreSQL holds the shared evidence, explicit relationships, semantic projections, and local draft receipts. Application knowledge queries use the existing read-only login. Draft state has a separate database role.

```mermaid
flowchart LR
    A[Browser or CLI] --> B[Typed request and scope]
    B --> C[Orchestrator and dependency plan]
    C --> D[Search and citation verification]
    D --> E[Shared evidence registry]
    E --> F[Summary and contributor discovery]
    C --> G[Policy checks and analytics]
    E --> H[Local action preview]
    G --> H
    H --> I[Exact-payload local approval]
    F --> J[Validated response and trace]
    G --> J
    I --> J
```

## Retrieval decisions

- Exact issue and merge-request references use GitLab's project-scoped IID. For an unscoped IID that matches multiple eligible projects, the response asks for a project through the ambiguity status. Keyword search keeps this route separate from generic numeric matches.
- Full-text ranking uses the existing GIN index to find keyword candidates and uses title matches and scoped source preferences to rank them. Compound questions allocate results across clauses. Incident, architecture, and discovery workflows can add up to four graph-linked records with a two-hop cap. Both endpoints must pass the same scope, and every link keeps its verification and evidence locator.
- Semantic search uses the local, quantized MiniLM model at a fixed revision. Its vector dimension is 384. The build generated 5,740 opening projections, with four textless records skipped. This projection design measures semantic discovery cheaply and can miss relevant later sections. Hybrid search combines up to 30 candidates per list by reciprocal rank fusion with `k = 60`. Keyword retrieval gave the best measured evidence coverage on the current suite. [Model card](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) · [Strategy results](../evaluation/reports/hybrid_retrieval.md)
- Each excerpt is checked against the retained raw-file hash and its cleaned source body before the execution registry accepts it. Unique raw spans are returned when available. The registry preserves canonical URL, original revision, collection time, heading path, and source key. Literal links in snippets remain text context and do not become citations to another record.

## Agent boundaries

| Agent | What it computes | Evidence or dependency |
| --- | --- | --- |
| Search | Checks scope, retrieves text and exact identifiers, and follows bounded explicit relationships | Pinned records and raw locators |
| Summarization | Selects verified quotes, groups incident, onboarding, or architecture evidence, and reports compatible timestamp calculations | Shared search evidence |
| Expert Finder | Scores relevant public contributor roles, merged contributions, incident involvement, and recency | Public activity on the retrieved records. Missing team ownership remains unknown. |
| Compliance | Retrieves policy excerpts and labels potential requirements or advisory language | Policies and applicable facts are required for a decision. Unknown conditions lead to human review or insufficient evidence. |
| Action | Builds a local issue, comment, report, or checklist preview and requires exact-payload approval | Search plus policy checks. No live GitLab connector is configured. |
| Analytics | Runs a predefined, scoped incident count by source severity and UTC date bounds | Native incident classification and snapshot provenance |

The default summary is extractive. To experiment with an existing local OpenAI-compatible model, set `GITLAB_LOCAL_CHAT_MODEL` and optionally `GITLAB_LOCAL_CHAT_PORT` before starting the workspace. Only the loopback chat endpoint is used. The model can reorder numbered, already verified excerpts. The validator rejects invented indexes and the extractive workflow remains available if the local model fails.

## State, approvals, and security

- The orchestrator validates its directed task plan, runs independent work in bounded parallel groups, reuses one evidence registry, and stops downstream tasks after failed dependencies. The browser and CLI expose agent status, evidence, tool name, and measured latency. Tool traces omit credentials and internal model reasoning.
- `app_user` reads the scope-filtered knowledge and retrieval schemas through predefined SQL. `workflow_runtime` can call only two approved PostgreSQL functions in the workflow schema, and has neither knowledge access nor direct draft-table access. The workflow password stays in the restricted ignored `.env`. Setup sends a SCRAM verifier to PostgreSQL.
- An action preview expires for approval after 15 minutes. PostgreSQL retains the local payload, hash, and approval receipt. Approval requires the action ID and matching preview hash. Repeat approval returns the same receipt. The approval enables local use of the draft. Live writes require their own approved integration and operation-specific authorization.
- The workspace binds to loopback and verifies the browser origin on writes to local draft state. Scope restrictions are application tests over public GitLab data. A deployed multi-user service needs enterprise authentication and per-user authorization before private data or external writes are introduced.

## Files and operations

| Path | Responsibility |
| --- | --- |
| `src/retrieval/search_gitlab.py` and `database/search_gitlab.sql` | Scoped PostgreSQL search, record hydration, raw citation verification |
| `src/retrieval/embedding.py`, `src/retrieval/hybrid.py`, `database/vector_search.sql` | Pinned model build, vector search, reciprocal rank fusion |
| `src/agents/contracts.py`, `src/agents/workflow.py`, `config/agents.json` | Validated contracts, routing, budgets, and specialist ranking weights |
| `src/agents/specialists.py` and `database/agent_facts.sql` | Domain-specific processing and predefined database tools |
| `src/agents/actions.py`, `src/agents/model.py`, `database/migrations/003_workflow_state.sql` | Durable local approval, optional quote selection, and scoped draft privileges |
| `src/agents/server.py` and `frontend/` | Loopback JSON API and browser workspace |
| `evaluation/postgres_questions.json`, `evaluation/evaluate_postgres.py`, `evaluation/compare_retrieval_modes.py` | Citation gold set and measured retrieval comparisons |
| `tests/agents/test_workflow.py` | End-to-end workflow, local API, scope, approval, and permission checks |

For a recovery from the older data-stage archive, follow the [data handover](../reports/handover.md). Then apply workflow setup and rebuild the optional vector projections using the [run commands](../README.md#run-the-workflow-workspace). The original July 2023 issue pair and all note bodies remain outside the approved snapshot.
