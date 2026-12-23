"""Roll out the bundled systemd agent to one enrolled server from the control plane."""
import argparse
import hashlib
import ipaddress
import json
import os
import getpass
import shlex
import tempfile
from urllib.parse import urlsplit
from pathlib import Path
import re
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "scripts/haproxy_guard_agent.py"
REMOTE = "/opt/haproxy-guard/haproxy_guard_agent.py"


def node(address, optional=False):
    query = """
import json, os, urllib.request as u
req = u.Request('http://localhost:8000/api/cluster/nodes',
                headers={'X-API-Key': os.environ['HG_ADMIN_KEY']})
with u.urlopen(req, timeout=5) as response:
    print(json.dumps([{k: n[k] for k in ('id','name','address','agent_version','status',
        'last_seen','pending_version','applied_version','service_status')} for n in json.load(response)]))
"""
    data = subprocess.check_output(["docker", "compose", "exec", "-T", "api", "python", "-c", query],
                                   cwd=ROOT, timeout=15)
    matches = [n for n in json.loads(data) if n["address"] == address]
    if optional and not matches:
        return None
    if len(matches) != 1:
        raise RuntimeError("Expected exactly one enrolled server with this address")
    return matches[0]


def release_version(data):
    match = re.search(rb'AGENT_VERSION = os.environ.get\("AGENT_VERSION", "([0-9]+\.[0-9]+\.[0-9]+)"', data)
    if not match:
        raise RuntimeError("Missing release version")
    return match[1].decode()


def release_file(address):
    return Path.home() / ".local/share/haproxy-guard/releases" / address / "agent.py"


def stage(address):
    data = SOURCE.read_bytes()
    compile(data, str(SOURCE), "exec")
    path = release_file(address)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
    os.replace(tmp.name, path)
    print("Approved", release_version(data), "for", address, hashlib.sha256(data).hexdigest())


def timer(args, address):
    unit = "hg-rollout-" + address
    if args.disable_auto:
        subprocess.run(["sudo", "-n", "systemctl", "disable", "--now", unit+".timer"], check=True)
        return
    account = getpass.getuser()
    paths = [str(Path(__file__).resolve()), str(args.identity.resolve())]
    if not all(re.fullmatch(r"/[a-zA-Z0-9_./-]+", x) for x in paths) or not re.fullmatch("[a-z_][a-z0-9_-]*", account):
        raise ValueError("Use simple absolute paths and a local system account")
    service = f"""[Unit]
Description=Apply approved HAProxy Guard release to {address}
After=network-online.target docker.service
[Service]
Type=oneshot
User={account}
UMask=0077
ExecStart=/usr/bin/python3 {paths[0]} {address} --user {args.user} --identity {paths[1]} --scheduled
"""
    schedule = f"""[Unit]
Description=Check approved HAProxy Guard release for {address}
[Timer]
OnBootSec=5min
OnUnitActiveSec=1h
RandomizedDelaySec=30
[Install]
WantedBy=timers.target
"""
    for suffix, text in [(".service", service), (".timer", schedule)]:
        subprocess.run(["sudo", "-n", "install", "-m", "0644", "/dev/stdin",
                        "/etc/systemd/system/"+unit+suffix], input=text.encode(), check=True)
    subprocess.run(["sudo", "-n", "systemctl", "daemon-reload"], check=True)
    subprocess.run(["sudo", "-n", "systemctl", "enable", "--now", unit+".timer"], check=True)
    print("Hourly update check enabled for", address)


def install_new(ssh, address, endpoint):
    url = urlsplit(endpoint or "")
    if (not url.hostname or url.username or url.password or url.query or url.fragment
            or url.path not in ("", "/") or not re.fullmatch(r"[A-Za-z0-9.:/-]+", endpoint)
            or not (url.scheme == "https" or (url.scheme == "http" and url.hostname == "127.0.0.1"))):
        raise ValueError("New enrollment needs --endpoint with trusted HTTPS or an existing loopback tunnel")
    ssh("set -e; sudo -n test ! -e /etc/haproxy-guard-agent.env; "
        "sudo -n test ! -e /etc/systemd/system/haproxy-guard-agent.service; "
        "sudo -n test ! -e " + REMOTE + "; systemctl is-active --quiet haproxy; "
        "sudo -n haproxy -c -f /etc/haproxy/haproxy.cfg; "
        "curl -fsS --max-time 8 " + shlex.quote(endpoint.rstrip("/") + "/api/health"))
    data = SOURCE.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    ssh(f"""sudo -n sh -ec '
        umask 077
        install -d -m 0755 /opt/haproxy-guard
        cat > {REMOTE}.next
        echo "{digest}  {REMOTE}.next" | sha256sum -c -
        python3 -m py_compile {REMOTE}.next
    '""", data)
    public = ROOT / "scripts/agent-release.pem"
    if public.is_file():
        ssh("sudo -n sh -ec 'umask 022; set -C; cat > /opt/haproxy-guard/agent-release.pem'", public.read_bytes())
    query = """
import json, os, sys, urllib.request as u
ip=sys.argv[1]
body=json.dumps(dict(name="edge-"+ip.replace(".", "-"),address=ip)).encode()
req=u.Request("http://localhost:8000/api/cluster/nodes", data=body,
    headers={"X-API-Key":os.environ["HG_ADMIN_KEY"], "Content-Type":"application/json"})
print(json.dumps(json.load(u.urlopen(req,timeout=8))))
"""
    result = json.loads(subprocess.check_output(["docker", "compose", "exec", "-T", "api",
        "python", "-c", query, address], cwd=ROOT, timeout=20))
    env = ("GUARD_URL="+endpoint.rstrip("/")+"\nNODE_ID="+result["node"]["id"]+
           "\nNODE_TOKEN="+result["token"]+"\nMANAGE_MODE=systemd\n")
    ssh("sudo -n sh -ec 'umask 077; set -C; cat > /etc/haproxy-guard-agent.env'", env.encode())
    ssh(f"""sudo -n sh -ec '
        set -C
        cat >/etc/systemd/system/haproxy-guard-agent.service
        mv {REMOTE}.next {REMOTE}
        systemctl daemon-reload
        systemctl enable --now haproxy-guard-agent
    '""", (ROOT / "scripts/haproxy-guard-agent.service").read_bytes())
    for _ in range(15):
        time.sleep(3)
        current = node(address)
        if current["id"] == result["node"]["id"] and current["status"] == "online":
            print("Installed and enrolled", address, current["agent_version"])
            return
    raise RuntimeError("Enrollment created; check agent logs and endpoint connectivity")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("address", type=ipaddress.IPv4Address)
    parser.add_argument("--user", required=True)
    parser.add_argument("--identity", required=True, type=Path)
    actions = parser.add_mutually_exclusive_group()
    for flag in ("apply", "install", "stage", "enable-auto", "disable-auto", "scheduled"):
        actions.add_argument("--"+flag, action="store_true")
    parser.add_argument("--endpoint", help="API base URL used by a new Linux server")
    args = parser.parse_args()
    if not re.fullmatch("[a-z_][a-z0-9_-]*", args.user):
        parser.error("Invalid SSH username")
    address = str(args.address)
    if args.disable_auto:
        return timer(args, address)
    current = node(address, optional=args.install)
    def ssh(command, payload=None):
        return subprocess.check_output(["ssh", "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
            "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=8", "-i", str(args.identity),
            f"{args.user}@{address}", command], input=payload or b"", timeout=30).decode().strip()
    if not current:
        return install_new(ssh, address, args.endpoint)
    if current["status"] != "online" or current["pending_version"] not in (None, current["applied_version"]):
        raise RuntimeError("Server offline or deployment in progress")
    identity = ssh("sudo -n grep '^NODE_ID=' /etc/haproxy-guard-agent.env")
    if identity.partition("=")[2].strip(chr(34)+chr(39)) != current["id"]:
        raise RuntimeError("SSH host does not match enrolled node")
    if args.enable_auto:
        return timer(args, address)
    if args.stage:
        return stage(address)
    source = release_file(address) if args.scheduled else SOURCE
    if not source.exists() and args.scheduled:
        print("No approved release")
        return
    data = source.read_bytes()
    version = release_version(data)
    print(current["name"], address, current["agent_version"], "->", version, flush=True)
    if args.scheduled:
        if tuple(map(int, version.split("."))) <= tuple(map(int, current["agent_version"].split("."))):
            print("No newer approved release")
            return
    digest = hashlib.sha256(data).hexdigest()
    if ssh(f"sudo -n sha256sum {REMOTE}").split()[0] == digest:
        print("Already installed")
        return
    if not (args.apply or args.install or args.scheduled):
        print("Preflight passed. Add --apply to install.")
        return
    # Arm a host-local fallback before replacing anything, even if SSH drops.
    ssh(f"""sudo -n sh -ec '
        umask 077
        p={REMOTE}
        exec 9>"$p.update-lock"
        flock -n 9
        if systemctl is-active --quiet hg-update-recover.timer; then exit 1; fi
        cat > "$p.next"
        echo "{digest}  $p.next" | sha256sum -c -
        python3 -m py_compile "$p.next"
        cp -p "$p" "$p.previous"
        systemd-run --unit=hg-update-recover --on-active=100s --collect /bin/sh -c "cp -p $p.previous $p && systemctl restart haproxy-guard-agent"
        mv "$p.next" "$p"
        systemctl restart haproxy-guard-agent
    '""", data)
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        time.sleep(4)
        fresh = node(address)
        if (fresh["id"] == current["id"] and fresh["agent_version"] == version
                and fresh["last_seen"] != current["last_seen"] and fresh["status"] == "online"
                and fresh["service_status"] == current["service_status"]):
            ssh("sudo -n systemctl is-active --quiet haproxy-guard-agent && "
                "sudo -n systemctl stop hg-update-recover.timer")
            print("Verified new heartbeat and service state")
            return
    raise RuntimeError("Update not confirmed. Target recovery timer remains armed.")


if __name__ == "__main__":
    main()
