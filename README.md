# Enterprise Knowledge Assistant

An AI engineering project that answers questions about public GitLab engineering records with verifiable source evidence. A custom orchestrator routes requests to six specialists for search, summarization, contributor discovery, policy review, incident analytics, and action drafting. The browser workspace and CLI use the same workflow.

The evaluated snapshot contains **5,744 records** across the GitLab Handbook, product documentation, production incidents, issues, and merge requests. PostgreSQL provides full-text search and scoped identifier lookups. Local MiniLM embeddings and pgvector support semantic and hybrid search. Verified excerpts carry a canonical URL, source version, and original line range when it can be uniquely established. Drafts support local preview and approval. Live GitLab writes are disabled.

## How it works

```mermaid
flowchart LR
    A[Browser or CLI] --> B[Workflow orchestrator]
    B --> C[Specialist agents]
    C --> D[Scoped PostgreSQL queries]
    D --> E[Verified excerpts and explicit links]
    E --> F[Cited findings and execution trace]
```

See the [workflow design](docs/ORCHESTRATION.md), the [data dictionary](docs/data_dictionary.md), and the [project map](docs/PROJECT_STRUCTURE.md).

## Evaluation

| Check | Measured result |
| --- | --- |
| Development retrieval | Complete top-five evidence improved from **7/12** with manually prepared keyword queries to **12/12** with the implemented keyword path. |
| Retrieval by strategy | Complete cited evidence on the same 12 development questions was **12/12 keyword**, **7/12 semantic**, and **9/12 hybrid**. Keyword is the default. |
| Held-out workflow | **12/12** expected agent routes, with **4 fully fulfilled**, **6 partial**, and **2 failed** runs. |
| Held-out evidence | The expected source records appeared in all eight text-grounded runs. **7/13** expected excerpt groups passed the exact evidence check. |

The held-out run exposed gaps in summarizing the confirmed cause and mitigation, carrying retrieved details into the final answer, and writing the requested comment body. The [development retrieval report](evaluation/reports/postgres_retrieval.md), [strategy comparison](evaluation/reports/hybrid_retrieval.md), and [held-out evaluation](evaluation/reports/heldout_workflow.md) show the methods and individual results.

## Run the workflow workspace

These commands assume the local snapshot has been loaded. For a fresh clone, follow [data and database setup](#set-up-the-data-and-database) first. From the project root, start the database, initialize local draft storage, and start the app.

```powershell
docker --context desktop-linux compose up -d --wait db
& '.venv/Scripts/python.exe' -B -m src.agents.actions setup
& '.venv/Scripts/python.exe' -B -m src.agents.server --port 8790
```

Open the [local workspace](http://127.0.0.1:8790/). The CLI runs the same investigation workflow.

```powershell
& '.venv/Scripts/python.exe' -B -m src.agents.workflow 'Investigate Secrets Manager outage #23353 and identify contributors'
```

## Deploy on Railway

The Railway app uses the same PostgreSQL schema and read-only search role as the local workspace. `Dockerfile` packages the Python workspace and PostgreSQL client. Run a pinned PostgreSQL 16 pgvector image as a private Railway service. Attach persistent Railway volumes to `/var/lib/postgresql/data` on PostgreSQL and `/app/data` on the app. The app volume also stores the verified MiniLM model under `/app/data/models/artifacts/minilm`.

On its first start with an empty database, `railway_start.py` waits for PostgreSQL, checks out the pinned public GitLab Handbook revision, runs the bounded public collection and normalization steps, applies database migrations, loads the snapshot, and verifies the read-only application role. If PostgreSQL already contains a complete snapshot, startup verifies and serves that database without recollecting or overwriting it. It then builds or checks the pinned MiniLM vector index and starts the workspace on Railway's `PORT`. The `/app/data` volume preserves collected files and model artifacts across deploys. The app uses `APP_DATABASE_URL` for read-only retrieval and `WORKFLOW_DATABASE_URL` for isolated local draft storage.

Set app service variable `GITLAB_MODEL_ROOT=/app/data/models/artifacts/minilm`. Set database service variables `POSTGRES_USER=bootstrap_admin`, `POSTGRES_DB=enterprise_knowledge`, `POSTGRES_PASSWORD`, and `POSTGRES_APP_PASSWORD`. Set app service variables `DATABASE_URL`, `APP_DATABASE_URL`, `WORKFLOW_DATABASE_URL`, `WORKFLOW_DB_PASSWORD`, `WORKSPACE_USERNAME`, and `WORKSPACE_PASSWORD` using Railway's private service references. Use separate generated passwords for admin, read-only search, draft storage, and browser access. The app creates restricted database roles during initialization and removes the admin URL from the serving process. `WORKSPACE_PASSWORD` must be at least 16 characters. Generate a Railway domain only after these values are present; the app accepts its Railway domain and requires HTTP Basic authentication for non-loopback access. The database stays private.

The first deployment can take longer than an ordinary web build because it collects and verifies the approved GitLab snapshot before the health check passes. It needs outbound HTTPS to GitLab and persistent volume capacity for the pinned source files. Dataset files and secrets remain out of GitHub.

To prepare the optional semantic and hybrid modes on another local checkout, install their separate dependencies and build the pinned embeddings.

```powershell
& '.venv/Scripts/python.exe' -m pip install --only-binary=:all: -r requirements-semantic.txt
& '.venv/Scripts/python.exe' -B -m src.retrieval.embedding build
```

The index job downloads only the pinned local model artifacts and verifies their hashes. Public GitLab source text and questions are embedded on this machine. The [workflow design](docs/ORCHESTRATION.md) explains permissions, graph traversal, local approvals, and recovery. The [workflow validation report](reports/orchestration_validation.md) records measured outcomes.

## Verify the current project

Run these PowerShell commands from the project root with Docker Desktop running and the project's `.venv`, `.env`, and retained snapshot present.

```powershell
docker --context desktop-linux compose config --quiet
docker --context desktop-linux compose up -d --wait db
& '.venv/Scripts/python.exe' -B 'src/ingestion/collect_gitlab.py' verify
& '.venv/Scripts/python.exe' -B 'src/processing/normalize_gitlab.py' verify
& '.venv/Scripts/python.exe' -B 'src/database/validate_handover.py' verify
```

The last command prints table counts, full-row fingerprints, and sample citation locators as JSON. It connects as `app_user` and checks that PostgreSQL rejects an update.

## Set up the data and database

The documented build uses PowerShell **7** on Windows, CPython **3.14 x64** for the pinned wheel in `requirements.txt`, Git, Docker Desktop with the Linux engine, and `psql` on `PATH`. From the project root, create the virtual environment.

```powershell
py -3.14 -m venv .venv
& '.venv/Scripts/python.exe' -m pip install -r requirements.txt
& '.venv/Scripts/python.exe' -m pip check
```

The repository contains source code, schemas, tests, and evaluation reports. The exact benchmark data lives in the local snapshot. To reproduce it, restore `data/raw/` and `data/manifests/` together, plus `data/processed/phase_3_gitlab/` if available. If only the normalized outputs are missing, rebuild them with `& '.venv/Scripts/python.exe' -B 'src/processing/normalize_gitlab.py' run`.

### Collect fresh public data

Use this path in a fresh clone if you lack a retained snapshot. The repository pins the handbook and product documentation revisions and bounds the API collection. GitLab can edit or remove issues and merge requests, so a fresh collection can differ from the benchmark. The published answers, fixed counts in the database acceptance checker, and evaluation fixtures describe the retained snapshot.

```powershell
$handbook = 'data/raw/handbook'
$revision = '9ace3bdcc0443d33122a7fe10049c1d4306aceb7'
$source = 'https://gitlab.com/gitlab-com/content-sites/handbook'
if (Test-Path -LiteralPath 'data/manifests/phase_1_handbook.json') { throw 'Use the existing handbook snapshot' }
git init $handbook
if ($LASTEXITCODE -ne 0) { throw 'Could not initialize the handbook checkout' }
git -C $handbook -c credential.helper= fetch --depth 1 "$source.git" $revision
if ($LASTEXITCODE -ne 0) { throw 'Could not fetch the pinned handbook revision' }
git -C $handbook -c core.longpaths=true checkout --detach FETCH_HEAD
if ($LASTEXITCODE -ne 0) { throw 'Could not check out the handbook' }
$tree = git -C $handbook rev-parse 'HEAD^{tree}'
if ($LASTEXITCODE -ne 0) { throw 'Could not resolve the handbook tree' }
New-Item -ItemType Directory -Force -Path 'data/manifests' | Out-Null
[ordered]@{
    commit = $revision
    tree = $tree
    source_url = $source
    handbook_content_license = 'CC BY-SA 4.0'
    snapshot_recorded_at_utc = [DateTime]::UtcNow.ToString('o')
} | ConvertTo-Json | Set-Content -Encoding utf8NoBOM 'data/manifests/phase_1_handbook.json'
& '.venv/Scripts/python.exe' -B 'src/ingestion/collect_gitlab.py' collect
if ($LASTEXITCODE -ne 0) { throw 'GitLab collection failed' }
& '.venv/Scripts/python.exe' -B 'src/processing/normalize_gitlab.py' run
```

GitLab's handbook and documentation licensing statements apply to their respective content. Review source-specific terms for issue and merge-request material before redistributing it. [Source coverage and licensing](reports/phase_2_collection.md#collection-method-and-provenance)

### Initialize and load PostgreSQL

Keep the existing `.env` for an initialized database volume because PostgreSQL already stores password hashes for those credentials. Use the following block only for a fresh volume with no `.env`. It restricts the file before writing two generated local passwords.

```powershell
if (Test-Path -LiteralPath '.env') { throw 'Use the existing .env for this project' }
New-Item -ItemType File -Path '.env' | Out-Null
$projectOwnerSid = '*' + [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
icacls '.env' /inheritance:r /grant:r "$($projectOwnerSid):(F)" '*S-1-5-18:(F)' '*S-1-5-32-544:(F)'
if ($LASTEXITCODE -ne 0) { throw 'Could not restrict .env permissions' }
@'
from pathlib import Path
from secrets import token_hex
Path('.env').write_text(
    f'POSTGRES_ADMIN_PASSWORD={token_hex(32)}\nAPP_DB_PASSWORD={token_hex(32)}\n',
    encoding='ascii',
)
'@ | & '.venv/Scripts/python.exe' -B -
```

Start the service, validate the retained snapshot, and load the database.

```powershell
docker --context desktop-linux compose up -d --wait db
& '.venv/Scripts/python.exe' -B 'src/ingestion/collect_gitlab.py' verify
& '.venv/Scripts/python.exe' -B 'src/processing/normalize_gitlab.py' verify
& '.venv/Scripts/python.exe' -B 'src/database/load_gitlab.py' migrate
& '.venv/Scripts/python.exe' -B 'src/database/load_gitlab.py' load
```

The loader checks the snapshot checksum and skips a previously committed identical snapshot. Application searches use the read-only `app_user` login. The administrator login is for setup and recovery. See the [database acceptance report](reports/database_validation.md) and the [handover](reports/handover.md).

## Test restart and recovery

This command briefly restarts the project database. It creates an archive under the ignored `data/backups/` directory, restores it into a new local test database, and verifies both databases through `app_user`. It prints the archive path and checksum, the restore database name, and the comparison results.

```powershell
& '.venv/Scripts/python.exe' -B 'src/database/validate_handover.py' recovery-test
```

The recovery tool uses the PostgreSQL clients in the pinned container. Each run retains the archive and the test database, so allow space for another database copy. Keep the archive within the local access controls. A restore on a fresh cluster also requires the pgvector extension files, roles, and database grants described in the [handover](reports/handover.md).

## Run the software tests

```powershell
& '.venv/Scripts/python.exe' -B -m unittest discover -s tests/ingestion -v
& '.venv/Scripts/python.exe' -B -m unittest discover -s tests/processing -v
& '.venv/Scripts/python.exe' -B -m unittest discover -s tests/agents -v
& '.venv/Scripts/python.exe' -B -m evaluation.evaluate_postgres
& '.venv/Scripts/python.exe' -B -m evaluation.compare_retrieval_modes
```
