#!/usr/bin/env python3
"""HAProxy Guard host agent — systemd and Docker modes.

Runs on a machine where HAProxy is reachable, either as a systemd service or a
Docker container. It periodically heartbeats the Guard control plane, and when a
new desired config is published it validates, writes, reloads and reports back.

Self-contained (standard library only) so it can be copied to any host. Configure
via environment variables:

    GUARD_URL          Control plane base URL          (e.g. http://guard.local:8000)
    NODE_ID            Node id from enrollment         (node_xxx)
    NODE_TOKEN         Bearer token from enrollment

Manage mode — how HAProxy is controlled on this host:

    MANAGE_MODE        'systemd' (default) or 'docker'

systemd mode (default):
    HAPROXY_CFG        Config path       (default: /etc/haproxy/haproxy.cfg)
    HAPROXY_BIN        Binary            (default: haproxy, resolved on PATH)
    RELOAD_CMD         Reload command    (default: systemctl reload haproxy)
    RESTART_CMD         Restart command   (default: systemctl restart haproxy)
    STOP_CMD            Stop command      (default: systemctl stop haproxy)
    START_CMD           Start command     (default: systemctl start haproxy)

Docker mode:
    HAPROXY_CFG        Config path on host            (default: /etc/haproxy/haproxy.cfg)
    CONTAINER_NAME     Docker container name           (default: haproxy)
    CONTAINER_CFG_PATH Config path inside container    (default: /usr/local/etc/haproxy/haproxy.cfg)

Common:
    INTERVAL           Seconds between heartbeats      (default: 10)
    AGENT_VERSION      Reported agent version          (default: 2.9.1)
    CERT_DIR           Directory for cert files        (default: /etc/haproxy/certs)
    STATS_SOCKET       HAProxy stats socket override   (default: parsed from config)

Auto-enrollment — set ENROLL_KEY instead of NODE_ID / NODE_TOKEN:
    ENROLL_KEY         Pre-shared key (HG_ADMIN_KEY on control plane)
    NODE_NAME          Display name    (default: hostname)
    NODE_ADDRESS       Address         (default: hostname)
    NODE_LABELS        k=v,k=v labels  (default: empty)
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import queue
import re
import shlex
import signal
import ssl
import stat
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

AGENT_VERSION = os.environ.get("AGENT_VERSION", "2.9.1")
_VERSION_RE = re.compile(r"HAProxy version (\S+)")
_STATE_FILE = os.environ.get("STATE_FILE") or os.path.join(
    os.path.expanduser("~"), ".haproxy-guard-agent", "state.json")


# ── helpers (mode-agnostic) ──────────────────────────────────────────────

def config_hash(content: str) -> str:
    return hashlib.sha256(content.encode()).hexdigest()[:12]


def parse_haproxy_version(text: str) -> str | None:
    m = _VERSION_RE.search(text)
    return m.group(1) if m else None


def decide(desired_version, desired_config, current_version, current_content, desired_files=None) -> str:
    if desired_version is None or desired_config is None:
        return "noop"
    if desired_config == current_content and not desired_files:
        return "adopt"
    return "apply"


def _run(cmd: list[str], timeout: float = 20) -> tuple[int, str]:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, (proc.stdout + proc.stderr).strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, str(exc)


def _http_post(url: str, data: dict, headers: dict = None) -> dict:
    """Simple HTTP POST returning parsed JSON."""
    req = urllib.request.Request(
        url, data=json.dumps(data).encode(),
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode())


def _parse_labels(raw: str) -> dict[str, str]:
    labels: dict[str, str] = {}
    for part in raw.split(","):
        part = part.strip()
        if "=" in part:
            k, v = part.split("=", 1)
            labels[k.strip()] = v.strip()
    return labels


# ── live metrics (HAProxy runtime API) ────────────────────────────────────
# Read `show stat` from this node's local stats socket and ship a compact
# summary in each heartbeat so the control plane can show per-node metrics.

_STAT_FIELDS = ("stot", "hrsp_3xx", "pxname", "svname", "type", "status", "scur", "rate", "req_rate",
                "hrsp_2xx", "hrsp_4xx", "hrsp_5xx", "rtime", "check_status")


def find_stats_socket(cfg_path: str) -> str | None:
    """Locate the HAProxy stats socket: STATS_SOCKET env, the `stats socket`
    line in the config, or a common default path."""
    env = os.environ.get("STATS_SOCKET")
    if env:
        return env
    try:
        with open(cfg_path) as f:
            for line in f:
                s = line.strip()
                if s.startswith("stats socket"):
                    parts = s.split()
                    if len(parts) >= 3:
                        return parts[2]
    except OSError:
        pass
    for p in ("/var/lib/haproxy/stats", "/run/haproxy/admin.sock",
              "/var/run/haproxy/admin.sock"):
        if os.path.exists(p):
            return p
    return None


def _stats_raw(addr: str, command: str = "show stat", timeout: float = 5.0) -> str:
    """Send a runtime-API command over a unix or TCP stats socket."""
    sock = None
    try:
        if addr.startswith(("ipv4@", "ipv6@", "tcp@", "tcp4@", "tcp6@")):
            host, _, port = addr.split("@", 1)[1].rpartition(":")
            host = host or "127.0.0.1"
            if host in ("0.0.0.0", "*", "::"):
                host = "127.0.0.1"
            sock = socket.create_connection((host, int(port)), timeout)
        else:
            path = addr[len("unix@"):] if addr.startswith("unix@") else addr
            if not path.startswith("/") and ":" in path:
                host, _, port = path.rpartition(":")
                sock = socket.create_connection((host or "127.0.0.1", int(port)), timeout)
            else:
                sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                sock.settimeout(timeout)
                sock.connect(path)
        sock.sendall(command.encode() + b"\n")
        sock.settimeout(timeout)
        chunks = []
        while True:
            data = sock.recv(65536)
            if not data:
                break
            chunks.append(data)
        return b"".join(chunks).decode(errors="replace")
    except (OSError, ValueError):
        return ""
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


def parse_stat_csv(raw: str, limit: int = 300) -> list[dict]:
    """Parse `show stat` CSV into a compact list of rows."""
    lines = [l for l in raw.splitlines() if l.strip()]
    if not lines or not lines[0].startswith("# "):
        return []
    fields = lines[0][2:].rstrip(",").split(",")
    out: list[dict] = []
    for line in lines[1:limit + 1]:
        vals = line.rstrip(",").split(",")
        row = dict(zip(fields, vals))
        out.append({k: row.get(k, "") for k in _STAT_FIELDS})
    return out


_cpu_previous = None


def host_metrics():
    """Use Linux host counters. Omit missing data rather than reporting zeros."""
    global _cpu_previous
    result = {}
    try:
        with open("/proc/stat") as stream:
            ticks = list(map(int, stream.readline().split()[1:9]))
        total, idle = sum(ticks), ticks[3] + ticks[4]
        if _cpu_previous and total > _cpu_previous[0]:
            busy = 1 - (idle - _cpu_previous[1]) / (total - _cpu_previous[0])
            result["cpu"] = round(100 * max(0, min(1, busy)), 1)
        _cpu_previous = total, idle
    except (OSError, ValueError, IndexError):
        pass
    try:
        with open("/proc/meminfo") as stream:
            mem = {line.split(":")[0]: int(line.split()[1]) for line in stream}
        result["ram"] = round(100 * (1 - mem["MemAvailable"] / mem["MemTotal"]), 1)
    except (OSError, ValueError, KeyError, ZeroDivisionError, IndexError):
        pass
    try:
        disk = shutil.disk_usage("/")
        result["disk"] = round(100 * disk.used / disk.total, 1)
        result["free_bytes"] = disk.free
    except (OSError, ZeroDivisionError):
        pass
    return result


def backup_config(cfg_path):
    """Save the active config on change. Never send its contents as telemetry."""
    folder = Path(os.getenv("HG_BACKUP_DIR", "/var/lib/haproxy-guard/backups"))
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    if folder.is_symlink() or folder.stat().st_uid != os.geteuid():
        raise OSError("Untrusted backup directory")
    folder.chmod(0o700)
    data = Path(cfg_path).read_bytes()
    digest = hashlib.sha256(data).hexdigest()[:16]
    existing = sorted(folder.glob("haproxy-*.cfg"))
    if not existing or existing[-1].read_bytes() != data:
        dest = folder / f"haproxy-{time.time_ns()}-{digest}.cfg"
        _replace_aux_file(str(dest), data, 0o600)
        existing.append(dest)
    for old in existing[:-20]:
        old.unlink()
    return {"count": min(20, len(existing)), "at": existing[-1].stat().st_mtime, "hash": digest}


def collect_metrics(stats_addr: str | None) -> dict:
    if not stats_addr:
        return {}
    rows = parse_stat_csv(_stats_raw(stats_addr))
    return {"stat": rows, "ts": time.time()} if rows else {}


# ── auxiliary file references (certs, maps, errorfiles) ───────────────────
# A config can depend on external files that must also exist on the target.
# We detect, bundle and write them — constrained to a safe set of roots.

_FILE_REF_PATTERNS = (
    re.compile(r"\bcrt-list\s+(/\S+)"),
    re.compile(r"\bcrt\s+(/\S+)"),
    re.compile(r"\bca-file\s+(/\S+)"),
    re.compile(r"\bca-verify-file\s+(/\S+)"),
    re.compile(r"\bcrl-file\s+(/\S+)"),
    re.compile(r"\berrorfile\s+\d+\s+(/\S+)"),
    re.compile(r"\blua-load\s+(/\S+)"),
    re.compile(r"\bmap\w*\(\s*(/[^,)\s]+)"),
)
_ALLOWED_ROOTS = ("/etc/haproxy/", "/var/lib/haproxy/", "/opt/haproxy-guard/", "/etc/ssl/")


def _is_allowed(path: str) -> bool:
    if not path.startswith("/") or ".." in path.split("/"):
        return False
    return any(path.startswith(r) for r in _ALLOWED_ROOTS)


def _extract_file_refs(config: str) -> list[str]:
    refs: set[str] = set()
    for raw in config.splitlines():
        line = raw.split("#", 1)[0]
        if not line.strip():
            continue
        for pat in _FILE_REF_PATTERNS:
            for m in pat.finditer(line):
                refs.add(m.group(1).rstrip(",;"))
    return sorted(refs)


def _read_b64(path: str) -> str | None:
    try:
        with open(path, "rb") as f:
            return base64.b64encode(f.read()).decode()
    except OSError:
        return None


def _replace_aux_file(path: str, data: bytes, mode: int = 0o600) -> None:
    parent = os.path.dirname(path)
    os.makedirs(parent, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".guard-", dir=parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            os.fchmod(stream.fileno(), mode)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _deployment_healthy() -> bool:
    """Check the supervisor and optionally an operator-defined local HTTP endpoint."""
    import http.client
    port = os.environ.get("DEPLOY_HEALTH_PORT")
    for attempt in range(5):
        time.sleep(0.5)
        if _MODE == "docker":
            rc, out = _run(["docker", "inspect", "-f", "{{.State.Running}}", _CONTAINER], timeout=3)
            if rc or out.strip() != "true":
                continue
        elif _run(["systemctl", "is-active", "--quiet", "haproxy"], timeout=3)[0]:
            continue
        if port:
            conn = http.client.HTTPConnection("127.0.0.1", int(port), timeout=2)
            try:
                conn.request("GET", os.environ.get("DEPLOY_HEALTH_PATH", "/"))
                if not 200 <= conn.getresponse().status < 300:
                    continue
            except (OSError, http.client.HTTPException):
                continue
            finally:
                conn.close()
        return True
    return False


def apply_config_bundle(content: str, files: dict | None, cfg_path: str,
                        reload_cmd: list[str]) -> tuple[bool, str]:
    """Validate and reload a config with its files; restore files on failure."""
    snapshots = {}
    attempted = False
    previous_config = None
    try:
        if os.path.isfile(cfg_path):
            with open(cfg_path, encoding="utf-8", newline="") as stream:
                previous_config = stream.read()
        if previous_config is None and (reload_cmd or _MODE == "docker"):
            return False, "preflight failed: no local rollback configuration"
        decoded = {}
        # Validate the entire file set before touching disk.
        for path, encoded in (files or {}).items():
            if (not _is_allowed(path) or not _is_allowed(os.path.realpath(path))
                    or os.path.realpath(path) == os.path.realpath(cfg_path)):
                raise ValueError(f"unsafe auxiliary path: {path}")
            decoded[path] = base64.b64decode(encoded, validate=True) if encoded is not None else None
        for path, data in decoded.items():
            if os.path.exists(path):
                with open(path, "rb") as stream:
                    snapshots[path] = (stream.read(), stat.S_IMODE(os.stat(path).st_mode))
            else:
                snapshots[path] = None
            if data is None:
                if os.path.exists(path):
                    os.unlink(path)
            else:
                _replace_aux_file(path, data)
        ok, message = validate_fn(content)
        if not ok:
            message = "target validation failed: " + message
        else:
            attempted = True
            ok, message = apply_config_fn(content, cfg_path, reload_cmd)
            if ok and _deployment_healthy():
                return True, "target validated, reloaded and healthy"
            if ok:
                message = "post-reload health check failed"
    except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        message = str(exc)
    restore_errors = []
    for path, previous in snapshots.items():
        try:
            if previous is None:
                if os.path.exists(path):
                    os.unlink(path)
            else:
                _replace_aux_file(path, previous[0], previous[1])
        except OSError as exc:
            restore_errors.append(f"restoring {path} failed: {exc}")
    if attempted and previous_config is not None:
        try:
            valid, detail = validate_fn(previous_config)
            if valid:
                valid, detail = apply_config_fn(previous_config, cfg_path, reload_cmd)
            if not valid or not _deployment_healthy():
                restore_errors.append("previous service not verified: " + detail)
        except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
            restore_errors.append(str(exc))
    if restore_errors:
        return False, "ROLLBACK FAILED: " + "; ".join(restore_errors) + "; " + message
    if attempted and previous_config is not None:
        return False, "rolled back and verified: " + message
    return False, message


# ── state persistence ────────────────────────────────────────────────────

def _load_state() -> dict | None:
    try:
        with open(_STATE_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _save_state(state: dict) -> None:
    os.makedirs(os.path.dirname(_STATE_FILE), exist_ok=True)
    fd = os.open(_STATE_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(state, f)


# ── auto-enrollment ──────────────────────────────────────────────────────

def auto_enroll(url: str) -> tuple[str, str]:
    """Register this host with the control plane, return (node_id, token)."""
    enroll_key = os.environ.get("ENROLL_KEY", "")
    name = os.environ.get("NODE_NAME") or socket.gethostname()
    address = os.environ.get("NODE_ADDRESS") or socket.gethostname()
    labels = _parse_labels(os.environ.get("NODE_LABELS", ""))

    print(f"[agent] auto-enrolling as name={name} address={address} labels={labels}")

    headers = {"X-API-Key": enroll_key} if enroll_key else {}
    resp = _http_post(f"{url.rstrip('/')}/api/cluster/nodes",
                      {"name": name, "address": address, "labels": labels},
                      headers=headers)

    node_id = resp["node"]["id"]
    token = resp["token"]
    _save_state({"node_id": node_id, "token": token})
    print(f"[agent] enrolled: node_id={node_id}")
    return node_id, token


# ── systemd mode backend ─────────────────────────────────────────────────

def _systemd_binary() -> str:
    return os.environ.get("HAPROXY_BIN") or shutil.which("haproxy") or "haproxy"


def _systemd_version() -> str | None:
    code, out = _run([_systemd_binary(), "-v"])
    return parse_haproxy_version(out) if code == 0 else None


def _systemd_validate(content: str) -> tuple[bool, str]:
    with tempfile.NamedTemporaryFile("w", suffix=".cfg", delete=False) as f:
        f.write(content)
        path = f.name
    try:
        code, out = _run([_systemd_binary(), "-c", "-f", path])
        return code == 0, out
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def _systemd_apply(content: str, cfg_path: str, reload_cmd: list[str]) -> tuple[bool, str]:
    existed = os.path.exists(cfg_path)
    written = False
    try:
        if existed:
            shutil.copy2(cfg_path, cfg_path + ".guard.bak")
        written = True
        with open(cfg_path, "w") as f:
            f.write(content)
        code, out = _run(reload_cmd, timeout=30)
        if code != 0:
            raise OSError(f"reload failed: {out}")
        return True, "applied and reloaded"
    except (OSError, subprocess.SubprocessError) as exc:
        if written:
            try:
                if existed:
                    shutil.copy2(cfg_path + ".guard.bak", cfg_path)
                else:
                    os.unlink(cfg_path)
            except OSError as restore_exc:
                return False, f"{exc}; restoring previous config failed: {restore_exc}"
        return False, str(exc)


def _systemd_run_action(cmd: list[str]) -> tuple[bool, str]:
    code, out = _run(cmd, timeout=30)
    return code == 0, out


# ── Docker mode backend ──────────────────────────────────────────────────

def _docker_exec(cmd: str, timeout: float = 20) -> tuple[int, str]:
    container = os.environ.get("CONTAINER_NAME", "haproxy")
    return _run(["docker", "exec", container] + shlex.split(cmd), timeout=timeout)


def _docker_version() -> str | None:
    code, out = _docker_exec("haproxy -v")
    return parse_haproxy_version(out) if code == 0 else None


def _docker_validate(content: str) -> tuple[bool, str]:
    with tempfile.NamedTemporaryFile("w", suffix=".cfg", delete=False) as f:
        f.write(content)
        host_temp = f.name

    container_name = os.environ.get("CONTAINER_NAME", "haproxy")
    container_temp = "/tmp/guard_validate.cfg"

    try:
        code, out = _run(["docker", "cp", host_temp,
                          f"{container_name}:{container_temp}"])
        if code != 0:
            return False, f"docker cp into container failed: {out}"

        code, out = _docker_exec(f"haproxy -c -f {container_temp}")
        return code == 0, out
    finally:
        try:
            os.unlink(host_temp)
        except OSError:
            pass
        _run(["docker", "exec", container_name, "rm", "-f", container_temp])


def _docker_apply(content: str, cfg_path: str, _reload_cmd_unused=None) -> tuple[bool, str]:
    container_name = os.environ.get("CONTAINER_NAME", "haproxy")
    container_cfg = os.environ.get("CONTAINER_CFG_PATH",
                                   "/usr/local/etc/haproxy/haproxy.cfg")

    # A bind-mounted config is updated through its host path. docker cp to a
    # read-only mount fails; copying over a single-file mount can also fail.
    code, out = _run(["docker", "inspect", "--format", "{{json .Mounts}}", container_name])
    if code != 0:
        return False, f"cannot inspect container mounts: {out}"
    try:
        mounts = json.loads(out)
        bound = any(
            m.get("Type") == "bind" and (
                (m["Destination"] == container_cfg and os.path.realpath(m["Source"]) == os.path.realpath(cfg_path))
                or (container_cfg.startswith(m["Destination"].rstrip("/") + "/")
                    and os.path.realpath(os.path.join(m["Source"], container_cfg[len(m["Destination"].rstrip("/")) + 1:])) == os.path.realpath(cfg_path))
            ) for m in mounts)
    except (ValueError, KeyError, TypeError) as exc:
        return False, f"invalid container mount information: {exc}"

    existed = os.path.exists(cfg_path)
    written = False
    try:
        if existed:
            shutil.copy2(cfg_path, cfg_path + ".guard.bak")

        written = True
        with open(cfg_path, "w") as f:
            f.write(content)

        if not bound:
            code, out = _run(["docker", "cp", cfg_path,
                              f"{container_name}:{container_cfg}"])
            if code != 0:
                raise OSError(f"docker cp into container failed: {out}")

        code, out = _run(["docker", "kill", "-s", "HUP", container_name],
                         timeout=30)
        if code != 0:
            raise OSError(f"reload failed: {out}")
        return True, "applied and reloaded (docker)"
    except (OSError, subprocess.SubprocessError) as exc:
        if written:
            try:
                if existed:
                    shutil.copy2(cfg_path + ".guard.bak", cfg_path)
                    if not bound:
                        rc, detail = _run(["docker", "cp", cfg_path,
                                           f"{container_name}:{container_cfg}"])
                        if rc != 0:
                            return False, f"{exc}; restoring container config failed: {detail}"
                else:
                    os.unlink(cfg_path)
            except OSError as restore_exc:
                return False, f"{exc}; restoring previous config failed: {restore_exc}"
        return False, str(exc)


def _docker_run_action(cmd: list[str]) -> tuple[bool, str]:
    code, out = _run(cmd, timeout=30)
    return code == 0, out


# ── mode dispatch ────────────────────────────────────────────────────────

_MODE = os.environ.get("MANAGE_MODE", "systemd").lower()

if _MODE == "docker":
    haproxy_version_fn = _docker_version
    validate_fn = _docker_validate
    apply_config_fn = _docker_apply
    run_action_fn = _docker_run_action
    _CONTAINER = os.environ.get("CONTAINER_NAME", "haproxy")
elif _MODE == "systemd":
    haproxy_version_fn = _systemd_version
    validate_fn = _systemd_validate
    apply_config_fn = _systemd_apply
    run_action_fn = _systemd_run_action
    _CONTAINER = None
else:
    print(f"[agent] unknown MANAGE_MODE={_MODE!r}; use 'systemd' or 'docker'",
          file=sys.stderr)
    sys.exit(1)


# ── Actions ──────────────────────────────────────────────────────────────

def _action_restart() -> tuple[bool, str]:
    if _MODE == "docker":
        return run_action_fn(["docker", "restart", _CONTAINER])
    else:
        cmd = shlex.split(os.environ.get("RESTART_CMD", "systemctl restart haproxy"))
        return run_action_fn(cmd)


def _action_stop() -> tuple[bool, str]:
    if _MODE == "docker":
        return run_action_fn(["docker", "stop", _CONTAINER])
    else:
        cmd = shlex.split(os.environ.get("STOP_CMD", "systemctl stop haproxy"))
        return run_action_fn(cmd)


def _action_start() -> tuple[bool, str]:
    if _MODE == "docker":
        return run_action_fn(["docker", "start", _CONTAINER])
    else:
        cmd = shlex.split(os.environ.get("START_CMD", "systemctl start haproxy"))
        return run_action_fn(cmd)


def _action_config_get(params: dict | None = None) -> tuple[bool, str]:
    cfg_path = os.environ.get("HAPROXY_CFG", "/etc/haproxy/haproxy.cfg")
    try:
        with open(cfg_path, "rb") as f:
            return True, base64.b64encode(f.read()).decode()
    except OSError as e:
        return False, str(e)


def _action_config_bundle(params: dict | None = None) -> tuple[bool, str]:
    """Return the config plus every external file it references (certs, maps,
    errorfiles) so it can be redeployed to another host. Output is base64 of
    JSON: {"config": <b64>, "files": {path: <b64>}}."""
    cfg_path = os.environ.get("HAPROXY_CFG", "/etc/haproxy/haproxy.cfg")
    try:
        with open(cfg_path, "rb") as f:
            cfg = f.read()
    except OSError as e:
        return False, str(e)

    files: dict[str, str] = {}
    for ref in _extract_file_refs(cfg.decode(errors="replace")):
        if not _is_allowed(ref):
            continue
        b64 = _read_b64(ref)
        if b64 is not None:
            files[ref] = b64
        elif os.path.isdir(ref):  # crt directories: bundle each file inside
            for name in sorted(os.listdir(ref)):
                fp = os.path.join(ref, name)
                if os.path.isfile(fp):
                    inner = _read_b64(fp)
                    if inner is not None:
                        files[fp] = inner

    bundle = {"config": base64.b64encode(cfg).decode(), "files": files}
    return True, base64.b64encode(json.dumps(bundle).encode()).decode()


def _cn_from(dn: str) -> str:
    """Pull the CN out of an openssl-printed distinguished name."""
    m = re.search(r"CN\s*=\s*([^,/\n]+)", dn)
    return m.group(1).strip() if m else dn.strip()


def parse_cert_openssl(subject: str, issuer: str, not_after: str,
                       sans: str = "", now: datetime | None = None) -> dict:
    """Pure: turn `openssl x509` text into a structured cert summary."""
    now = now or datetime.now(timezone.utc)
    days = None
    iso = not_after
    precise = None
    try:
        na = datetime.strptime(" ".join(not_after.split()),
                               "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
        days = (na - now).days
        iso = na.date().isoformat()
        precise = na.isoformat()
    except ValueError:
        pass
    san_list = re.findall(r"DNS:([^,\s]+)", sans)
    return {
        "subject_cn": _cn_from(subject),
        "issuer_cn": _cn_from(issuer),
        "not_after": iso,
        "not_after_full": precise,
        "days_remaining": days,
        "sans": san_list,
    }


def _inspect_cert(path: str, now: datetime) -> dict | None:
    code, out = _run(["openssl", "x509", "-in", path, "-noout",
                      "-subject", "-issuer", "-enddate"], timeout=10)
    if code != 0:
        return None  # not a certificate (e.g. a map file or key-only)
    fields = {"subject": "", "issuer": "", "notAfter": ""}
    for line in out.splitlines():
        for k in fields:
            if line.startswith(k + "="):
                fields[k] = line.split("=", 1)[1].strip()
    sc, so = _run(["openssl", "x509", "-in", path, "-noout", "-ext", "subjectAltName"], timeout=10)
    info = parse_cert_openssl(fields["subject"], fields["issuer"], fields["notAfter"],
                              so if sc == 0 else "", now)
    info["path"] = path
    return info


def _action_cert_list() -> tuple[bool, str]:
    """Report every certificate referenced by the config or sitting in CERT_DIR,
    parsed via `openssl x509` (expiry, CN, SANs). Private keys never leave the
    host — only certificate metadata is returned."""
    now = datetime.now(timezone.utc)
    candidates: set[str] = set()
    # certs referenced by the live config (crt / crt-list / ca-file …)
    cfg_path = os.environ.get("HAPROXY_CFG", "/etc/haproxy/haproxy.cfg")
    try:
        cfg = open(cfg_path).read()
        for ref in _extract_file_refs(cfg):
            if os.path.isdir(ref):
                for f in os.listdir(ref):
                    if not _inventory_candidate(f):
                        continue
                    candidates.add(os.path.join(ref, f))
            elif os.path.isfile(ref):
                candidates.add(ref)
    except OSError:
        pass
    # certs sitting in the managed cert dir
    cert_dir = os.environ.get("CERT_DIR", "/etc/haproxy/certs")
    if os.path.isdir(cert_dir):
        for name in os.listdir(cert_dir):
            if not _inventory_candidate(name):
                continue
            fp = os.path.join(cert_dir, name)
            if os.path.isfile(fp):
                candidates.add(fp)
    result = []
    for path in sorted(candidates):
        info = _inspect_cert(path, now)
        if info:
            result.append(info)
    return True, json.dumps(result)


def _inventory_candidate(name: str) -> bool:
    return not name.startswith(".") and not name.endswith(
        (".key", ".bak", ".guard.bak", ".issuer", ".ocsp", ".sctl"))


_DOMAIN_RE = re.compile(r"^[A-Za-z0-9*][A-Za-z0-9.*-]{0,253}$")
_LINEAGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,200}$")
_CERT_OPERATION_LOCK = threading.Lock()


def _certbot_binary() -> str | None:
    return (os.environ.get("CERTBOT_BIN") or shutil.which("certbot")
            or next((p for p in ("/snap/bin/certbot", "/usr/bin/certbot",
                                  "/usr/local/bin/certbot") if os.path.exists(p)), None))


@contextmanager
def _certificate_operation():
    """Do not overlap Guard config/certificate writes, even across processes.

    Certbot also owns its usual locks. They prevent racing a distribution's
    existing Certbot timer; a busy Certbot command is reported and retried later.
    """
    thread_acquired = _CERT_OPERATION_LOCK.acquire(blocking=False)
    acquired = thread_acquired
    fd = None
    try:
        if acquired:
            directory = os.path.dirname(_STATE_FILE) or "."
            os.makedirs(directory, mode=0o700, exist_ok=True)
            fd = os.open(os.path.join(directory, "certificate-operation.lock"),
                         os.O_CREAT | os.O_RDWR, 0o600)
            if os.name == "posix":
                import fcntl
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    acquired = False
            # The supported production target is Linux. The threading lock also
            # allows deterministic Windows development tests without fcntl.
        yield acquired
    finally:
        if fd is not None:
            os.close(fd)
        if thread_acquired:
            _CERT_OPERATION_LOCK.release()


def _reload_certificates() -> tuple[bool, str]:
    if _MODE == "docker":
        return run_action_fn(["docker", "kill", "-s", "HUP", _CONTAINER or "haproxy"])
    return run_action_fn(shlex.split(os.environ.get("RELOAD_CMD", "systemctl reload haproxy")))


def _pem_leaf_fingerprint(pem: str) -> str:
    match = re.search(r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", pem, re.S)
    if not match:
        raise ValueError("PEM has no certificate")
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(match.group())).hexdigest()


def _resolve_verify_addresses(host: str, port: int) -> list[tuple]:
    """Bound DNS separately: socket connect timeouts do not bound getaddrinfo.

    A stuck system resolver may leave one daemon lookup thread, but it cannot
    keep a certificate transaction open or prevent its rollback/shutdown.
    """
    result = queue.Queue(maxsize=1)

    def lookup():
        try:
            result.put(socket.getaddrinfo(host, port, type=socket.SOCK_STREAM))
        except Exception as exc:
            result.put(exc)

    threading.Thread(target=lookup, name="certificate-dns", daemon=True).start()
    try:
        addresses = result.get(timeout=5)
    except queue.Empty as exc:
        raise OSError("TLS verification DNS lookup timed out") from exc
    if isinstance(addresses, Exception):
        raise OSError("TLS verification DNS lookup failed: " + str(addresses))
    if not addresses:
        raise OSError("TLS verification endpoint has no addresses")
    return addresses[:3]


def _verify_served_certificate(mapping: dict, pem: str) -> tuple[bool, str]:
    """Verify the exact served leaf and normal TLS identity at a configured endpoint."""
    host = mapping.get("verify_host")
    if not host:
        return True, "not_configured"
    try:
        expected = _pem_leaf_fingerprint(pem)
        context = ssl.create_default_context()
        server_name = mapping.get("server_name") or host
        addresses = _resolve_verify_addresses(host, int(mapping.get("verify_port", 443)))
        last_error = "certificate not yet served"
        for attempt in range(3):
            try:
                family, sock_type, protocol, _, address = addresses[attempt % len(addresses)]
                with socket.socket(family, sock_type, protocol) as raw:
                    raw.settimeout(5)
                    raw.connect(address)
                    with context.wrap_socket(raw, server_hostname=server_name) as tls:
                        actual = hashlib.sha256(tls.getpeercert(binary_form=True)).hexdigest()
                if actual == expected:
                    return True, "verified"
                last_error = "endpoint still serves a different certificate"
            except (OSError, ValueError, ssl.SSLError) as exc:
                last_error = str(exc)
            if attempt < 2:
                time.sleep(1)
        return False, last_error
    except (OSError, ValueError, ssl.SSLError) as exc:
        return False, str(exc)


def _docker_certificate_visible(target: str) -> bool:
    code, out = _run(["docker", "inspect", "--format", "{{json .Mounts}}", _CONTAINER or "haproxy"])
    if code != 0:
        return False
    try:
        for mount in json.loads(out):
            if mount.get("Type") != "bind":
                continue
            source = os.path.realpath(mount["Source"])
            real_target = os.path.realpath(target)
            if real_target == source or real_target.startswith(source.rstrip(os.sep) + os.sep):
                return True
    except (ValueError, TypeError, KeyError):
        pass
    return False


def _deploy_certificate_pem(target: str, pem: str, mapping: dict | None = None) -> tuple[bool, str, str]:
    """Called under _certificate_operation; restore PEM and runtime on any failure.

    In-place writes preserve bind-mounted file identities. Existing certificate
    permissions are kept, while a new PEM always starts root-readable only.
    """
    mapping = mapping or {}
    if not _is_allowed(target) or not _is_allowed(os.path.realpath(target)):
        return False, "refusing certificate path outside allowed roots", "not_configured"
    if os.path.islink(target):
        return False, "refusing to replace a symlink certificate target", "not_configured"
    if _MODE == "docker" and not _docker_certificate_visible(target):
        return False, "certificate target is not bind-mounted into the HAProxy container", "not_configured"

    existed = os.path.exists(target)
    previous = None
    previous_mode = 0o600
    written = False
    verification = "not_configured"
    try:
        if existed:
            with open(target, "rb") as stream:
                previous = stream.read()
            previous_mode = stat.S_IMODE(os.stat(target).st_mode)
        os.makedirs(os.path.dirname(target), mode=0o700, exist_ok=True)
        # Check the chain's leaf and private key before changing the live file.
        with tempfile.NamedTemporaryFile("w", suffix=".pem", delete=False) as temp:
            temp.write(pem)
            candidate = temp.name
        try:
            cert_rc, cert_pub = _run(["openssl", "x509", "-in", candidate, "-pubkey", "-noout"])
            key_rc, key_pub = _run(["openssl", "pkey", "-in", candidate, "-pubout", "-passin", "pass:"])
            expiry_rc, _ = _run(["openssl", "x509", "-in", candidate, "-noout", "-checkend", "0"])
            if cert_rc or key_rc or expiry_rc or cert_pub.strip() != key_pub.strip():
                raise ValueError("invalid, expired or mismatched certificate/private key")
        finally:
            os.unlink(candidate)
        if existed:
            shutil.copy2(target, target + ".guard.bak")
        safe_mode = (previous_mode & 0o660) if existed else 0o600
        fd = os.open(target, os.O_WRONLY | os.O_CREAT, 0o600)
        written = True
        with os.fdopen(fd, "w") as stream:
            os.chmod(target, safe_mode)
            stream.truncate(0)
            stream.write(pem)
        cfg_path = os.environ.get("HAPROXY_CFG", "/etc/haproxy/haproxy.cfg")
        with open(cfg_path) as stream:
            cfg = stream.read()
        valid, message = validate_fn(cfg)
        if not valid:
            raise ValueError("HAProxy validation failed: " + message)
        ok, message = _reload_certificates()
        if not ok:
            raise ValueError("HAProxy reload failed: " + message)
        verified, detail = _verify_served_certificate(mapping, pem)
        if not verified:
            verification = "failed"
            raise ValueError("served certificate verification failed: " + detail)
        verification = detail
        return True, "PEM deployed; HAProxy validated and reloaded", verification
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        failures = [str(exc)]
        if written:
            try:
                if existed:
                    with open(target, "wb") as stream:
                        stream.write(previous)
                    os.chmod(target, previous_mode)
                else:
                    os.unlink(target)
                # Reload may partially succeed despite a failing command. Reapply
                # the old material instead of only repairing the disk copy.
                ok, detail = _reload_certificates()
                if not ok:
                    failures.append("rollback reload failed: " + detail)
            except OSError as restore_exc:
                failures.append("PEM rollback failed: " + str(restore_exc))
        return False, "; ".join(failures), verification


def _action_cert_issue(params: dict) -> tuple[bool, str]:
    with _certificate_operation() as acquired:
        if not acquired:
            return False, "another Guard config/certificate operation is in progress"
        return _issue_certificate_locked(params)


def _issue_certificate_locked(params: dict) -> tuple[bool, str]:
    """Obtain/renew a Let's Encrypt cert with certbot, assemble the HAProxy
    .pem (cert+key) and reload. dry_run (default True) exercises the ACME flow
    without issuing — flip it off to really obtain the certificate.

    params: domains (list or comma str), email, dry_run, pem_path, webroot
    Challenge method: --webroot if CERTBOT_WEBROOT / webroot param is set,
    else --standalone --http-01-port CERTBOT_HTTP_PORT (default 8888); the host
    must route /.well-known/acme-challenge/ to that port. Override the whole
    flow with CERTBOT_EXTRA.
    """
    # systemd's PATH often omits /snap/bin, so look there explicitly too.
    certbot = _certbot_binary()
    if not certbot:
        return False, "certbot not found (set CERTBOT_BIN or install certbot)"
    raw = params.get("domains") or ""
    domains = raw if isinstance(raw, list) else [d.strip() for d in str(raw).split(",")]
    domains = [d for d in domains if d]
    if not domains or not all(_DOMAIN_RE.match(d) for d in domains):
        return False, f"invalid or missing domains: {domains}"
    email = str(params.get("email", "")).strip()
    if "@" not in email:
        return False, "a valid email is required for Let's Encrypt"
    dry_run = params.get("dry_run", True)
    if not isinstance(dry_run, bool) or not isinstance(params.get("force", False), bool):
        return False, "dry_run and force must be JSON booleans"

    webroot = params.get("webroot") or os.environ.get("CERTBOT_WEBROOT")
    if webroot:
        challenge = ["--webroot", "-w", str(webroot)]
    else:
        challenge = ["--standalone", "--http-01-port",
                     os.environ.get("CERTBOT_HTTP_PORT", "8888")]
    # Pin a deterministic lineage (named after the primary domain) and allow
    # expanding it without the interactive prompt — non-interactive (-n) certbot
    # errors out on that prompt otherwise.
    primary = domains[0]
    cmd = [certbot, "certonly", "-n", "--agree-tos", "-m", email,
           "--cert-name", primary, "--expand", *challenge]
    for d in domains:
        cmd += ["-d", d]
    if dry_run:
        cmd.append("--dry-run")
    if params.get("force"):           # renew even if not yet due
        cmd.append("--force-renewal")
    extra = os.environ.get("CERTBOT_EXTRA")
    if extra:
        cmd += shlex.split(extra)

    code, out = _run(cmd, timeout=180)
    if code != 0:
        return False, "certbot failed:\n" + out[-1500:]
    if dry_run:
        return True, "dry-run succeeded (no cert issued):\n" + out[-800:]

    # assemble the HAProxy pem (cert chain + private key)
    live = os.path.join(os.environ.get("CERTBOT_LIVE_DIR", "/etc/letsencrypt/live"), primary)
    try:
        chain = open(f"{live}/fullchain.pem").read()
        key = open(f"{live}/privkey.pem").read()
    except OSError as e:
        return False, f"certbot succeeded but reading {live} failed: {e}"
    target = params.get("pem_path") or os.path.join(
        os.environ.get("CERT_DIR", "/etc/haproxy/certs"), f"{primary}.pem")
    ok, message, verification = _deploy_certificate_pem(
        target, chain.rstrip("\n") + "\n" + key, params)
    return ok, f"issued cert for {', '.join(domains)} → {target}; {message}; verification={verification}"


def _action_cert_upload(params: dict) -> tuple[bool, str]:
    name = params.get("name", "")
    content_b64 = params.get("content", "")
    if not name or not content_b64:
        return False, "missing 'name' or 'content' in cert-upload params"
    if "/" in name or name.startswith("."):
        return False, f"invalid cert name: {name!r}"
    try:
        data = base64.b64decode(content_b64)
    except Exception as e:
        return False, f"base64 decode failed: {e}"

    cert_dir = os.environ.get("CERT_DIR", "/etc/haproxy/certs")
    fpath = os.path.join(cert_dir, name)
    try:
        os.makedirs(cert_dir, exist_ok=True)
        with open(fpath, "wb") as f:
            f.write(data)
        return True, f"cert wrote {len(data)} bytes to {fpath}"
    except OSError as e:
        return False, str(e)


def _action_cert_delete(params: dict) -> tuple[bool, str]:
    name = params.get("name", "")
    if not name:
        return False, "missing 'name' in cert-delete params"
    if "/" in name or name.startswith("."):
        return False, f"invalid cert name: {name!r}"
    cert_dir = os.environ.get("CERT_DIR", "/etc/haproxy/certs")
    fpath = os.path.join(cert_dir, name)
    try:
        os.unlink(fpath)
        return True, f"deleted {fpath}"
    except OSError as e:
        return False, str(e)


def _certificate_renewal_mappings() -> list[dict]:
    path = os.environ.get("CERT_RENEW_CONFIG", "/etc/haproxy-guard/renewals.json")
    with open(path, encoding="utf-8") as stream:
        document = json.load(stream)
    mappings = document.get("certificates") if isinstance(document, dict) else None
    if not isinstance(mappings, list) or not mappings:
        raise ValueError("renewals.json requires a non-empty certificates array")
    if len(mappings) > 100:
        raise ValueError("at most 100 explicit certificate mappings are supported")
    lineages, targets = set(), set()
    result = []
    for value in mappings:
        if not isinstance(value, dict):
            raise ValueError("each renewal mapping must be an object")
        lineage, target = value.get("lineage"), value.get("pem_path")
        if not isinstance(lineage, str) or not _LINEAGE_RE.fullmatch(lineage) or lineage in (".", ".."):
            raise ValueError("invalid Certbot lineage name")
        if not isinstance(target, str) or not _is_allowed(target) or not _is_allowed(os.path.realpath(target)):
            raise ValueError("pem_path must be an absolute file under the allowed certificate roots")
        if os.path.islink(target):
            raise ValueError("pem_path must not be a symlink")
        real_target = os.path.realpath(target)
        if lineage in lineages or real_target in targets:
            raise ValueError("duplicate lineage or PEM target in renewal mappings")
        lineages.add(lineage); targets.add(real_target)
        item = {"lineage": lineage, "pem_path": target}
        host = value.get("verify_host")
        if host is not None:
            if not isinstance(host, str) or not host or len(host) > 253 or any(c.isspace() for c in host):
                raise ValueError("verify_host must be a hostname or IP address")
            port = value.get("verify_port", 443)
            if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
                raise ValueError("verify_port must be an integer from 1 to 65535")
            name = value.get("server_name") or host
            if not isinstance(name, str) or any(c.isspace() for c in name):
                raise ValueError("server_name must be a TLS server name")
            item.update(verify_host=host, verify_port=port, server_name=name)
        elif value.get("server_name") is not None or value.get("verify_port") is not None:
            raise ValueError("verify_port/server_name require verify_host")
        result.append(item)
    return result


def _certificate_inventory(stop_event: threading.Event | None = None) -> tuple[list[dict], str | None]:
    """Only public x509 metadata is returned; key bytes never enter heartbeats."""
    cfg_path = os.environ.get("HAPROXY_CFG", "/etc/haproxy/haproxy.cfg")
    try:
        with open(cfg_path) as stream:
            content = stream.read()
        if not shutil.which("openssl"):
            return [], "openssl is unavailable; certificate inventory cannot be inspected"
        candidates = set()
        # Only certificate directives, not maps/error files/private-key-only paths.
        for match in re.finditer(r"\bcrt(?:-list)?\s+(/\S+)", content):
            path = match.group(1)
            if "crt-list" in match.group(0):
                try:
                    with open(path) as stream:
                        for line in stream:
                            clean = line.strip().split("#", 1)[0]
                            if clean:
                                candidates.add(clean.split()[0])
                except OSError as exc:
                    return [], "cannot read crt-list: " + str(exc)
            elif os.path.isdir(path):
                candidates.update(os.path.join(path, name) for name in os.listdir(path) if _inventory_candidate(name))
            else:
                candidates.add(path)
        cert_dir = os.environ.get("CERT_DIR", "/etc/haproxy/certs")
        if os.path.isdir(cert_dir):
            candidates.update(os.path.join(cert_dir, name) for name in os.listdir(cert_dir)
                              if _inventory_candidate(name) and name.endswith((".pem", ".crt", ".cer", ".pem.rsa", ".pem.ecdsa", ".pem.dsa")))
        if len(candidates) > 200:
            return [], "certificate inventory exceeds the 200-file safety limit"
        now = datetime.now(timezone.utc)
        result, errors = [], []
        for path in sorted(candidates):
            if stop_event is not None and stop_event.is_set():
                return result, "certificate inventory cancelled during shutdown"
            info = _inspect_cert(path, now)
            if info is None or not isinstance(info.get("days_remaining"), int):
                errors.append(path)
            else:
                public = {key: info.get(key) for key in
                          ("path", "subject_cn", "issuer_cn", "not_after", "days_remaining", "sans")}
                # The legacy cert-list date remains compact for display, while
                # monitoring uses the exact expiry instant instead of midnight.
                public["not_after"] = info.get("not_after_full") or info.get("not_after")
                result.append(public)
        return result, ("unreadable certificate files: " + ", ".join(errors[:5])) if errors else None
    except (OSError, ValueError) as exc:
        return [], str(exc)


class CertificateLifecycle:
    """Bounded background work: never run Certbot/openssl inside a heartbeat.

    The renewal schedule is opt-in and independent of an open browser. The
    worker shares the config-operation lock with deploys and manual cert actions.
    """
    def __init__(self):
        self._stop = threading.Event()
        self._guard = threading.Lock()
        self._thread = None
        self._certificates: list[dict] = []
        self._inventory_at = None
        self._inventory_error = None
        self._summary = {"enabled": self.enabled(), "running": False,
                         "last_checked": None, "last_success": None, "last_error": None,
                         "results": []}
        self._summary_file = os.path.join(os.path.dirname(_STATE_FILE) or ".", "certificate-renewal.json")
        try:
            with open(self._summary_file) as stream:
                previous = json.load(stream)
            if isinstance(previous, dict):
                for key in ("last_checked", "last_success", "last_error", "results"):
                    if key in previous:
                        self._summary[key] = previous[key]
        except (OSError, ValueError):
            pass

    @staticmethod
    def enabled() -> bool:
        return os.environ.get("CERT_AUTO_RENEW", "0").lower() in ("1", "true", "yes")

    def snapshot(self) -> dict:
        with self._guard:
            return {"certificates": [dict(item) for item in self._certificates],
                    "certificate_inventory_at": self._inventory_at,
                    "certificate_inventory_error": self._inventory_error,
                    "certificate_renewal": json.loads(json.dumps(self._summary))}

    def refresh_inventory(self):
        try:
            inventory, error = _certificate_inventory(self._stop)
        except Exception as exc:
            inventory, error = [], str(exc)
        with self._guard:
            # Keep last good data on a read failure, and make its stale state
            # explicit instead of replacing it with a misleading empty list.
            if not error:
                self._certificates = inventory
                self._inventory_at = time.time()
            self._inventory_error = error

    def _persist_summary(self):
        try:
            os.makedirs(os.path.dirname(self._summary_file), mode=0o700, exist_ok=True)
            with self._guard:
                data = json.dumps(self._summary)
            fd = os.open(self._summary_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as stream:
                stream.write(data)
        except OSError:
            # The in-memory error/result is still included in every heartbeat.
            pass

    def renew_once(self):
        if not self.enabled():
            return
        with self._guard:
            self._summary.update(enabled=True, running=True, last_checked=time.time())
        results = []
        error = None
        try:
            mappings = _certificate_renewal_mappings()
            certbot = _certbot_binary()
            if not certbot:
                raise ValueError("certbot not found; automatic certificate renewal cannot run")
            for mapping in mappings:
                if self._stop.is_set():
                    break
                lineage, target = mapping["lineage"], mapping["pem_path"]
                item = {"lineage": lineage, "target": target, "ok": False,
                        "renewed": False, "deployed": False, "verification": "not_configured"}
                try:
                    with _certificate_operation() as acquired:
                        if not acquired:
                            raise ValueError("another Guard config/certificate operation is in progress")
                        live = os.path.join(os.environ.get("CERTBOT_LIVE_DIR", "/etc/letsencrypt/live"), lineage)
                        with open(os.path.join(live, "fullchain.pem")) as stream:
                            before = stream.read()
                        code, output = _run([certbot, "renew", "--cert-name", lineage,
                                             "--no-random-sleep-on-renew", "--quiet"], timeout=240)
                        if code:
                            raise ValueError("certbot renew failed: " + output[-800:])
                        with open(os.path.join(live, "fullchain.pem")) as stream:
                            chain = stream.read()
                        with open(os.path.join(live, "privkey.pem")) as stream:
                            key = stream.read()
                        candidate = chain.rstrip("\n") + "\n" + key
                        item["renewed"] = chain != before
                        try:
                            with open(target) as stream:
                                current = stream.read()
                        except FileNotFoundError:
                            current = None
                        # Certbot exit 0 also means "not due". Compare actual
                        # material, and heal a previously failed deployment too.
                        if candidate != current:
                            ok, message, verification = _deploy_certificate_pem(target, candidate, mapping)
                            item.update(ok=ok, message=message, verification=verification, deployed=ok)
                        elif mapping.get("verify_host"):
                            verified, detail = _verify_served_certificate(mapping, candidate)
                            if verified:
                                item.update(ok=True, message="certificate unchanged and served fingerprint verified", verification=detail)
                            else:
                                # A system Certbot timer may already have updated
                                # the disk file but omitted a HAProxy reload.
                                ok, message, verification = _deploy_certificate_pem(target, candidate, mapping)
                                item.update(ok=ok, message=message, verification=verification, deployed=ok)
                        else:
                            item.update(ok=True, message="certificate material unchanged; no reload needed")
                except (OSError, ValueError) as exc:
                    item["message"] = str(exc)
                results.append(item)
            failed = [item["message"] for item in results if not item["ok"]]
            error = "; ".join(failed)[:2000] if failed else None
        except (OSError, ValueError) as exc:
            error = str(exc)
        except Exception as exc:
            error = "unexpected certificate renewal failure: " + str(exc)
        with self._guard:
            self._summary.update(running=False, last_error=error, results=results)
            if not error and results:
                self._summary["last_success"] = time.time()
        self._persist_summary()

    def start(self):
        self._thread = threading.Thread(target=self._loop, name="certificate-lifecycle", daemon=True)
        self._thread.start()

    def _loop(self):
        next_inventory = next_renewal = 0.0
        while not self._stop.is_set():
            now = time.monotonic()
            if now >= next_inventory:
                self.refresh_inventory()
                next_inventory = now + _bounded_env_seconds("CERT_INVENTORY_INTERVAL", 300, 60)
            if self.enabled() and now >= next_renewal and not self._stop.is_set():
                self.renew_once()
                if not self._stop.is_set():
                    self.refresh_inventory()
                next_renewal = time.monotonic() + _bounded_env_seconds("CERT_RENEW_INTERVAL", 43200, 300)
            self._stop.wait(1)

    def stop(self):
        self._stop.set()
        # Current subprocess/network calls are bounded. Let a live transaction
        # finish/rollback before systemd terminates this service's cgroup.
        if self._thread:
            self._thread.join(timeout=630)


def _bounded_env_seconds(name: str, default: int, minimum: int) -> int:
    try:
        return max(minimum, int(os.environ.get(name, str(default))))
    except ValueError:
        return default


_ACTIONS = {
    "restart": _action_restart,
    "stop": _action_stop,
    "start": _action_start,
    "config-get": _action_config_get,
    "config-bundle": _action_config_bundle,
    "cert-list": _action_cert_list,
    "cert-upload": _action_cert_upload,
    "cert-delete": _action_cert_delete,
    "cert-issue": _action_cert_issue,
}

_PARAM_ACTIONS = ("cert-upload", "cert-delete", "cert-issue")


def handle_action(action: dict | None) -> dict | None:
    if not action:
        return None
    action_type = action.get("type", "")
    params = action.get("params", {})
    handler = _ACTIONS.get(action_type)
    if handler is None:
        return {"type": action_type, "ok": False, "error": f"unknown action: {action_type}"}
    if action_type in ("restart", "stop", "start", "cert-upload", "cert-delete"):
        with _certificate_operation() as acquired:
            if not acquired:
                return {"type": action_type, "ok": False,
                        "error": "another Guard config/certificate operation is in progress", "_ts": time.time()}
            ok, msg = handler(params) if action_type in _PARAM_ACTIONS else handler()
    elif action_type in _PARAM_ACTIONS:
        ok, msg = handler(params)
    else:
        ok, msg = handler()
    return {"type": action_type, "ok": ok, "error" if not ok else "output": msg, "_ts": time.time()}


# ── heartbeat HTTP helper ────────────────────────────────────────────────

def heartbeat(url: str, node_id: str, token: str, payload: dict) -> dict:
    req = urllib.request.Request(
        f"{url.rstrip('/')}/api/agent/{node_id}/heartbeat",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {token}"},
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode())


# ── main loop ────────────────────────────────────────────────────────────


# Panel updates require a root-installed public key. The API never supplies it.
UPDATE_HOME = Path("/opt/haproxy-guard")
UPDATE_KEY = UPDATE_HOME / "agent-release.pem"
UPDATE_STATE = UPDATE_HOME / ".agent-update.json"
UPDATE_SCRIPT = UPDATE_HOME / "haproxy_guard_agent.py"


def update_pin():
    try:
        if (Path(__file__).resolve() == UPDATE_SCRIPT and os.geteuid() == 0
                and UPDATE_KEY.is_file() and Path("/run/systemd/system").exists()
                and all(shutil.which(tool) for tool in ("openssl", "systemd-run", "flock"))
                and all(p.stat().st_uid == 0 and not p.stat().st_mode & 0o022
                        for p in (UPDATE_HOME, UPDATE_KEY, UPDATE_SCRIPT))):
            return hashlib.sha256(UPDATE_KEY.read_bytes()).hexdigest()
    except (OSError, AttributeError):
        pass
    return None


def update_report():
    try:
        return json.loads(UPDATE_STATE.read_text())
    except (ValueError, OSError):
        return {}


def save_update(job_id, status):
    tmp = UPDATE_STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(dict(id=job_id, status=status)))
    os.replace(tmp, UPDATE_STATE)


def verify_agent(package, directory):
    data = base64.b64decode(package["data"], validate=True)
    signature = base64.b64decode(package["signature"], validate=True)
    if len(data) > 1048576 or hashlib.sha256(data).hexdigest() != package["digest"]:
        raise ValueError("Invalid package")
    candidate = directory / "candidate.py"
    candidate.write_bytes(data)
    (directory / "signature").write_bytes(signature)
    subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(UPDATE_KEY),
                    "-signature", str(directory / "signature"), str(candidate)],
                   check=True, timeout=10, capture_output=True)
    match = re.search(rb'^AGENT_VERSION = os.environ.get\("AGENT_VERSION", "(\d+\.\d+\.\d+)"\)', data, re.M)
    if (not match or match[1].decode() != package["version"]
            or tuple(map(int, package["version"].split("."))) <= tuple(map(int, AGENT_VERSION.split(".")))):
        raise ValueError("Version must increase")
    compile(data, str(candidate), "exec")
    return candidate


def install_agent(package):
    job_id = package.get("id")
    if not isinstance(job_id, str) or not re.fullmatch("[0-9a-f]{32}", job_id) or not update_pin():
        return
    try:
        with tempfile.TemporaryDirectory(dir=UPDATE_HOME) as temp:
            candidate = verify_agent(package, Path(temp))
            candidate.chmod(0o755)
            previous = UPDATE_HOME / (".previous-" + job_id)
            shutil.copy2(UPDATE_SCRIPT, previous)
            # Independent of this process and of control-plane availability.
            recovery = """
                cd /opt/haproxy-guard || exit 1
                exec 9>.agent-update.lock
                flock 9
                test -f ".previous-$1" || exit 0
                mv ".previous-$1" haproxy_guard_agent.py || exit 1
                printf '{"id":"%s","status":"rolled_back"}' "$1" >.agent-update.json
                systemctl reset-failed haproxy-guard-agent.service || :
                systemctl restart haproxy-guard-agent.service
            """
            subprocess.run(["systemd-run", "--unit=hg-agent-" + job_id, "--collect", "--on-active=100s", "--timer-property=AccuracySec=1s",
                            "/bin/sh", "-ec", recovery, "recover", job_id], check=True, timeout=10)
            save_update(job_id, "verifying")
            os.replace(candidate, UPDATE_SCRIPT)
        os.execv(sys.executable, [sys.executable, str(UPDATE_SCRIPT)])
    except (KeyError, TypeError, ValueError, OSError, SyntaxError, subprocess.SubprocessError) as exc:
        print("[agent] update failed:", type(exc).__name__, file=sys.stderr)
        save_update(job_id, "failed")


def confirm_agent(report):
    import fcntl
    job_id = report["id"]
    with (UPDATE_HOME / ".agent-update.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = UPDATE_HOME / (".previous-" + job_id)
        if previous.exists() and update_report() == report:
            previous.unlink()
            save_update(job_id, "success")


def main() -> int:
    url = os.environ.get("GUARD_URL")
    if not url:
        print("GUARD_URL is required", file=sys.stderr)
        return 2

    node_id = os.environ.get("NODE_ID")
    token = os.environ.get("NODE_TOKEN")

    # ── auto-enrollment ───────────────────────────────────────────────
    if not node_id or not token:
        # try saved state first
        saved = _load_state()
        if saved:
            node_id = saved.get("node_id", "")
            token = saved.get("token", "")
            if node_id and token:
                print(f"[agent] loaded state: node={node_id}")
        # enroll if still no credentials
        if not node_id or not token:
            if not os.environ.get("ENROLL_KEY"):
                print("Set ENROLL_KEY (same as HG_ADMIN_KEY) to auto-enroll, "
                      "or NODE_ID+NODE_TOKEN from manual enrollment",
                      file=sys.stderr)
                return 2
            try:
                node_id, token = auto_enroll(url)
            except (urllib.error.URLError, OSError, ValueError) as exc:
                print(f"[agent] auto-enroll failed: {exc}", file=sys.stderr)
                return 2

    cfg_path = os.environ.get("HAPROXY_CFG", "/etc/haproxy/haproxy.cfg")
    interval = float(os.environ.get("INTERVAL", "10"))
    stats_addr = find_stats_socket(cfg_path)
    print(f"[agent] stats socket: {stats_addr or 'not found — metrics disabled'}")

    if _MODE == "systemd":
        reload_cmd = shlex.split(os.environ.get("RELOAD_CMD", "systemctl reload haproxy"))
    else:
        reload_cmd = []

    agent_started_at = time.time()
    hav = haproxy_version_fn()

    backup = {}
    next_backup = 0
    deployment_failure = None
    current_version: int | None = None
    current_content = ""
    if os.path.exists(cfg_path):
        try:
            current_content = open(cfg_path).read()
        except OSError:
            pass

    print(f"[agent] v{AGENT_VERSION} mode={_MODE} node={node_id} "
          f"cfg={cfg_path} haproxy={hav} → {url}")

    stopping = threading.Event()
    certificates = CertificateLifecycle()
    certificates.start()
    old_handlers = {}
    if threading.current_thread() is threading.main_thread():
        for signum in (signal.SIGTERM, signal.SIGINT):
            old_handlers[signum] = signal.getsignal(signum)
            signal.signal(signum, lambda _signum, _frame: stopping.set())
    try:
        verified_once = None
        last_action_result: dict | None = None

        while not stopping.is_set():
            # Check HAProxy service status
            service_status = "running"
            if _MODE == "docker":
                code, out = _run(["docker", "inspect", "-f", "{{.State.Running}}", _CONTAINER], timeout=5)
                if code != 0 or "true" not in out.lower():
                    service_status = "stopped"
            elif _MODE == "systemd":
                code, _ = _run(["systemctl", "is-active", "haproxy"], timeout=5)
                if code != 0:
                    service_status = "stopped"

            if time.monotonic() >= next_backup:
                try:
                    backup = backup_config(cfg_path)
                except OSError:
                    backup = {"error": "Unable to save local configuration"}
                next_backup = time.monotonic() + 60
            pin = update_pin()
            report = update_report() if pin else {}
            payload = {
                "agent_version": AGENT_VERSION,
                "haproxy_version": hav,
                "config_version": current_version,
                "config_hash": config_hash(current_content),
                "service_status": service_status,
                "deployment_failure": deployment_failure,
                "metrics": {"update_pin": pin, "update_result": report, "agent_started_at": agent_started_at, "host": host_metrics(), "backup": backup, "target_validation": True, **collect_metrics(stats_addr), **certificates.snapshot()},
            }
            if last_action_result:
                payload["last_action"] = last_action_result

            try:
                reply = heartbeat(url, node_id, token, payload)
            except (urllib.error.URLError, OSError, ValueError) as exc:
                verified_once = None
                print(f"[agent] heartbeat error: {exc}", file=sys.stderr)
                time.sleep(interval)
                continue

            deployment_failure = None
            last_action_result = None
            if report.get("status") == "verifying" and reply.get("update_ack") == report.get("id"):
                # Require two acknowledged heartbeats before releasing the fallback.
                if verified_once == report["id"]:
                    confirm_agent(report)
                verified_once = report["id"]
            elif (reply.get("agent_update") and not reply.get("action") and not reply.get("desired_config")
                  and service_status == "running" and report.get("status") != "verifying"):
                install_agent(reply["agent_update"])
            pending = reply.get("action")
            if pending:
                print(f"[agent] action received: {pending.get('type')}")
                last_action_result = handle_action(pending)
                if last_action_result:
                    ok = last_action_result.get("ok", False)
                    status = "OK" if ok else "FAIL"
                    detail = last_action_result.get("error") or last_action_result.get("output", "")
                    print(f"[agent] action {pending['type']}: {status} - {detail[:120]}")

            decision = decide(reply.get("desired_version"),
                              reply.get("desired_config"),
                              current_version, current_content, reply.get("desired_files"))

            # A version must pass target validation even when its text is unchanged.
            if decision in ("apply", "adopt"):
                desired = reply["desired_config"]
                if desired is None:
                    print("[agent] desired_config is None, skipping apply", file=sys.stderr)
                else:
                    with _certificate_operation() as acquired:
                        if not acquired:
                            print("[agent] config apply postponed while certificate operation is active", file=sys.stderr)
                        else:
                            try:
                                backup_config(cfg_path)
                            except OSError:
                                ok, msg = False, "deployment blocked: local configuration backup failed"
                            else:
                                ok, msg = apply_config_bundle(desired, reply.get("desired_files"), cfg_path, reload_cmd)
                            next_backup = 0
                            if ok:
                                current_content = desired
                                current_version = reply["desired_version"]
                                print(f"[agent] {msg}; now at version {current_version}")
                            else:
                                deployment_failure = {"version": reply["desired_version"], "message": msg[:800]}
                                print(f"[agent] {msg}", file=sys.stderr)

            time.sleep(interval)
    finally:
        certificates.stop()
        for signum, handler in old_handlers.items():
            signal.signal(signum, handler)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
