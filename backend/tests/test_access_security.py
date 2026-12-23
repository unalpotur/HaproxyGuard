import asyncio
import subprocess
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from app.orm import ClusterNodeRow


@pytest.mark.parametrize("ssh_host,expected", [
    (None, "192.0.2.10"), ("", "192.0.2.10"), ("  ", "192.0.2.10"),
    ("management.example.test", "management.example.test"),
])
async def test_auto_install_defaults_ssh_host_to_address(client, monkeypatch, session_factory, ssh_host, expected):
    import app.main as m
    install = AsyncMock()
    monkeypatch.setattr(m, "_ssh_deploy", install)
    response = await client.post("/api/cluster/nodes", json={
        "name": "edge", "address": "192.0.2.10", "ssh_host": ssh_host,
        "ssh_user": "operator", "ssh_password": "synthetic-password", "auto_deploy": True,
    })
    assert response.status_code == 200
    await asyncio.sleep(0)
    body = response.json()
    install.assert_awaited_once_with(body["node"]["id"], expected, "operator",
                                     "synthetic-password", body["token"], "auto")
    async with session_factory() as db:
        row = await db.get(ClusterNodeRow, body["node"]["id"])
        assert row.ssh_host == expected


@pytest.mark.parametrize("address", ["-oProxyCommand=bad", "host;bad", "", "http://192.0.2.10"])
async def test_auto_install_validates_fallback_address(client, monkeypatch, address):
    import app.main as m
    install = AsyncMock()
    monkeypatch.setattr(m, "_ssh_deploy", install)
    response = await client.post("/api/cluster/nodes", json={
        "name": "edge", "address": address, "auto_deploy": True,
    })
    assert response.status_code == 422
    install.assert_not_called()


async def test_manual_enrollment_does_not_install_agent(client, monkeypatch):
    import app.main as m
    install = AsyncMock()
    monkeypatch.setattr(m, "_ssh_deploy", install)
    response = await client.post("/api/cluster/nodes", json={"name": "edge", "address": "192.0.2.10"})
    assert response.status_code == 200
    assert response.json()["node"]["ssh_host"] is None
    install.assert_not_called()


@pytest.mark.parametrize("path", [
    "/api/local-config", "/api/versions", "/api/versions/v1",
    "/api/versions/diff?a=v1&b=v2", "/api/cluster/nodes",
    "/api/cluster/nodes/unknown", "/api/cluster/nodes/unknown/deployments",
    "/api/cluster/overview", "/api/metrics/snapshot", "/api/metrics/history",
    "/api/metrics/info", "/api/assistant/status",
])
async def test_api_reads_require_key_even_with_anonymous_flag(client, path):
    import app.main as m
    await m.principals.add_with_token("admin", "admin", "test-key")
    assert (await client.get(path)).status_code == 401


async def test_fail_closed_after_last_principal_removed(client, monkeypatch):
    import app.main as m
    monkeypatch.delenv("HG_ALLOW_ANONYMOUS", raising=False)
    await m.principals.add_with_token("admin", "admin", "test-key")
    await m.principals.remove("admin")
    assert (await client.get("/api/auth/whoami")).status_code == 401
    assert (await client.get("/api/health")).status_code == 200


async def test_authenticated_viewer_reads_but_cannot_apply_fixes(client, tmp_path, monkeypatch):
    import app.main as m
    await m.principals.add_with_token("viewer", "viewer", "viewer-key")
    cfg = tmp_path / "haproxy.cfg"
    cfg.write_text("defaults\n    mode http\n")
    monkeypatch.setenv("HG_LOCAL_CONFIG", str(cfg))
    headers = {"X-API-Key": "viewer-key"}
    assert (await client.get("/api/local-config", headers=headers)).json()["content"] == cfg.read_text()
    assert (await client.post("/api/fix/apply", headers=headers,
                              json={"content": cfg.read_text(), "run_validation": False})).status_code == 403


async def test_enrollment_does_not_persist_password(client, session_factory):
    response = await client.post("/api/cluster/nodes", json={
        "name": "edge", "address": "edge.test", "ssh_password": "synthetic-password",
    })
    assert response.status_code == 200
    async with session_factory() as db:
        row = (await db.execute(select(ClusterNodeRow))).scalar_one()
        assert not hasattr(row, "ssh_password")
    assert "synthetic-password" not in response.text


async def test_ssh_bootstrap_quotes_password_and_requires_known_host(client, monkeypatch):
    import app.main as m
    process = AsyncMock()
    process.returncode = 0
    process.communicate.return_value = (b"DEPLOY_OK", b"")
    launch = AsyncMock(return_value=process)
    monkeypatch.setattr(m.asyncio, "create_subprocess_exec", launch)
    monkeypatch.setattr(m.registry, "set_deploy_status", AsyncMock())
    password = "quote' dollar$(printf injected) bang! newline\nend"
    await m._ssh_deploy("test-node", "edge.test", "root", password, "node-token")
    args = launch.call_args.args
    assert "StrictHostKeyChecking=yes" in args
    assert args[-1] == "bash -s"
    assert all(password not in arg for arg in args)
    bootstrap = process.communicate.call_args.kwargs["input"]
    subprocess.run(["bash", "-n"], input=bootstrap, check=True)
    quoted_password = "'" + password.replace("'", "'\"'\"'") + "'"
    assert ("SUDO_PASS=" + quoted_password).encode() in bootstrap


@pytest.mark.parametrize("field,value", [("manage_mode", "$(bad)"), ("ssh_host", "-oProxyCommand=bad"), ("ssh_user", "root;bad")])
async def test_invalid_ssh_inputs_rejected(client, field, value):
    response = await client.post("/api/cluster/nodes", json={"name": "edge", "address": "edge.test", field: value})
    assert response.status_code == 422


async def test_ssh_only_enrollment_uses_host_as_name_and_address(client, monkeypatch, session_factory):
    import app.main as m
    install = AsyncMock()
    monkeypatch.setattr(m, "_ssh_deploy", install)
    response = await client.post("/api/cluster/nodes", json={
        "ssh_host": "192.0.2.20", "ssh_user": "ubuntu", "auto_deploy": True,
    })
    assert response.status_code == 200
    await asyncio.sleep(0)
    node = response.json()["node"]
    assert node["name"] == "192.0.2.20"
    assert node["address"] == "192.0.2.20"
    assert node["ssh_host"] == "192.0.2.20"
    install.assert_awaited_once_with(node["id"], "192.0.2.20", "ubuntu", "", response.json()["token"], "auto")


async def test_ssh_bootstrap_without_password_uses_key_auth(monkeypatch):
    import app.main as m
    process = AsyncMock()
    process.returncode = 0
    process.communicate.return_value = (b"DEPLOY_OK", b"")
    launch = AsyncMock(return_value=process)
    monkeypatch.setattr(m.asyncio, "create_subprocess_exec", launch)
    monkeypatch.setattr(m.registry, "set_deploy_status", AsyncMock())
    await m._ssh_deploy("test-node", "edge.test", "ubuntu", "", "node-token")
    args = launch.call_args.args
    assert args[0] == "ssh"
    assert "sshpass" not in args
    assert "BatchMode=yes" in args
    assert "StrictHostKeyChecking=yes" in args
    bootstrap = process.communicate.call_args.kwargs["input"]
    assert b"sudo -n" in bootstrap
    assert b"SUDO_PASS" not in bootstrap
    subprocess.run(["bash", "-n"], input=bootstrap, check=True)
