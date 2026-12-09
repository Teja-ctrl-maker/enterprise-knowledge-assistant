# Enterprise Knowledge Assistant data foundation

This project prepares real public GitLab records for a read-only enterprise knowledge assistant. The approved snapshot lives in local PostgreSQL on `127.0.0.1:55432`, with canonical URLs, raw-file locators, keyword search, and pgvector available for future work.

Start with the [handover](reports/handover.md), the [data dictionary](docs/data_dictionary.md), or the [project map](docs/PROJECT_STRUCTURE.md). The [acceptance report](reports/database_validation.md) and [machine-readable inventory](reports/final_data_inventory.json) contain measured results.

## Run the workflow workspace

From the project root, start the database, initialize local draft storage, and start the app.

```powershell
docker --context desktop-linux compose up -d --wait db
& '.venv/Scripts/python.exe' -B -m src.agents.actions setup
& '.venv/Scripts/python.exe' -B -m src.agents.server --port 8790
```

Open the [local workspace](http://127.0.0.1:8790/). Keyword and exact-ID retrieval work with the loaded snapshot and remain the default. An example CLI run is:

```powershell
& '.venv/Scripts/python.exe' -B -m src.agents.workflow 'Investigate Secrets Manager outage #23353 and identify contributors'
```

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

## Rebuild from the retained snapshot

Use Python 3.11 or newer, Git, Docker Desktop with the Linux engine, and `psql` on `PATH`. To set up a fresh virtual environment, run these commands.

```powershell
python -m venv .venv
& '.venv/Scripts/python.exe' -m pip install -r requirements.txt
& '.venv/Scripts/python.exe' -m pip check
```

Keep `data/raw/` and `data/manifests/` together. The Phase 3 export is under `data/processed/phase_3_gitlab/`. Git excludes this snapshot. Restore the retained files to rebuild the exact dataset, since a new acquisition against live GitLab can return different records.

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
& '.venv/Scripts/python.exe' -B 'src/database/load_gitlab.py' verify
```

If the normalized outputs are missing and the Phase 2 snapshot is intact, run `& '.venv/Scripts/python.exe' -B 'src/processing/normalize_gitlab.py' run` before loading. The loader checks the snapshot checksum and skips a previously committed identical snapshot. Use `app_user` for application reads. The administrator login is for setup and recovery.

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
