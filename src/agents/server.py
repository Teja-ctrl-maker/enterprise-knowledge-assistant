"""Serve the local GitLab workflow and its read-only evidence workspace."""

import argparse
import base64
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from threading import BoundedSemaphore

from src.agents.contracts import UserRequest
from src.agents.workflow import Workflow
from src.database.load_gitlab import ROOT


FILES = {"/": ("index.html", "text/html"), "/workspace.css": ("workspace.css", "text/css"),
         "/workspace.js": ("workspace.js", "text/javascript")}


class WorkspaceHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def host_is_allowed(self):
        return self.headers.get("Host", "").casefold() in self.server.hosts

    def authorized(self):
        expected_user = self.server.username
        expected_password = self.server.password
        if not expected_user and not expected_password:
            return True
        value = self.headers.get("Authorization", "")
        scheme, _, token = value.partition(" ")
        if scheme.casefold() != "basic":
            return False
        try:
            decoded = base64.b64decode(token, validate=True).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return False
        user, separator, password = decoded.partition(":")
        return (bool(separator)
                and hmac.compare_digest(user.encode("utf-8"), expected_user.encode("utf-8"))
                and hmac.compare_digest(password.encode("utf-8"), expected_password.encode("utf-8")))

    def guard_request(self):
        host = self.headers.get("Host", "").casefold()
        local_health = self.path == "/api/health" and host.split(":", 1)[0] in {"127.0.0.1", "localhost"}
        if not self.host_is_allowed() and not local_health:
            self.reply(403, {"error": "This workspace is not configured for this host."})
            return False
        if self.path != "/api/health" and not self.authorized():
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="Enterprise Knowledge Assistant"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return False
        return True

    def send_payload(self, status, data, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def reply(self, status, payload):
        self.send_payload(status, json.dumps(payload, ensure_ascii=True).encode("ascii"), "application/json")

    def do_GET(self):
        if not self.guard_request():
            return
        if self.path in FILES:
            filename, content_type = FILES[self.path]
            self.send_payload(200, (ROOT / "frontend" / filename).read_bytes(), content_type)
        elif self.path == "/api/health":
            self.reply(200, {"status": "ready", "external_execution": "disabled"})
        else:
            self.reply(404, {"error": "Unknown route"})

    def do_POST(self):
        if not self.guard_request():
            return
        allowed_origins = self.server.origins
        if (self.headers.get("Origin", "").casefold() not in allowed_origins
                or self.headers.get_content_type() != "application/json"):
            self.reply(403, {"error": "Requests must come from the configured workspace origin."})
            return
        if self.path not in {"/api/run", "/api/approve"}:
            self.reply(404, {"error": "Unknown route"})
            return
        if not self.server.slots.acquire(blocking=False):
            self.reply(429, {"error": "The workspace is busy. Retry after a running workflow completes."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 1 <= length <= 16384:
                raise ValueError("Request body must be between 1 and 16,384 bytes")
            self.connection.settimeout(10)
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("Expected a JSON object")
            if self.path == "/api/approve":
                if set(data) != {"action_id", "payload_sha256"}:
                    raise ValueError("An action ID and exact preview hash are required")
                result = self.server.workflow.drafts.approve(data["action_id"], data["payload_sha256"])
            else:
                if not set(data).issubset({"question", "workflow", "strategy", "kinds", "project"}):
                    raise ValueError("Unsupported request parameter")
                result = self.server.workflow.execute(UserRequest(**data))
            self.reply(200, result)
        except (ValueError, TypeError, TimeoutError) as error:
            self.reply(400, {"error": str(error)})
        finally:
            self.server.slots.release()


class WorkspaceServer(ThreadingHTTPServer):
    def __init__(self, port, host="127.0.0.1"):
        super().__init__((host, port), WorkspaceHandler)
        local_hosts = {f"127.0.0.1:{self.server_port}", f"localhost:{self.server_port}"}
        configured_hosts = {item.strip().casefold() for item in os.environ.get("APP_ALLOWED_HOSTS", "").split(",") if item.strip()}
        public_domain = os.environ.get("RAILWAY_PUBLIC_DOMAIN", "").strip().casefold()
        if public_domain:
            configured_hosts.update((public_domain, f"{public_domain}:443"))
        self.hosts = configured_hosts or local_hosts
        configured_origins = {item.strip().casefold() for item in os.environ.get("APP_ALLOWED_ORIGINS", "").split(",") if item.strip()}
        if public_domain:
            configured_origins.add(f"https://{public_domain}")
        self.origins = configured_origins or {f"http://{value}" for value in local_hosts}
        self.username = os.environ.get("WORKSPACE_USERNAME", "")
        self.password = os.environ.get("WORKSPACE_PASSWORD", "")
        if bool(self.username) != bool(self.password):
            raise ValueError("Set both WORKSPACE_USERNAME and WORKSPACE_PASSWORD, or neither")
        if host != "127.0.0.1" and (not self.username or len(self.password) < 16):
            raise ValueError("Non-loopback hosting requires a username and a password of at least 16 characters")
        self.workflow = Workflow()
        self.slots = BoundedSemaphore(3)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8790")))
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    args = parser.parse_args()
    with WorkspaceServer(args.port, args.host) as server:
        print(f"GitLab evidence workspace listening on {args.host}:{server.server_port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
