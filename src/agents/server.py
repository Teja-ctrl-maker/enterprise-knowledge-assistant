"""Serve the local GitLab workflow and its read-only evidence workspace."""

import argparse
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

    def host_is_local(self):
        return self.headers.get("Host") in self.server.hosts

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
        if not self.host_is_local():
            self.reply(403, {"error": "This workspace is not available at this address."})
        elif self.path in FILES:
            filename, content_type = FILES[self.path]
            self.send_payload(200, (ROOT / "frontend" / filename).read_bytes(), content_type)
        elif self.path == "/api/health":
            self.reply(200, {"status": "ready", "external_execution": "disabled"})
        else:
            self.reply(404, {"error": "Unknown route"})

    def do_POST(self):
        if (not self.host_is_local() or self.headers.get("Origin") not in self.server.origins
                or self.headers.get_content_type() != "application/json"):
            self.reply(403, {"error": "Requests must come from this workspace."})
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
    def __init__(self, port, host="127.0.0.1", domain=None):
        super().__init__((host, port), WorkspaceHandler)
        self.hosts = {f"127.0.0.1:{self.server_port}", f"localhost:{self.server_port}"}
        self.origins = {f"http://{host}" for host in self.hosts}
        if domain:
            self.hosts.add(domain)
            self.origins.add(f"https://{domain}")
        self.workflow = Workflow()
        self.slots = BoundedSemaphore(3)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    # A hosting platform sets PORT and needs the server reachable from outside the container.
    hosted_port = os.environ.get("PORT")
    parser.add_argument("--port", type=int, default=int(hosted_port or 8790))
    args = parser.parse_args()
    host = "0.0.0.0" if hosted_port else "127.0.0.1"
    with WorkspaceServer(args.port, host, os.environ.get("RAILWAY_PUBLIC_DOMAIN")) as server:
        print(f"GitLab evidence workspace listening on {host}:{server.server_port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
