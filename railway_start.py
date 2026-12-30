"""Initialize the approved public snapshot once, then serve the workspace."""

import os
from pathlib import Path
import subprocess
import sys
import time
from datetime import datetime, timezone
import json

from src.database.load_gitlab import ROOT, connection, hash_file, snapshot_variables
from src.retrieval.embedding import MODEL_HASH, MODEL_ID, obtain_model

HANDBOOK_REVISION = "9ace3bdcc0443d33122a7fe10049c1d4306aceb7"
HANDBOOK_URL = "https://gitlab.com/gitlab-com/content-sites/handbook"


def run(*command, env=None, **kwargs):
    try:
        subprocess.run(command, cwd=ROOT, env=env, check=True, **kwargs)
    except (subprocess.SubprocessError, OSError) as error:
        status = getattr(error, "returncode", None)
        reason = f"exit status {status}" if status is not None else "execution error"
        raise RuntimeError(f"Command {Path(command[0]).name!r} failed with {reason}") from None


def wait_for_database():
    dsn, env = connection("bootstrap_admin")
    env.update(PGCONNECT_TIMEOUT="5")
    last_error = None
    for _ in range(60):
        result = subprocess.run(
            ["psql", "-X", "-w", "-qAt", "--set=ON_ERROR_STOP=1", f"--dbname={dsn}", "--command=SELECT 1"],
            cwd=ROOT, env=env, capture_output=True, text=True,
        )
        if result.returncode == 0:
            return
        last_error = result.stderr.strip()
        time.sleep(2)
    raise RuntimeError(f"PostgreSQL did not become ready: {last_error or 'connection timed out'}")


def prepare_handbook():
    manifest_path = ROOT / "data/manifests/phase_1_handbook.json"
    if manifest_path.is_file():
        return
    handbook = ROOT / "data/raw/handbook"
    handbook.parent.mkdir(parents=True, exist_ok=True)
    run("git", "init", str(handbook))
    run("git", "-C", str(handbook), "-c", "credential.helper=", "fetch", "--depth", "1",
        f"{HANDBOOK_URL}.git", HANDBOOK_REVISION)
    run("git", "-C", str(handbook), "-c", "core.longpaths=true", "checkout", "--detach", "FETCH_HEAD")
    tree = subprocess.check_output(["git", "-C", str(handbook), "rev-parse", "HEAD^{tree}"],
                                   cwd=ROOT, text=True).strip()
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps({
        "commit": HANDBOOK_REVISION,
        "tree": tree,
        "source_url": HANDBOOK_URL,
        "handbook_content_license": "CC BY-SA 4.0",
        "snapshot_recorded_at_utc": datetime.now(timezone.utc).isoformat(),
    }, indent=2) + "\n", encoding="utf-8")


def initialize():
    bootstrap_application_role()
    manifest = ROOT / "data/manifests/phase_3_gitlab.json"
    if not manifest.is_file():
        prepare_handbook()
        run(sys.executable, "-B", "src/ingestion/collect_gitlab.py", "collect")
        run(sys.executable, "-B", "src/processing/normalize_gitlab.py", "run")
    run(sys.executable, "-B", "src/ingestion/collect_gitlab.py", "verify")
    run(sys.executable, "-B", "src/processing/normalize_gitlab.py", "verify")
    run(sys.executable, "-B", "src/database/load_gitlab.py", "migrate")

    vector_migration = ROOT / "database/migrations/002_retrieval_vectors.sql"
    dsn, env = connection("bootstrap_admin")
    env["GITLAB_VECTOR_MIGRATION_SHA256"] = hash_file(vector_migration)
    run("psql", "-X", "-w", "-q", "--set=ON_ERROR_STOP=1", f"--dbname={dsn}",
        "--file", str(vector_migration), env=env)
    backup_and_replace_snapshot_if_requested()
    run(sys.executable, "-B", "src/database/load_gitlab.py", "load")
    run(sys.executable, "-B", "-m", "src.agents.actions", "setup")
    run(sys.executable, "-B", "src/database/load_gitlab.py", "verify")
    ensure_embeddings()


def backup_and_replace_snapshot_if_requested():
    if os.environ.get("RAILWAY_REPLACE_SNAPSHOT") != "1":
        return

    manifest = snapshot_variables()
    dsn, env = connection("bootstrap_admin")
    mismatch = subprocess.check_output(
        ["psql", "-X", "-w", "-qAt", "--set=ON_ERROR_STOP=1",
         f"--set=snapshot_id={manifest['snapshot_id']}",
         f"--set=snapshot_hash={manifest['snapshot_sha256']}", f"--dbname={dsn}"],
        input=(
            "SELECT count(*) FROM enterprise.ingestion_runs "
            "WHERE snapshot_id <> :'snapshot_id' "
            "OR snapshot_sha256 <> :'snapshot_hash';\n"
        ), cwd=ROOT, env=env, encoding="utf-8", timeout=30,
    ).strip()
    if mismatch == "0":
        return

    backup_dir = ROOT / "data/backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup_path = backup_dir / "railway_before_snapshot_replacement.dump"
    if backup_path.exists():
        raise RuntimeError("Snapshot replacement stopped: the safety backup path already exists")

    run("pg_dump", "--no-password", "--format=custom", f"--dbname={dsn}",
        f"--file={backup_path}", env=env, timeout=300)
    try:
        subprocess.run(
            ["pg_restore", "--list", str(backup_path)], cwd=ROOT, env=env,
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60,
        )
    except (subprocess.SubprocessError, OSError):
        raise RuntimeError("Snapshot replacement stopped: the PostgreSQL backup did not validate") from None

    digest = hash_file(backup_path)
    print(f"Verified PostgreSQL backup: {backup_path.relative_to(ROOT)} "
          f"({backup_path.stat().st_size} bytes, sha256={digest})", flush=True)
    run("psql", "-X", "-w", "-q", "--set=ON_ERROR_STOP=1", f"--dbname={dsn}",
        "--file", "database/reset_phase_5.sql", env=env, timeout=120)
    print("Cleared only the prior Phase 5 snapshot after backup verification", flush=True)


def bootstrap_application_role():
    password = os.environ.get("POSTGRES_APP_PASSWORD", "")
    if len(password) < 32 or any(character not in "0123456789abcdef" for character in password):
        raise RuntimeError("Set POSTGRES_APP_PASSWORD to a 64-character lowercase hex password")
    dsn, env = connection("bootstrap_admin")
    env["GITLAB_APP_PASSWORD"] = password
    sql = "\\getenv app_password GITLAB_APP_PASSWORD\n" + "\n".join((
        "SELECT 'CREATE ROLE app_user LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS'",
        "WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'app_user')",
        "\\gexec",
        "ALTER ROLE app_user PASSWORD :'app_password';",
        "REVOKE ALL ON DATABASE enterprise_knowledge FROM PUBLIC;",
        "REVOKE CREATE ON SCHEMA public FROM PUBLIC;",
        "GRANT CONNECT ON DATABASE enterprise_knowledge TO app_user;",
        "GRANT USAGE ON SCHEMA public TO app_user;",
        "ALTER ROLE app_user IN DATABASE enterprise_knowledge SET default_transaction_read_only = on;",
    ))
    run("psql", "-X", "-w", "-q", "--set=ON_ERROR_STOP=1", f"--dbname={dsn}",
        input=sql + "\n", env=env, text=True, timeout=15)


def ensure_embeddings():
    manifest = snapshot_variables()
    dsn, env = connection("bootstrap_admin")
    env.update(GITLAB_EMBEDDING_MODEL=MODEL_ID, GITLAB_EMBEDDING_HASH=MODEL_HASH,
               GITLAB_SNAPSHOT_HASH=manifest["snapshot_sha256"])
    query = (
        "SELECT COALESCE((SELECT rows_indexed FROM retrieval.models "
        "WHERE model_id = :'model_id' AND model_sha256 = :'model_hash' "
        "AND snapshot_sha256 = :'snapshot_hash'), 0), "
        "(SELECT count(*) FROM retrieval.document_embeddings WHERE model_id = :'model_id');"
    )
    env["GITLAB_EMBEDDING_MODEL"] = MODEL_ID
    env["GITLAB_EMBEDDING_HASH"] = MODEL_HASH
    env["GITLAB_SNAPSHOT_HASH"] = manifest["snapshot_sha256"]
    sql = "\\getenv model_id GITLAB_EMBEDDING_MODEL\n\\getenv model_hash GITLAB_EMBEDDING_HASH\n\\getenv snapshot_hash GITLAB_SNAPSHOT_HASH\n" + query
    output = subprocess.check_output(
        ["psql", "-X", "-w", "-qAt", "--set=ON_ERROR_STOP=1", f"--dbname={dsn}"],
        input=sql, cwd=ROOT, env=env, encoding="utf-8", timeout=15,
    ).strip()
    indexed, stored = (int(value) for value in output.split("|", 1))
    if indexed > 0 and indexed == stored:
        obtain_model()
        print(f"Verified existing semantic index: {indexed} projections", flush=True)
        return
    run(sys.executable, "-B", "-m", "src.retrieval.embedding", "build")


def main():
    if not os.environ.get("DATABASE_URL"):
        raise RuntimeError("Railway database reference DATABASE_URL is required")
    wait_for_database()
    initialize()
    os.environ.pop("DATABASE_URL", None)
    os.environ.pop("POSTGRES_APP_PASSWORD", None)
    os.execv(sys.executable, [sys.executable, "-B", "-m", "src.agents.server", "--host", "0.0.0.0"])


if __name__ == "__main__":
    main()
