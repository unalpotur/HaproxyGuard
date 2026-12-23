import base64
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from app.cluster import updates

URL = "/api/cluster/agent-updates"


def test_release_and_agent_reject_tampering(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("updater", Path(__file__).resolve().parents[2] / "scripts/haproxy_guard_agent.py")
    agent = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(agent)
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    pub = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    monkeypatch.setattr(agent, "UPDATE_KEY", tmp_path / "release.pem")
    agent.UPDATE_KEY.write_bytes(pub)
    data = b'AGENT_VERSION = os.environ.get("AGENT_VERSION", "99.0.0")'
    sig = key.sign(data, padding.PKCS1v15(), hashes.SHA256())
    item = dict(data=base64.b64encode(data).decode(), signature=base64.b64encode(sig).decode())
    pkg = updates.verify(json.dumps(item), pub)
    assert agent.verify_agent(pkg, tmp_path).read_bytes() == data
    monkeypatch.setattr(agent, "AGENT_VERSION", "99.0.0")
    with pytest.raises(ValueError):
        agent.verify_agent(pkg, tmp_path)
    data += b"\n# changed"
    item.update(data=base64.b64encode(data).decode())
    with pytest.raises(InvalidSignature):
        updates.verify(json.dumps(item), pub)
    with pytest.raises(subprocess.CalledProcessError):
        agent.verify_agent({**pkg, **item, "digest": hashlib.sha256(data).hexdigest()}, tmp_path)


async def test_panel_updates(client, monkeypatch, session_factory):
    import app.main as m
    monkeypatch.setattr(m, "AsyncSessionLocal", session_factory)
    monkeypatch.setattr(updates, "release", lambda: dict(version="3.0.0", pin="abc", digest="new", data="signed"))
    assert (await client.post(URL, json={"ids": ["test"]})).status_code == 403
    await m.principals.add_with_token("admin", "admin", "test-key")
    await m.principals.add_with_token("ops", "operator", "ops-key")
    client.headers["X-API-Key"] = "ops-key"
    assert (await client.post(URL, json={"ids": ["test"]})).status_code == 403
    client.headers["X-API-Key"] = "test-key"
    ids, tokens = [], {}
    for ip in ("192.0.2.20", "192.0.2.21", "192.0.2.22"):
        result = (await client.post("/api/cluster/nodes", json={"address": ip})).json()
        ids.append(result["node"]["id"])
        tokens[ids[-1]] = result["token"]

    async def beat(i, version="2.8.0", **report):
        response = await client.post("/api/agent/" + ids[i] + "/heartbeat",
            headers={"Authorization": "Bearer " + tokens[ids[i]]},
            json=dict(agent_version=version, service_status="running",
                      metrics=dict(update_pin="abc", update_result=report)))
        return response.json()

    for i in range(3):
        await beat(i)
    body = dict(ids=ids[:2], digest="new")
    assert (await client.post(URL, json={**body, "digest": "old"})).status_code == 409
    assert (await client.post(URL, json=body)).status_code == 200
    assert (await client.post(URL, json=body)).status_code == 409
    assert not (await beat(2))["agent_update"]
    for i in (0, 1):
        job = (await beat(i))["agent_update"]["id"]
        assert not (await beat(i))["agent_update"]
        assert (await beat(i, "3.0.0", id=job, status="verifying"))["update_ack"] == job
        await beat(i, "3.0.0", id=job, status="success")
    auto = dict(ids=[ids[2]], automatic=True, digest="new")
    assert (await client.post(URL, json=auto)).status_code == 200
    job = (await beat(2))["agent_update"]["id"]
    assert not (await beat(2, id=job, status="rolled_back"))["agent_update"]
    assert not (await beat(2))["agent_update"]
    assert (await client.post(URL, json={**auto, "automatic": False})).status_code == 200
    states = {a["id"]: a for a in (await client.get(URL)).json()["agents"]}
    assert not states[ids[2]]["automatic"]
    assert [states[i]["history"][0]["status"] for i in ids] == ["success", "success", "rolled_back"]
