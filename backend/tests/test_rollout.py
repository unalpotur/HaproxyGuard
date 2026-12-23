import importlib.util
from pathlib import Path
from unittest.mock import Mock

import pytest


spec = importlib.util.spec_from_file_location(
    "rollout", Path(__file__).resolve().parents[2] / "scripts/update-agent.py")
rollout = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rollout)
IP = "192.0.2.20"


@pytest.mark.parametrize("url", [
    None, "http://example.org", "https://user:pass@example.org",
    "https://example.org/api", "http://127.0.0.1.evil.test",
])
def test_install_requires_trusted_endpoint(url):
    ssh = Mock()
    with pytest.raises(ValueError):
        rollout.install_new(ssh, IP, url)
    ssh.assert_not_called()


def test_new_install(monkeypatch):
    ssh = Mock()
    enroll = Mock(return_value=b'{"node":{"id":"lab"},"token":"test-token"}')
    monkeypatch.setattr(rollout.subprocess, "check_output", enroll)
    monkeypatch.setattr(rollout.time, "sleep", lambda _: None)
    monkeypatch.setattr(rollout, "node", lambda _: dict(
        id="lab", status="online", agent_version=rollout.release_version(rollout.SOURCE.read_bytes())))
    rollout.install_new(ssh, IP, "https://panel.example.org/")
    preflight, upload, *pins, env, unit = ssh.call_args_list
    public = rollout.ROOT / "scripts/agent-release.pem"
    if public.exists():
        assert len(pins) == 1 and pins[0].args[1] == public.read_bytes()
    else:
        assert not pins
    assert "haproxy -c" in preflight.args[0] and "/api/health" in preflight.args[0]
    assert upload.args[1] == rollout.SOURCE.read_bytes()
    assert b"NODE_TOKEN=test-token" in env.args[1]
    assert b"GUARD_URL=https://panel.example.org\nNODE_ID=lab" in env.args[1]
    assert all("test-token" not in call.args[0] for call in ssh.call_args_list)
    assert b"ExecStart=" in unit.args[1]
    enroll.assert_called_once()


def test_failed_preflight_does_not_enroll(monkeypatch):
    enroll = Mock()
    monkeypatch.setattr(rollout.subprocess, "check_output", enroll)
    with pytest.raises(RuntimeError):
        rollout.install_new(Mock(side_effect=RuntimeError), IP, "http://127.0.0.1:18881")
    enroll.assert_not_called()


def test_stage_scoped_to_host(monkeypatch, tmp_path):
    monkeypatch.setattr(rollout.Path, "home", lambda: tmp_path)
    rollout.stage(IP)
    assert rollout.release_file(IP).read_bytes() == rollout.SOURCE.read_bytes()
    assert not rollout.release_file("192.0.2.21").exists()
