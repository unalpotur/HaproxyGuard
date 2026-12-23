"""Ubuntu systemd HAProxy package preflight and exact candidate update."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

os.environ.update(LC_ALL="C", DEBIAN_FRONTEND="noninteractive", NEEDRESTART_MODE="l")
cfg = "/etc/haproxy/haproxy.cfg"


def run(*args, timeout=120, cwd=None):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, text=True,
                          cwd=cwd, timeout=timeout).stdout.strip()


def package():
    installed = run("dpkg-query", "-W", "-f=${Version}", "haproxy")
    candidate = next(x.split(": ", 1)[1] for x in run("apt-cache", "policy", "haproxy").splitlines()
                     if x.strip().startswith("Candidate:"))
    run("haproxy", "-c", "-f", cfg)
    run("systemctl", "is-active", "haproxy")
    available = candidate != "(none)" and subprocess.call(
        ["dpkg", "--compare-versions", candidate, "gt", installed]) == 0
    return dict(installed=installed, candidate=candidate, available=available)


def download(directory, version):
    dest = Path(directory)
    dest.mkdir()
    run("apt-get", "download", "haproxy=" + version, cwd=dest)
    artifact, = dest.glob("haproxy_*.deb")
    if run("dpkg-deb", "-f", str(artifact), "Version") != version:
        raise RuntimeError("Package version mismatch")
    run("dpkg-deb", "-x", str(artifact), str(dest / "check"))
    run(str(dest / "check/usr/sbin/haproxy"), "-c", "-f", cfg)
    return str(artifact)


def activate(artifact):
    run("dpkg", "--force-confold", "-i", artifact)
    run("systemctl", "restart", "haproxy")
    time.sleep(3)
    run("systemctl", "is-active", "haproxy")
    run("haproxy", "-c", "-f", cfg)


def main():
    state = package()
    if len(sys.argv) == 2:
        version = sys.argv[1]
        if not state["available"] or state["candidate"] != version:
            raise RuntimeError("Candidate changed")
        simulation = run("apt-get", "-s", "install", "--only-upgrade", "haproxy=" + version)
        changes = [line.split()[1] for line in simulation.splitlines() if line.startswith(("Inst ", "Remv "))]
        if changes != ["haproxy"]:
            raise RuntimeError("Additional package changes require manual review")
        with tempfile.TemporaryDirectory() as temp:
            previous = download(temp + "/previous", state["installed"])
            candidate = download(temp + "/candidate", version)
            try:
                activate(candidate)
                state = package()
                if state["installed"] != version:
                    raise RuntimeError("Version check failed")
            except Exception:
                activate(previous)
                state = dict(package(), rolled_back=True)
    print(json.dumps(state))


if __name__ == "__main__":
    main()
