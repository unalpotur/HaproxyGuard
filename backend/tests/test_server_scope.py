"""Server-specific reads and diagnosis must not leak control-plane context."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


async def enroll(client, name="edge"):
    response = await client.post("/api/cluster/nodes", json={"name": name, "address": "192.0.2.10"})
    assert response.status_code == 200
    return response.json()


async def heartbeat(client, node, **payload):
    response = await client.post(f"/api/agent/{node['node']['id']}/heartbeat", json=payload,
                                headers={"Authorization": f"Bearer {node['token']}"})
    assert response.status_code == 200
    return response.json()


async def test_assistant_uses_only_selected_node_metrics(client, monkeypatch):
    import app.main as m
    first = await enroll(client, "first")
    second = await enroll(client, "second")
    selected = [{"pxname": "selected", "svname": "app", "status": "UP"}]
    unrelated = [{"pxname": "unrelated", "svname": "other", "status": "DOWN"}]
    await heartbeat(client, first, metrics={"stat": selected})
    await heartbeat(client, second, metrics={"stat": unrelated})
    monkeypatch.setattr(m, "collector", SimpleNamespace(latest={"rows": unrelated}))
    analyze = Mock(return_value=m.ai.AssistantReport())
    monkeypatch.setattr(m.ai, "analyze_deployment", analyze)
    response = await client.post("/api/assistant/analyze", json={
        "content": "defaults\n    mode http\n", "use_llm": False,
        "node_id": first["node"]["id"], "include_metrics": True,
    })
    assert response.status_code == 200
    assert analyze.call_args.kwargs["metrics"] == {"stats": selected}


@pytest.mark.parametrize("include_metrics", [False, True])
async def test_offline_node_never_uses_control_plane_metrics(client, monkeypatch, include_metrics):
    import app.main as m
    node = await enroll(client)
    monkeypatch.setattr(m, "collector", SimpleNamespace(latest={"rows": [{"status": "DOWN"}]}))
    analyze = Mock(return_value=m.ai.AssistantReport())
    monkeypatch.setattr(m.ai, "analyze_deployment", analyze)
    response = await client.post("/api/assistant/analyze", json={
        "content": "defaults\n", "use_llm": False, "node_id": node["node"]["id"],
        "include_metrics": include_metrics,
    })
    assert response.status_code == 200
    assert analyze.call_args.kwargs["metrics"] is None


async def test_manual_diagnosis_can_exclude_runtime_data(client, monkeypatch):
    import app.main as m
    monkeypatch.setattr(m, "collector", SimpleNamespace(latest={"rows": [{"status": "DOWN"}]}))
    analyze = Mock(return_value=m.ai.AssistantReport())
    monkeypatch.setattr(m.ai, "analyze_deployment", analyze)
    assert (await client.post("/api/assistant/analyze", json={
        "content": "defaults\n", "use_llm": False, "include_metrics": False,
    })).status_code == 200
    assert analyze.call_args.kwargs["metrics"] is None


async def test_unknown_diagnosis_target_does_not_fall_back(client):
    response = await client.post("/api/assistant/analyze", json={
        "content": "defaults\n", "use_llm": False, "node_id": "missing",
    })
    assert response.status_code == 404


@pytest.mark.parametrize("read_type", ["config-bundle", "cert-list"])
async def test_reads_do_not_overwrite_pending_actions(client, read_type):
    node = await enroll(client)
    await heartbeat(client, node)
    path = f"/api/cluster/nodes/{node['node']['id']}/action"
    assert (await client.post(path, json={"type": "restart"})).status_code == 200
    response = await client.post(path, json={"type": read_type})
    assert response.status_code == 409
    assert "pending" in response.json()["detail"]
    # The synthetic agent only inspects the response; no real action is executed.
    assert (await heartbeat(client, node))["action"]["type"] == "restart"


@pytest.mark.parametrize("read_type", ["config-bundle", "cert-list"])
async def test_read_requires_connected_agent(client, read_type):
    node = await enroll(client)
    response = await client.post(f"/api/cluster/nodes/{node['node']['id']}/action", json={"type": read_type})
    assert response.status_code == 409
    assert "not online" in response.json()["detail"]


async def test_read_returns_freshness_baseline_and_preserves_other_results(client):
    node = await enroll(client)
    await heartbeat(client, node, last_action={"type": "cert-list", "ok": True, "output": "[]"})
    path = f"/api/cluster/nodes/{node['node']['id']}"
    previous = (await client.get(path)).json()["last_action_result"]["_ts"]
    response = await client.post(path + "/action", json={"type": "config-bundle"})
    assert response.status_code == 200
    assert response.json()["after"] == previous
    # A delayed report of a different action must not cancel the config read.
    pending = await heartbeat(client, node, last_action={"type": "cert-list", "ok": True, "output": "[]"})
    assert pending["action"]["type"] == "config-bundle"
    done = await heartbeat(client, node, last_action={"type": "config-bundle", "ok": True, "output": "test"})
    assert done["action"] is None
    assert done["desired_config"] is None


async def test_cert_list_inventory_is_public_and_survives_legacy_heartbeats(client):
    import json
    node = await enroll(client)
    payload = [{"path": "/cert.pem", "subject_cn": "example.test", "issuer_cn": "Test CA",
                "not_after": "2027-01-01", "not_after_full": "2027-01-01T12:00:00Z",
                "days_remaining": 50, "sans": ["example.test"], "private_key": "must-not-be-cached"}]
    await heartbeat(client, node, last_action={"type": "cert-list", "ok": True, "output": json.dumps(payload)})
    path = f"/api/cluster/nodes/{node['node']['id']}"
    inventory = (await client.get(path)).json()["metrics"]
    assert inventory["certificates"][0]["not_after"] == "2027-01-01T12:00:00Z"
    assert "private_key" not in inventory["certificates"][0]
    stamp = inventory["certificate_inventory_at"]
    # Legacy agents replace their runtime metrics and report unrelated actions.
    await heartbeat(client, node, metrics={"stat": [{"status": "UP"}]},
                    last_action={"type": "config-bundle", "ok": True, "output": "other-result"})
    metrics = (await client.get(path)).json()["metrics"]
    assert metrics["certificates"] == inventory["certificates"]
    assert metrics["certificate_inventory_at"] == stamp
    assert metrics["stat"] == [{"status": "UP"}]


async def test_authoritative_empty_inventory_clears_previous_certificates(client):
    import json
    node = await enroll(client)
    await heartbeat(client, node, last_action={"type": "cert-list", "ok": True,
                    "output": json.dumps([{"path": "/cert.pem", "not_after": "2027-01-01"}])})
    await heartbeat(client, node, metrics={"certificates": [], "certificate_inventory_at": 12345})
    metrics = (await client.get(f"/api/cluster/nodes/{node['node']['id']}")).json()["metrics"]
    assert metrics["certificates"] == []
    assert metrics["certificate_inventory_at"] == 12345


@pytest.mark.parametrize("result", [
    {"type": "cert-list", "ok": False, "error": "Cannot read certificate directory"},
    {"type": "cert-list", "ok": True, "output": "invalid-json"},
])
async def test_failed_certificate_reads_keep_last_inventory_and_timestamp(client, result):
    node = await enroll(client)
    inventory = [{"path": "/cert.pem", "not_after": "2027-01-01"}]
    await heartbeat(client, node, metrics={"certificates": inventory, "certificate_inventory_at": 12345})
    await heartbeat(client, node, last_action=result)
    metrics = (await client.get(f"/api/cluster/nodes/{node['node']['id']}")).json()["metrics"]
    assert metrics["certificates"] == inventory
    assert metrics["certificate_inventory_at"] == 12345
    assert metrics["certificate_inventory_error"]
