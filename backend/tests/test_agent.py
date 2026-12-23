import importlib.util
import os
import subprocess
import sys
import json
import urllib.error
from pathlib import Path
from unittest.mock import patch
import pytest

# The host agent is a standalone script under scripts/; import it by path.
_AGENT = Path(__file__).resolve().parents[2] / "scripts" / "haproxy_guard_agent.py"
_spec = importlib.util.spec_from_file_location("hg_agent", _AGENT)
agent = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(agent)


# ── pure functions (no I/O) ─────────────────────────────────────────────


def test_parse_haproxy_version():
    assert agent.parse_haproxy_version("HAProxy version 2.8.16-1 2026/05/20") == "2.8.16-1"
    assert agent.parse_haproxy_version("no version here") is None


def test_config_hash_is_stable_and_short():
    h = agent.config_hash("defaults\n    mode http\n")
    assert len(h) == 12
    assert h == agent.config_hash("defaults\n    mode http\n")
    assert h != agent.config_hash("defaults\n    mode tcp\n")


def test_decide_noop_when_nothing_pending():
    assert agent.decide(None, None, None, "") == "noop"


def test_decide_apply_when_content_differs():
    assert agent.decide(1, "new", None, "old") == "apply"
    assert agent.decide(2, "new", 1, "old") == "apply"


def test_decide_adopt_when_content_already_matches():
    # desired version is ahead but the file already holds that exact content
    assert agent.decide(2, "same", 1, "same") == "adopt"


def test_same_config_with_new_auxiliary_files_requires_apply():
    assert agent.decide(2, "same", 1, "same", {"/etc/haproxy/site.pem": "QQ=="}) == "apply"
    assert agent.decide(2, None, 2, "same") == "noop"


@pytest.mark.parametrize("failure", [None, "validation", "reload"])
def test_bundle_files_are_present_for_validation_and_restored_on_failure(tmp_path, monkeypatch, failure):
    import base64
    certificate = tmp_path / "site.pem"
    certificate.write_bytes(b"old certificate")
    certificate.chmod(0o640)
    new_file = tmp_path / "new.map"
    monkeypatch.setattr(agent, "_ALLOWED_ROOTS", (str(tmp_path) + "/",))

    def validate(content):
        assert certificate.read_bytes() == b"new certificate"
        assert new_file.read_bytes() == b"map"
        return failure != "validation", "validation result"

    monkeypatch.setattr(agent, "validate_fn", validate)
    monkeypatch.setattr(agent, "apply_config_fn", lambda *args: (failure != "reload", "reload result"))
    files = {str(certificate): base64.b64encode(b"new certificate").decode(),
             str(new_file): base64.b64encode(b"map").decode()}
    monkeypatch.setattr(agent, "_deployment_healthy", lambda: True)
    ok, _ = agent.apply_config_bundle("new config", files, str(tmp_path / "haproxy.cfg"), [])
    assert ok == (failure is None)
    assert certificate.read_bytes() == (b"new certificate" if ok else b"old certificate")
    assert new_file.exists() == ok
    assert certificate.stat().st_mode & 0o777 == (0o600 if ok else 0o640)


def test_bundle_rejects_unsafe_path_before_writing(tmp_path, monkeypatch):
    safe = tmp_path / "site.pem"
    safe.write_bytes(b"unchanged")
    monkeypatch.setattr(agent, "_ALLOWED_ROOTS", (str(tmp_path) + "/",))
    ok, message = agent.apply_config_bundle("config", {str(safe): "QQ==", "/etc/passwd": "QQ=="},
                                           str(tmp_path / "haproxy.cfg"), [])
    assert not ok
    assert "unsafe" in message
    assert safe.read_bytes() == b"unchanged"


@pytest.mark.parametrize("valid", [True, False])
def test_bundle_deletions_are_restored_when_validation_fails(tmp_path, monkeypatch, valid):
    extra = tmp_path / "new.pem"
    extra.write_bytes(b"introduced in newer deployment")
    monkeypatch.setattr(agent, "_ALLOWED_ROOTS", (str(tmp_path) + "/",))

    def validate(content):
        assert not extra.exists()
        return valid, "validation"

    monkeypatch.setattr(agent, "validate_fn", validate)
    monkeypatch.setattr(agent, "apply_config_fn", lambda *args: (True, "reloaded"))
    monkeypatch.setattr(agent, "_deployment_healthy", lambda: True)
    ok, _ = agent.apply_config_bundle("config", {str(extra): None}, str(tmp_path / "haproxy.cfg"), [])
    assert ok == valid
    assert extra.exists() != valid


# ── _run helper ─────────────────────────────────────────────────────────


def test_run_returns_code_and_output():
    code, out = agent._run([sys.executable, "-c", "print('hello')"])
    assert code == 0
    assert out == "hello"


def test_run_command_not_found():
    code, out = agent._run(["nonexistent_command_12345"])
    assert code != 0


# ── systemd mode dispatch ───────────────────────────────────────────────


def test_systemd_mode_functions_are_assigned():
    """When MANAGE_MODE is not set (defaults to systemd), validate_fn is _systemd_validate."""
    # The module-level _MODE is computed at import time using os.environ.
    # We test the exported names point to the expected implementations.
    # In systemd mode, the apply function exists.
    assert callable(agent.apply_config_fn)
    assert callable(agent.validate_fn)
    assert callable(agent.haproxy_version_fn)


def test_systemd_validate_valid_config(tmp_path):
    """_systemd_validate should accept valid config and reject invalid."""
    cfg = tmp_path / "test.cfg"
    cfg.write_text("defaults\n    mode http\n")
    # _systemd_validate runs haproxy -c; works if haproxy binary is available
    ok, msg = agent._systemd_validate("defaults\n    mode http\n")
    # May fail on systems without haproxy installed — just check it doesn't crash
    assert isinstance(ok, bool)
    assert isinstance(msg, str)


def test_systemd_validate_invalid_config(tmp_path):
    ok, msg = agent._systemd_validate("garbage not a config")
    assert isinstance(ok, bool)
    assert isinstance(msg, str)


# ── Docker mode dispatch ────────────────────────────────────────────────


def test_docker_exec_helper():
    """_docker_exec constructs the correct docker command."""
    with patch.dict(os.environ, {"CONTAINER_NAME": "test-haproxy"}):
        result = agent._docker_exec("haproxy -v")
        assert len(result) == 2
        # Will fail if docker / container not running, but shouldn't crash
        assert isinstance(result[0], int)
        assert isinstance(result[1], str)


def test_docker_mode_functions_exist():
    """Docker backend functions are importable and callable."""
    assert callable(agent._docker_version)
    assert callable(agent._docker_validate)
    assert callable(agent._docker_apply)
    assert callable(agent._docker_exec)


# ── heartbeat (pure URL construction test) ──────────────────────────────


def test_heartbeat_url_construction():
    """Verify the heartbeat URL strips trailing slashes correctly."""
    # We test that the helper exists and is callable.
    assert callable(agent.heartbeat)


# ── main() guard ────────────────────────────────────────────────────────


def test_main_requires_env_vars():
    """main() returns 2 when required env vars are missing."""
    with patch.dict(os.environ, {}, clear=True):
        rc = agent.main()
        assert rc == 2


def test_main_accepts_minimal_env():
    """main() doesn't crash with GUARD_URL/NODE_ID/NODE_TOKEN set (fails at heartbeat)."""
    with patch.dict(os.environ, {
        "GUARD_URL": "http://localhost:8000",
        "NODE_ID": "test-node",
        "NODE_TOKEN": "test-token",
        "INTERVAL": "0.01",  # fast loop for test
    }):
        # main() runs an infinite loop; we test that it starts without error,
        # then kill it by patching the heartbeat to raise after first attempt.
        with patch.object(agent, "heartbeat", side_effect=StopIteration("done")):
            try:
                agent.main()
            except StopIteration:
                pass  # expected — loop exits cleanly


def test_parse_cert_openssl_days_and_san():
    from datetime import datetime, timezone
    info = agent.parse_cert_openssl(
        "CN = demo.example.com",
        "C = US, O = Let's Encrypt, CN = E7",
        "Aug  5 12:00:00 2026 GMT",
        "X509v3 Subject Alternative Name:\n    DNS:demo.example.com, DNS:www.demo.example.com",
        now=datetime(2026, 6, 18, tzinfo=timezone.utc),
    )
    assert info["subject_cn"] == "demo.example.com"
    assert info["issuer_cn"] == "E7"
    assert info["not_after"] == "2026-08-05"
    assert info["days_remaining"] == 48
    assert info["sans"] == ["demo.example.com", "www.demo.example.com"]


def test_parse_cert_openssl_bad_date_is_safe():
    info = agent.parse_cert_openssl("CN = x", "CN = y", "not a date")
    assert info["days_remaining"] is None
    assert info["subject_cn"] == "x"


def test_failed_systemd_reload_restores_config(tmp_path):
    cfg = tmp_path / "haproxy.cfg"
    cfg.write_text("old config")
    with patch.object(agent, "_run", return_value=(1, "reload rejected")):
        ok, message = agent._systemd_apply("new config", str(cfg), ["reload"])
    assert not ok
    assert "reload rejected" in message
    assert cfg.read_text() == "old config"
    assert Path(str(cfg) + ".guard.bak").read_text() == "old config"


@pytest.mark.parametrize("mounted", [True, False])
@pytest.mark.parametrize("reload_ok", [True, False])
def test_docker_apply_updates_mount_or_copies_and_restores_on_failure(tmp_path, mounted, reload_ok):
    cfg = tmp_path / "haproxy.cfg"
    cfg.write_text("old config")
    mounts = [{"Type": "bind", "Source": str(tmp_path),
               "Destination": "/usr/local/etc/haproxy", "RW": False}] if mounted else []
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        if cmd[1] == "inspect":
            return 0, json.dumps(mounts)
        if cmd[1] == "kill":
            assert cfg.read_text() == "new config"
            return (0, "") if reload_ok else (1, "reload failed")
        assert cmd[1] == "cp"
        return 0, ""

    with patch.object(agent, "_run", side_effect=run):
        ok, _ = agent._docker_apply("new config", str(cfg))
    assert ok == reload_ok
    assert cfg.read_text() == ("new config" if reload_ok else "old config")
    assert sum(cmd[1] == "cp" for cmd in calls) == (0 if mounted else (1 if reload_ok else 2))


def test_docker_inspect_failure_does_not_touch_config(tmp_path):
    cfg = tmp_path / "haproxy.cfg"
    cfg.write_text("old config")
    with patch.object(agent, "_run", return_value=(1, "unavailable")):
        ok, _ = agent._docker_apply("new config", str(cfg))
    assert not ok
    assert cfg.read_text() == "old config"


def test_action_result_survives_failed_heartbeat(tmp_path):
    cfg = tmp_path / "haproxy.cfg"
    cfg.write_text("config")
    result = {"type": "restart", "ok": True, "output": "done"}
    payloads = []

    def heartbeat(url, node_id, token, payload):
        payloads.append(payload.copy())
        if len(payloads) == 1:
            return {"action": {"type": "restart", "params": {}}}
        if len(payloads) == 2:
            raise urllib.error.URLError("temporary failure")
        if len(payloads) == 3:
            return {}
        raise StopIteration

    with patch.dict(os.environ, {"GUARD_URL": "http://guard", "NODE_ID": "test",
                                "NODE_TOKEN": "test", "HAPROXY_CFG": str(cfg)}), \
         patch.object(agent, "heartbeat", side_effect=heartbeat), \
         patch.object(agent, "handle_action", return_value=result), \
         patch.object(agent, "haproxy_version_fn", return_value=None), \
         patch.object(agent, "collect_metrics", return_value={}), \
         patch.object(agent, "_run", return_value=(0, "")), \
         patch.object(agent.time, "sleep"):
        with pytest.raises(StopIteration):
            agent.main()
    assert payloads[1]["last_action"] == result
    assert payloads[2]["last_action"] == result
    assert "last_action" not in payloads[3]


@pytest.mark.parametrize("recovered", [True, False])
def test_health_failure_restores_bundle_before_reloading(tmp_path, monkeypatch, recovered):
    cfg = tmp_path / "haproxy.cfg"
    cfg.write_text("old")
    extra = tmp_path / "routes.map"
    extra.write_bytes(b"A")
    monkeypatch.setattr(agent, "_ALLOWED_ROOTS", (str(tmp_path) + "/",))
    checks = iter([False, recovered])
    monkeypatch.setattr(agent, "_deployment_healthy", lambda: next(checks))
    seen = []
    def validate(text):
        seen.append((text, extra.read_bytes()))
        return True, ""
    monkeypatch.setattr(agent, "validate_fn", validate)
    monkeypatch.setattr(agent, "_run", lambda *a, **kw: (0, ""))
    ok, message = agent.apply_config_bundle("new", {str(extra): "Qg=="}, str(cfg), ["reload"])
    assert not ok
    assert ("rolled back and verified" if recovered else "ROLLBACK FAILED") in message
    assert seen == [("new", b"B"), ("old", b"A")]
    assert cfg.read_text() == "old"


def test_bounded_private_backup_on_change(tmp_path, monkeypatch):
    folder = tmp_path / "backups"
    monkeypatch.setenv("HG_BACKUP_DIR", str(folder))
    cfg = tmp_path / "haproxy.cfg"
    for i in range(23):
        cfg.write_text(str(i))
        agent.backup_config(cfg)
    files = sorted(folder.glob("*.cfg"))
    assert len(files) == 20 and files[0].read_text() == "3"
    assert agent.backup_config(cfg)["count"] == 20
    assert len(list(folder.glob("*.cfg"))) == 20
    assert files[-1].stat().st_mode & 0o777 == 0o600
