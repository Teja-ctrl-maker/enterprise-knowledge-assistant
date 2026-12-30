"""Apply and verify the Phase 5 database load using the installed psql client."""

import argparse
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import subprocess


ROOT = Path(__file__).resolve().parents[2]
SQL = {
    "migrate": "database/migrations/001_gitlab_schema.sql",
    "load": "database/load_phase_5.sql",
    "verify": "database/verify_phase_5.sql",
}
MANIFEST = ROOT / "data/manifests/phase_3_gitlab.json"
NORMALIZED = "data/processed/phase_3_gitlab"
TABLES = ("items", "contributors", "item_contributors", "relationships")


def hash_file(path):
    with path.open("rb") as file:
        return file_digest(file, "sha256").hexdigest()


def snapshot_variables():
    manifest_bytes = MANIFEST.read_bytes()
    manifest = json.loads(manifest_bytes)
    counts = {}
    for table in TABLES:
        relative_path = f"{NORMALIZED}/{table}.jsonl"
        if hash_file(ROOT / relative_path) != manifest["outputs"][relative_path]:
            raise ValueError(f"Normalized input checksum mismatch for {table}")
        counts[table] = manifest["counts"][table]
    return {
        "snapshot_id": f"phase-3:{manifest['parent_snapshot']}",
        "snapshot_sha256": sha256(manifest_bytes).hexdigest(),
        "snapshot_counts": json.dumps(counts),
        "snapshot_parameters": json.dumps({
            "parent_snapshot": manifest["parent_snapshot"],
            "manifest": MANIFEST.relative_to(ROOT).as_posix(),
            "quarantine_events": manifest["counts"]["quarantine_events"],
        }),
    }


def connection(role, database="enterprise_knowledge"):
    deployed_url = {
        "bootstrap_admin": os.environ.get("DATABASE_URL"),
        "app_user": os.environ.get("APP_DATABASE_URL"),
        "workflow_runtime": os.environ.get("WORKFLOW_DATABASE_URL"),
    }.get(role)
    if deployed_url:
        env = {key: value for key, value in os.environ.items() if not key.upper().startswith("PG")}
        env.update(PGCLIENTENCODING="UTF8", PGCONNECT_TIMEOUT="10")
        return deployed_url, env
    secret = {"app_user": "APP_DB_PASSWORD", "bootstrap_admin": "POSTGRES_ADMIN_PASSWORD",
              "workflow_runtime": "WORKFLOW_DB_PASSWORD"}[role]
    settings = dict(
        line.split("=", 1) for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#") and "=" in line
    )
    password = settings.get(secret, "")
    if re.fullmatch("[0-9a-f]{64}", password) is None:
        raise ValueError(f"Missing or invalid project-local {secret}")
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("PG")}
    env.update(PGPASSWORD=password, PGCLIENTENCODING="UTF8", PGCONNECT_TIMEOUT="5")
    return f"postgresql://{role}@127.0.0.1:55432/{database}", env


def verification_variables():
    variables = {"migration_sha256": hash_file(ROOT / SQL["migrate"])}
    variables.update(snapshot_variables())
    return [f"--set={key}={value}" for key, value in variables.items()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=SQL)
    action = parser.parse_args().action
    role = "app_user" if action == "verify" else "bootstrap_admin"
    try:
        dsn, env = connection(role)
        variables = ([f"--set=migration_sha256={hash_file(ROOT / SQL['migrate'])}"]
                     if action == "migrate" else verification_variables())
        result = subprocess.run(
            [
                "psql", "-X", "--no-password", "--set=ON_ERROR_STOP=1",
                f"--dbname={dsn}", *variables, "--file", SQL[action],
            ],
            cwd=ROOT,
            env=env,
        )
    except (OSError, ValueError, KeyError) as error:
        raise SystemExit(str(error)) from None
    if result.returncode:
        raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
