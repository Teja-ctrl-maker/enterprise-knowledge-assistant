"""Store local previews in PostgreSQL and bind approval to their exact payload."""

import argparse
from base64 import b64encode
from hashlib import pbkdf2_hmac, sha256
from hmac import digest
import json
import os
import re
from secrets import token_bytes, token_hex
import subprocess
from uuid import UUID, uuid4

from src.database.load_gitlab import ROOT, connection, hash_file


MIGRATION = ROOT / "database/migrations/003_workflow_state.sql"
CALLS = {
    "save": "SELECT workflow.save_draft(:'action_id'::uuid, :'payload'::jsonb, :'digest', :'external'::boolean);",
    "approve": "SELECT workflow.approve_draft(:'action_id'::uuid, :'digest');",
}


def payload_hash(payload):
    return sha256(json.dumps(payload, sort_keys=True, ensure_ascii=True).encode("ascii")).hexdigest()


def scram_verifier(password):
    salt = token_bytes(16)
    secret = pbkdf2_hmac("sha256", password.encode("ascii"), salt, 4096)
    stored = sha256(digest(secret, b"Client Key", "sha256")).digest()
    server = digest(secret, b"Server Key", "sha256")
    salt64, stored64, server64 = (b64encode(v).decode("ascii") for v in (salt, stored, server))
    return f"SCRAM-SHA-256$4096:{salt64}" + "$" + f"{stored64}:{server64}"


def setup():
    path = ROOT / ".env"
    password = os.environ.get("WORKFLOW_DB_PASSWORD")
    if password is None and path.is_file():
        values = dict(line.split("=", 1) for line in path.read_text(encoding="utf-8").splitlines()
                      if line.strip() and not line.lstrip().startswith("#") and "=" in line)
        password = values.get("WORKFLOW_DB_PASSWORD")
    if password is None:
        password = token_hex(32)
        with path.open("a", encoding="ascii") as dotenv:
            dotenv.write(f"\nWORKFLOW_DB_PASSWORD={password}\n")
    if re.fullmatch("[0-9a-f]{64}", password) is None:
        raise ValueError("Invalid project-local workflow credential")
    dsn, env = connection("bootstrap_admin")
    env.update(GITLAB_WORKFLOW_MIGRATION_SHA256=hash_file(MIGRATION),
               GITLAB_WORKFLOW_VERIFIER=scram_verifier(password))
    subprocess.run(["psql", "-X", "-w", "-q", "--set=ON_ERROR_STOP=1", f"--dbname={dsn}",
                    "--file", str(MIGRATION)], cwd=ROOT, env=env, check=True, timeout=20)
    print("Workflow draft storage configured")


class DraftBoard:
    @staticmethod
    def call(operation, **parameters):
        dsn, env = connection("workflow_runtime")
        lines = [r"\set VERBOSITY terse", r"\set SHOW_CONTEXT never", "SET statement_timeout = '5s';"]
        for key, value in parameters.items():
            variable = f"GITLAB_WORKFLOW_{key.upper()}"
            env[variable] = value
            lines.append(fr"\getenv {key} {variable}")
        lines.append(CALLS[operation])
        output = subprocess.check_output(["psql", "-X", "-w", "-qAt", "--set=ON_ERROR_STOP=1", f"--dbname={dsn}"],
                                         input="\n".join(lines) + "\n", cwd=ROOT, env=env,
                                         encoding="utf-8", timeout=10).strip()
        return json.loads(output) if output else None

    def add(self, payload, external_requested):
        return self.call("save", action_id=str(uuid4()), payload=json.dumps(payload, ensure_ascii=True),
                         digest=payload_hash(payload), external=str(external_requested).lower())

    def approve(self, action_id, digest):
        if not isinstance(action_id, str) or not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError("Action ID and exact preview hash are required")
        receipt = self.call("approve", action_id=str(UUID(action_id)), digest=digest)
        if receipt is None:
            raise ValueError("Approval does not match an active draft")
        return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("setup",))
    parser.parse_args()
    setup()
