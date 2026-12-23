from datetime import datetime, timezone, timedelta
import time

import pytest
from app.cluster import plans, reports, operations, ClusterRegistry, config_hash
from app.cluster.models import HeartbeatInput
from app.orm import AvailabilityRow, PrincipalRow, ClusterNodeRow, RolloutRow

CFG = "defaults\n    mode http\n    timeout connect 5s\n"


@pytest.mark.parametrize("case", ["pass", "rejected", "drift", "permission", "expired"])
async def test_rollout(case, db, session_factory):
    reg = ClusterRegistry(session_factory)
    ids = [(await reg.enroll(str(i), "192.0.2." + str(i), {})).node.id for i in (1, 2)]
    async def beat(i, digest="old", **fields):
        return await reg.heartbeat(ids[i], HeartbeatInput(service_status="running",
            metrics={"target_validation": True}, config_hash=digest, **fields))
    await beat(0)
    await beat(1)
    async with session_factory() as db:
        db.add(PrincipalRow(name="ops", role="operator"))
        plan = await plans.schedule(db, plans.Plan(ids=ids, content=CFG, due=int(time.time())+300, pause=0), "ops")
    await plans.tick(session_factory)
    assert not (await reg.deployments(ids[0]))
    async with session_factory() as db:
        row = await db.get(RolloutRow, plan["id"])
        row.due = int(time.time()) - (301 if case == "expired" else 1)
        if case == "permission":
            (await db.get(PrincipalRow, "ops")).role = "viewer"
        await db.commit()
    await plans.tick(session_factory)
    if case not in ("permission", "expired"):
        assert len(await reg.deployments(ids[0])) == 1
        assert not (await reg.deployments(ids[1]))
        if case == "rejected":
            await beat(0, deployment_failure=dict(version=1, message="invalid"))
        else:
            await beat(0, config_hash(CFG), config_version=1)
        if case == "drift":
            await beat(1, "new")
        await plans.tick(session_factory)
        await plans.tick(session_factory)
        if case == "pass":
            assert len(await reg.deployments(ids[1])) == 1
            await beat(1, config_hash(CFG), config_version=1)
            await plans.tick(session_factory)
    if case != "pass":
        assert not await reg.deployments(ids[1])
    async with session_factory() as db:
        row = await db.get(RolloutRow, plan["id"])
        assert row.status == ("completed" if case == "pass" else "halted")
        assert not row.content and not row.files


async def test_coverage(db, session_factory):
    reg = ClusterRegistry(session_factory)
    node = (await reg.enroll("test", "192.0.2.5", {})).node.id
    async with session_factory() as db:
        row = await db.get(ClusterNodeRow, node)
        row.enrolled_at = datetime.now(timezone.utc) - timedelta(hours=3)
        minute = int(time.time() // 60)
        for i in range(1, 4):
            db.add(AvailabilityRow(node_id=node, minute=minute-i, running=i != 2))
        await db.commit()
        summary = (await reports.report(db, 1, 99))["rows"][0]
        assert summary["missing"] == 57 and summary["verdict"] == "partial"
        assert summary["availability"] == pytest.approx(200/3)


async def test_permissions_and_cancel(client, monkeypatch, tmp_path):
    from app import main
    monkeypatch.setattr(operations, "SPOOL", tmp_path)
    await main.principals.add_with_token("owner", "admin", "test-owner")
    await main.principals.add_with_token("read", "viewer", "test-read")
    client.headers["X-API-Key"] = "test-owner"
    target = (await client.post("/api/cluster/nodes", json={"address":"192.0.2.1"})).json()["node"]["id"]
    path = "/api/operations/"
    body = {"ids":[target], "due":0, "content":CFG}
    assert (await client.post(path+"plans", json={**body, "ids":[]})).status_code == 422
    plan = (await client.post(path+"plans", json=body)).json()
    assert "content" not in plan
    assert (await client.delete(path+"plans/"+plan["id"])).json()["status"] == "cancelled"
    assert "+b" in (await client.post(path+"compare", json=dict(left="a", right="b"))).json()["diff"]
    client.headers["X-API-Key"] = "test-read"
    assert (await client.post(path+"plans", json=body)).status_code == 403
    assert (await client.post(path+"maintenance", json={"action":"refresh"})).status_code == 403
    assert (await client.get(path+"report")).status_code == 200
