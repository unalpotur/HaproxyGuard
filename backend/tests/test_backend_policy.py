from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from app.alerts.backend_health import PolicyInput, effective, pools, update_traffic
from app.alerts.monitor import MonitoringService, stat_observations, Observation
from app.alerts.models import MonitoringSettings, ChannelInput
from app.alerts.channels import ChannelRegistry
from app.cluster.registry import ClusterRegistry
from app.cluster.models import HeartbeatInput


def rows(state="DOWN", count=1):
    return [{"pxname": "shop", "svname": name, "status": status, "hrsp_5xx": str(count)}
            for name, status in [("BACKEND", state), ("a", "DOWN"), ("b", "DOWN")]]


def test_backend_health_groups_and_expiration():
    assert len(stat_observations(rows(), "n", "name")) == 1
    assert pools(rows("UP"))["shop"]["status"] == "degraded"
    assert pools(rows("MAINT"))["shop"]["status"] == "unknown"
    now = datetime.now(timezone.utc)
    rule = SimpleNamespace(mode="maintenance", until=now, muted=True, mute_until=None)
    assert effective(rule, now)["mode"] == "normal"
    assert effective(rule, now)["muted"]
    assert effective(rule, now-timedelta(seconds=1))["mode"] == "maintenance"


def test_counters_only_signal_new_down_traffic():
    def sample(i):
        return {"stat": rows(count=i)}
    assert not update_traffic({}, sample(10), 1, True)
    assert not update_traffic(sample(10), sample(9), 1, True)
    assert not update_traffic(sample(10), sample(11), 1, False)
    assert update_traffic(sample(10), sample(11), 1, True) == {"shop": 1}


async def test_policy_scope_and_notifications(db, session_factory, monkeypatch):
    reg = ClusterRegistry(session_factory)
    monitor = MonitoringService(session_factory)
    a, b = [(await reg.enroll(name, name, {})).node for name in ("a", "b")]
    for n in (a, b):
        await reg.heartbeat(n.id, HeartbeatInput(metrics={"stat": rows()}))
    a = await reg.get(a.id)
    settings = MonitoringSettings(failure_delay_seconds=0)
    now = datetime.now(timezone.utc)
    obs = stat_observations(rows(), a.id, "a") + stat_observations(rows(), b.id, "b")
    await monitor.reconcile(obs, settings, now, set())
    assert (await monitor.status()).active_incidents == 2
    async def set_mode(mode, muted=False):
        await monitor.set_backend_policy(a, PolicyInput(pool="shop", mode=mode, muted=muted), "ops")
    await set_mode("maintenance")
    assert [i.node_id for i in await monitor.incidents()] == [b.id]
    obs.append(Observation("backend_traffic", "shop", True, "Traffic", "active", node_id=a.id))
    await monitor.reconcile(obs, settings, now, set())
    assert (await monitor.status()).active_incidents == 2
    await set_mode("ignored")
    assert (await monitor.status()).active_incidents == 1
    await set_mode("normal", True)
    await ChannelRegistry(session_factory).add(ChannelInput(name="Test", url="https://example.test"))
    await monitor.reconcile(obs, settings, now, set())
    status = await monitor.status()
    assert status.active_incidents == 3 and status.pending_deliveries == 1
    await set_mode("normal")
    await monitor.reconcile(obs, settings, now, set())
    assert (await monitor.status()).pending_deliveries == 3
