"""Host-only runner. No Docker socket, private keys or SSH arguments enter the API."""
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
BASE = Path.home() / ".config/haproxy-guard"
SPOOL = BASE / "maintenance"
STATE = SPOOL / "state.json"
REQUEST = SPOOL / "request.json"
APPROVED = BASE / "approved-panel.json"
DAEMON = BASE / "maintenance-hosts.json"
os.chdir(ROOT)


def write(path, data):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        json.dump(data, f)
    os.replace(f.name, path)


def run(*args, timeout=180, payload=None):
    return subprocess.run(args, check=True, input=payload, stdout=subprocess.PIPE,
                          text=True, timeout=timeout).stdout.strip()


def hosts():
    return json.loads(DAEMON.read_text())


def package(address, version=None):
    host = hosts()[address]
    args = []
    if host != "local":
        args = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o",
                "IdentitiesOnly=yes", "-o", "ConnectTimeout=7", "-i", host["identity"],
                host["user"] + "@" + address]
    args += ["sudo", "-n", "python3", "-"]
    if version:
        if not re.fullmatch("[A-Za-z0-9.+:~-]+", version):
            raise ValueError("Bad version")
        args.append(version)
    return json.loads(run(*args, timeout=650, payload=(ROOT / "scripts/haproxy-package.py").read_text()))


def images():
    result = {}
    for service in ("api", "web"):
        container = run("docker", "compose", "ps", "-q", service)
        result[service] = run("docker", "inspect", "-f", "{{.Image}}", container)
    return result


def stage(version, api, web):
    if not re.fullmatch("[0-9]+[.][0-9]+[.][0-9]+", version):
        raise ValueError("Expected x.y.z")
    ids = {k: run("docker", "image", "inspect", "--format", "{{.Id}}", name)
           for k, name in [("api", api), ("web", web)]}
    if ids == images():
        raise ValueError("These images are already running")
    for service, image in ids.items():
        run("docker", "tag", image, "hg-staged-" + service + ":" + version)
    write(APPROVED, dict(version=version, images=ids))


def switch(ids):
    for service, image in ids.items():
        run("docker", "tag", image, "haproxyguard_" + service + ":latest")
    run("docker", "compose", "up", "-d", "db", "api", "web")
    origin = next(line.split("=", 1)[1] for line in (BASE / "panel.env").read_text().splitlines()
                  if line.startswith("HG_PANEL_ORIGIN="))
    for _ in range(25):
        try:
            def get(path):
                return run("curl", "-fsS", "--max-time", "4", "--cacert",
                           str(BASE / "tls/tls.crt"), origin + path)
            if (json.loads(get("/api/health"))["status"] == "ok"
                    and json.loads(get("/api/session"))["enabled"] and "<html" in get("/")
                    and images() == ids):
                return
        except (ValueError, KeyError, subprocess.SubprocessError):
            pass
        time.sleep(2)
    raise RuntimeError("Panel health check failed")


def upgrade(version):
    approved = json.loads(APPROVED.read_text())
    if approved["version"] != version:
        raise ValueError("Release changed")
    old = images()
    for name, image in old.items():
        run("docker", "tag", image, "hg-previous-" + name + ":latest")
    run("bash", "scripts/database-backup.sh", "backup")
    try:
        switch(approved["images"])
    except Exception:
        switch(old)
        return "rolled_back"
    APPROVED.unlink()
    return "success"


def refresh(state):
    nodes = []
    for address in hosts():
        try:
            nodes.append(dict(address=address, **package(address)))
        except Exception:
            nodes.append(dict(address=address, error=True))
    state.update(nodes=nodes, checked=int(time.time()),
                 staged=json.loads(APPROVED.read_text())["version"] if APPROVED.exists() else None)


def process(state):
    if not REQUEST.exists():
        return
    if REQUEST.is_symlink() or not REQUEST.is_file():
        raise ValueError("Unexpected queue entry")
    job = json.loads(REQUEST.read_text())
    result = "failed"
    try:
        if time.time() - job["at"] > 180:
            result = "expired"
        elif job["action"] == "panel":
            result = upgrade(job["version"])
            if result == "success":
                state["version"] = job["version"]
        elif job["action"] == "haproxy":
            outcome = package(job["target"], job["version"])
            result = "rolled_back" if outcome.get("rolled_back") else "success"
        elif job["action"] == "refresh":
            result = "success"
    finally:
        state["last"] = dict(action=job["action"], target=job["target"], result=result, at=int(time.time()))
        refresh(state)
        write(STATE, state)
        REQUEST.unlink()


if __name__ == "__main__":
    SPOOL.mkdir(mode=0o700, exist_ok=True)
    with (BASE / "maintenance.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = json.loads(STATE.read_text()) if STATE.exists() else {}
        if sys.argv[1:] == ["poll"]:
            process(state)
        else:
            if sys.argv[1:2] == ["stage"]:
                stage(*sys.argv[2:])
            refresh(state)
            write(STATE, state)
