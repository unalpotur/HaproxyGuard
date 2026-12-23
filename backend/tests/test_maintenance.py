"""Exercise version gates without modifying the OS or restarting live services."""
import importlib.util
import json
from pathlib import Path
from unittest.mock import Mock, call

import pytest


def module(name):
    path = Path(__file__).resolve().parents[2] / "scripts" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    return tool


def test_panel_rollback(monkeypatch, tmp_path):
    monkeypatch.chdir(Path.cwd())
    tool = module("maintenance")
    target = tmp_path / "approved"
    old = {"api": "previous"}
    new = {"api": "next"}
    target.write_text(json.dumps(dict(version="1.2.3", images=new)))
    monkeypatch.setattr(tool, "APPROVED", target)
    monkeypatch.setattr(tool, "images", lambda: old)
    monkeypatch.setattr(tool, "run", Mock())
    switch = Mock(side_effect=[RuntimeError("unhealthy"), None])
    monkeypatch.setattr(tool, "switch", switch)
    with pytest.raises(ValueError):
        tool.upgrade("1.2.4")
    switch.assert_not_called()
    assert tool.upgrade("1.2.3") == "rolled_back"
    assert switch.call_args_list == [call(new), call(old)]
    assert target.exists()


@pytest.mark.parametrize("scenario", ["normal", "extra", "stale", "failure"])
def test_haproxy_upgrade(monkeypatch, scenario):
    monkeypatch.setenv("LC_ALL", "C")
    monkeypatch.setenv("DEBIAN_FRONTEND", "noninteractive")
    monkeypatch.setenv("NEEDRESTART_MODE", "l")
    tool = module("haproxy-package")
    monkeypatch.setattr(tool.sys, "argv", ["test", "3.2"])
    state = dict(installed="3.1", candidate="3.3" if scenario == "stale" else "3.2", available=True)
    monkeypatch.setattr(tool, "package", Mock(side_effect=[state, dict(installed="3.2")]))
    monkeypatch.setattr(tool, "run", Mock(return_value="Inst haproxy\n" + ("Remv other" if scenario == "extra" else "")))
    monkeypatch.setattr(tool, "download", lambda d,v:v)
    activate = Mock(side_effect=[RuntimeError("failed"), None] if scenario == "failure" else None)
    monkeypatch.setattr(tool, "activate", activate)
    if scenario in ("extra","stale"):
        with pytest.raises(RuntimeError):
            tool.main()
        activate.assert_not_called()
    else:
        tool.main()
        assert activate.call_args_list == [call("3.2")] + ([call("3.1")] if scenario == "failure" else [])
