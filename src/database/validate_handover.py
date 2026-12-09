"""Verify the GitLab database or test restart and restore in the local Compose project."""

import argparse
from datetime import datetime, timezone
import json
import subprocess
import sys
import time

from load_gitlab import ROOT, SQL, connection, hash_file, verification_variables


PRIMARY = "enterprise_knowledge"
DOCKER = ["docker", "--context", "desktop-linux"]
COMPOSE = [*DOCKER, "compose"]


def run(command, **options):
    return subprocess.check_output(command, cwd=ROOT, text=True, encoding="utf-8", **options).strip()


def pg(client, role, database, *args):
    dsn, env = connection(role, database)
    flags = ["-X", "--set=ON_ERROR_STOP=1"] if client == "psql" else []
    return run([client, "--no-password", f"--dbname={dsn}", *flags, *args], env=env)


def inspect(database):
    pg("psql", "app_user", database, *verification_variables(), "--file", SQL["verify"])
    result = pg("psql", "app_user", database, "-qAt", "--file", "database/verify_phase_6.sql")
    facts = [json.loads(line) for line in result.splitlines()]
    table_rows = [entry for entry in facts if entry["type"] == "table"]
    keys = [entry for entry in facts if entry["type"] == "foreign_key"]
    profile = next(entry for entry in facts if entry["type"] == "profile")
    server = facts[0]
    if (len(table_rows) != 17 or not keys or any(key["orphans"] for key in keys)
            or profile["duplicate_source_keys"] or server["database"] != database
            or not server["vector"] or server["vector_distance"] != 1
            or sum(entry["type"] == "sample" for entry in facts) != 6):
        raise RuntimeError(f"Phase 6 integrity check failed for {database}")
    return {"server": server, "data": facts[1:]}


def database_volume(container):
    mounts = json.loads(run([*DOCKER, "inspect", "--format", "{{json .Mounts}}", container]))
    return next(m["Name"] for m in mounts if m["Type"] == "volume"
                and m["Destination"] == "/var/lib/postgresql/data")


def backup_tool(client, database, *args, **streams):
    # Use the client shipped with the server so restore cannot emit newer session settings.
    subprocess.run(
        [*COMPOSE, "exec", "-T", "db", client, "--no-password",
         "--username=bootstrap_admin", f"--dbname={database}", *args],
        cwd=ROOT, check=True, **streams,
    )


def recovery_test():
    container = run([*COMPOSE, "ps", "-q", "db"])
    volume = database_volume(container)
    before = inspect(PRIMARY)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    restore_database = f"enterprise_knowledge_restore_{timestamp}"
    destination = ROOT / "data/backups"
    destination.mkdir(exist_ok=True)
    archive = destination / f"enterprise_knowledge_{timestamp}.dump"
    start = time.monotonic()
    with archive.open("xb") as backup:
        backup_tool("pg_dump", PRIMARY, "--format=custom", stdout=backup)
    backup_seconds = round(time.monotonic() - start, 2)
    archive_hash = hash_file(archive)
    print(f"Local archive written to {archive.relative_to(ROOT)}. Restarting Compose db.", file=sys.stderr)

    start = time.monotonic()
    run([*COMPOSE, "restart", "--timeout", "15", "db"])
    deadline = time.monotonic() + 45
    while run([*DOCKER, "inspect", "--format", "{{.State.Health.Status}}", container]) != "healthy":
        if time.monotonic() >= deadline:
            raise RuntimeError("Compose database did not report healthy within 45 seconds")
        time.sleep(1)
    restart_seconds = round(time.monotonic() - start, 2)
    after = inspect(PRIMARY)
    if (before["server"]["started_utc"] == after["server"]["started_utc"]
            or run([*COMPOSE, "ps", "-q", "db"]) != container or database_volume(container) != volume
            or after["data"] != before["data"]):
        raise RuntimeError("Restart did not preserve the verified database")

    print(f"Restart verified. Restoring into separate database {restore_database}.", file=sys.stderr)
    pg("psql", "bootstrap_admin", PRIMARY, "-c", f"CREATE DATABASE {restore_database} TEMPLATE template0",
       "-c", f"REVOKE ALL ON DATABASE {restore_database} FROM PUBLIC")
    if hash_file(archive) != archive_hash:
        raise RuntimeError("Backup checksum changed before restore")
    start = time.monotonic()
    with archive.open("rb") as backup:
        backup_tool("pg_restore", restore_database, "--single-transaction", "--exit-on-error", stdin=backup)
    restore_seconds = round(time.monotonic() - start, 2)
    # The renamed test database needs database-level settings that pg_restore --create would target at the original name.
    pg("psql", "bootstrap_admin", restore_database, "--single-transaction",
       "-c", f"GRANT CONNECT ON DATABASE {restore_database} TO app_user",
       "-c", f"GRANT TEMPORARY ON DATABASE {restore_database} TO knowledge_loader",
       "-c", f"ALTER ROLE app_user IN DATABASE {restore_database} SET default_transaction_read_only = on")
    restored = inspect(restore_database)
    final = inspect(PRIMARY)
    if (restored["data"] != before["data"] or final != after
            or restored["server"]["vector"] != after["server"]["vector"]):
        raise RuntimeError("Restore or source checkpoint differs from the verified baseline")
    return {
        "primary": after,
        "primary_started_before_utc": before["server"]["started_utc"],
        "restore_server": restored["server"],
        "database_volume": volume,
        "archive": {"file": archive.relative_to(ROOT).as_posix(), "bytes": archive.stat().st_size,
                    "sha256": archive_hash},
        "timings_seconds": {"backup": backup_seconds, "restart_to_healthy": restart_seconds,
                            "restore_transaction": restore_seconds},
        "fingerprints_equal_after_restart_and_restore": True,
        "primary_unchanged_by_restore": True,
        "read_only_application_checks_passed_on_both_databases": True,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("verify", "recovery-test"))
    try:
        action = parser.parse_args().action
        result = inspect(PRIMARY) if action == "verify" else recovery_test()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error)) from None
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
