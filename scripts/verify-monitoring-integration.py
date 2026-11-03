"""Local-only end-to-end verification: real API scheduler + capture SMTP/webhook.

Uses an isolated migrated SQLite database and loopback listeners. No real email,
HAProxy hosts, external webhooks or certificate authorities are contacted.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import secrets
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
MAIL = []
WEBHOOK = []


class SMTP(socketserver.StreamRequestHandler):
    def handle(self):
        self.wfile.write(b"220 localhost integration SMTP\r\n")
        while line := self.rfile.readline():
            command = line.decode(errors="replace").strip().upper()
            if command.startswith(("EHLO", "HELO")):
                self.wfile.write(b"250-localhost\r\n250 SIZE 1048576\r\n")
            elif command.startswith(("MAIL", "RCPT", "RSET", "NOOP")):
                self.wfile.write(b"250 OK\r\n")
            elif command == "DATA":
                self.wfile.write(b"354 End with dot\r\n")
                message = []
                while (data := self.rfile.readline()) not in (b".\r\n", b""):
                    message.append(data)
                MAIL.append(b"".join(message))
                self.wfile.write(b"250 Captured locally\r\n")
            elif command == "QUIT":
                self.wfile.write(b"221 Bye\r\n")
                break
            else:
                self.wfile.write(b"500 Unsupported\r\n")


class Hook(BaseHTTPRequestHandler):
    def do_POST(self):
        WEBHOOK.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(200)
        self.end_headers()
    def log_message(self, *_):
        pass


def wait(predicate, message, timeout=22):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            result = predicate()
            if result:
                return result
        except (urllib.error.URLError, ConnectionError):
            pass
        time.sleep(.25)
    raise AssertionError(message)


def main():
    smtp = socketserver.ThreadingTCPServer(("127.0.0.1", 0), SMTP)
    smtp.daemon_threads = True
    webhook = ThreadingHTTPServer(("127.0.0.1", 0), Hook)
    for server in (smtp, webhook):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    admin = secrets.token_urlsafe(30)
    base = f"http://127.0.0.1:{port}"
    checks = []

    def api(path, body=None, method=None, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        else:
            headers["X-API-Key"] = admin
        req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(),
                                     headers=headers, method=method or ("POST" if body is not None else "GET"))
        with urllib.request.urlopen(req, timeout=5) as response:
            data = response.read()
            return json.loads(data) if data else None

    process = None
    stopped = threading.Event()
    with tempfile.TemporaryDirectory(prefix="guard-monitoring-") as directory:
        path = Path(directory)
        env = {**os.environ, "DATABASE_URL": "sqlite+aiosqlite:///" + (path / "guard.db").as_posix(),
               "HG_ADMIN_KEY": admin, "HG_SMTP_HOST": "127.0.0.1", "HG_SMTP_PORT": str(smtp.server_address[1]),
               "HG_SMTP_TLS": "plain", "HG_SMTP_FROM": "guard@localhost.invalid",
               "HG_SMTP_USERNAME": "", "HG_SMTP_PASSWORD": ""}
        env.pop("HAPROXY_STATS_ADDR", None)
        try:
            migration = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"],
                cwd=ROOT / "backend", env=env, capture_output=True, text=True, timeout=45)
            assert migration.returncode == 0, migration.stderr
            with (path / "api.log").open("w") as log:
                process = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
                    cwd=ROOT / "backend", env=env, stdout=log, stderr=log,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                wait(lambda: api("/api/health"), "API did not start")
                checks.append("fresh Alembic schema and real API startup")
                assert api("/api/monitoring/settings")["enabled"] is False
                api("/api/alerts/channels", {"name": "Local SMTP capture", "type": "email", "url": "ops@localhost.invalid", "min_severity": "high"})
                api("/api/alerts/channels", {"name": "Local webhook capture", "type": "webhook", "url": f"http://127.0.0.1:{webhook.server_address[1]}/capture", "min_severity": "high"})
                enrolled = api("/api/cluster/nodes", {"name": "QA edge", "address": "127.0.0.1", "labels": {"scope": "local-test"}})
                nid, token = enrolled["node"]["id"], enrolled["token"]
                metrics = {"stat": [{"pxname": "qa-backend", "svname": "qa-server", "type": "2", "status": "DOWN", "check_status": "L4CON"}],
                           "certificates": [{"path": "/etc/haproxy/certs/qa.pem", "subject_cn": "qa.guard.invalid", "days_remaining": 6,
                               "not_after": (datetime.now(timezone.utc) + timedelta(days=6)).isoformat()}]}

                def heartbeat():
                    metrics["certificate_inventory_at"] = time.time()
                    api(f"/api/agent/{nid}/heartbeat", {"agent_version": "2.5.0-qa", "service_status": "running", "metrics": metrics}, token=token)

                heartbeat()
                def keep_alive():
                    while not stopped.wait(2):
                        try:
                            heartbeat()
                        except (urllib.error.URLError, OSError):
                            pass
                threading.Thread(target=keep_alive, daemon=True).start()
                settings = api("/api/monitoring/settings")
                settings.update(enabled=True, poll_interval_seconds=5, failure_delay_seconds=0,
                                recovery_delay_seconds=0, repeat_interval_seconds=60, read_local_certs=False)
                api("/api/monitoring/settings", settings, "PUT")
                def backend_incident():
                    return next((i for i in api("/api/monitoring/incidents") if i["node_id"] == nid and i["kind"] == "backend_server" and i["status"] == "firing"), None)
                incident = wait(backend_incident, "Backend DOWN incident missing")
                wait(lambda: len(MAIL) >= 2 and len(WEBHOOK) >= 2, "SMTP/webhook did not receive backend and certificate alerts")
                checks.append("backend DOWN and certificate expiry reach capture SMTP + webhook")
                baseline = len(MAIL), len(WEBHOOK)
                time.sleep(6)
                assert (len(MAIL), len(WEBHOOK)) == baseline, "Duplicate notifications on an unchanged scan"
                checks.append("unchanged scan sends no duplicate notifications")
                api(f"/api/monitoring/incidents/{incident['id']}/ack", {"acknowledged": True})
                assert next(i for i in api("/api/monitoring/incidents") if i["id"] == incident["id"])["acknowledged"]
                api(f"/api/monitoring/incidents/{incident['id']}/ack", {"acknowledged": False})
                checks.append("incident acknowledge/unacknowledge persists")
                metrics["stat"][0]["status"] = "UP"
                heartbeat()
                wait(lambda: next(i for i in api("/api/monitoring/incidents") if i["id"] == incident["id"])["status"] == "resolved", "Recovery did not resolve incident")
                wait(lambda: sum(d["incident_id"] == incident["id"] and d["event"] == "resolved" and d["status"] == "sent" for d in api("/api/monitoring/deliveries")) == 2, "Recovery notifications not sent to both destinations")
                checks.append("backend UP resolves incident and sends recovery notification")
                silence = api("/api/monitoring/silences", {"name": "QA maintenance", "node_id": nid, "kind": "backend_server",
                    "starts_at": (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(),
                    "ends_at": (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()})
                baseline = len(MAIL), len(WEBHOOK)
                metrics["stat"][0]["status"] = "DOWN"
                heartbeat()
                wait(backend_incident, "Recurring incident missing during maintenance")
                time.sleep(1)
                assert (len(MAIL), len(WEBHOOK)) == baseline, "Maintenance did not silence notifications"
                api(f"/api/monitoring/silences/{silence['id']}", method="DELETE")
                wait(lambda: len(MAIL) > baseline[0] and len(WEBHOOK) > baseline[1], "Removing maintenance did not release notification")
                checks.append("maintenance suppresses recurrence; removal releases it")
                settings["enabled"] = False
                api("/api/monitoring/settings", settings, "PUT")
                deliveries = api("/api/monitoring/deliveries")
                assert all(d["status"] == "sent" for d in deliveries), deliveries
                checks.append("per-channel delivery history records accepted notifications")
                # Process restart verifies persisted state without another active scan.
                process.terminate(); process.wait(timeout=15)
                process = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
                    cwd=ROOT / "backend", env=env, stdout=log, stderr=log,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                wait(lambda: api("/api/health"), "API did not restart")
                assert api("/api/monitoring/settings")["enabled"] is False
                assert any(i["id"] == incident["id"] for i in api("/api/monitoring/incidents"))
                assert len(api("/api/monitoring/deliveries")) == len(deliveries)
                checks.append("settings, incidents and delivery history survive API restart")
                print(json.dumps({"checks": checks, "captured_smtp_messages": len(MAIL), "captured_webhooks": len(WEBHOOK)}, indent=2))
        except Exception:
            if process is not None:
                process.terminate(); process.wait(timeout=15); process = None
            if (path / "api.log").exists():
                print((path / "api.log").read_text()[-6000:], file=sys.stderr)
            raise
        finally:
            stopped.set()
            if process is not None:
                process.terminate(); process.wait(timeout=15)
            for server in (smtp, webhook):
                server.shutdown(); server.server_close()


if __name__ == "__main__":
    main()
