from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError
from sqlalchemy import select

import app.alerts.channels as channel_module
import app.alerts.monitor as module
from app.alerts.channels import ChannelRegistry, send
from app.alerts.models import (Alert, AlertChannel, ChannelInput, ChannelSendResult,
                              MonitoringSettings, SilenceInput)
from app.alerts.monitor import MonitoringService, Observation, node_observations
from app.orm import IncidentRow

T = datetime(2026, 1, 1, tzinfo=timezone.utc)


async def service(session_factory, monkeypatch, **options):
    service = MonitoringService(session_factory)
    await service.configure(MonitoringSettings(enabled=True, read_local_certs=False,
        failure_delay_seconds=options.pop("failure_delay_seconds", 0),
        recovery_delay_seconds=options.pop("recovery_delay_seconds", 0),
        repeat_interval_seconds=options.pop("repeat_interval_seconds", 60), **options))
    calls = []

    def sender(channel, alerts, **kwargs):
        calls.append((channel.id, alerts[0].title))
        return ChannelSendResult(channel_id=channel.id, name=channel.name, ok=True, sent=1)

    monkeypatch.setattr(module, "send", sender)
    registry = ChannelRegistry(session_factory)
    channel = await registry.add(ChannelInput(name="Ops", type="webhook", url="https://ops.test/hook"))
    return service, calls, channel


def down(active=True, tier=""):
    return Observation("backend_server", "api/server-1", active, "Backend server DOWN",
                       "Server is DOWN" if active else "Server is UP", node_id="node-1", tier=tier)


async def test_firing_dedup_recovery_and_reoccurrence(db, session_factory, monkeypatch):
    monitor, calls, channel = await service(session_factory, monkeypatch)
    await monitor.tick(now=T, observations=[down()])
    await monitor.tick(now=T + timedelta(seconds=20), observations=[down()])
    assert len(calls) == 1
    await monitor.tick(now=T + timedelta(seconds=21), observations=[down(False)])
    assert calls[-1][1].startswith("[RESOLVED]")
    assert (await monitor.incidents())[0].status == "resolved"
    await monitor.tick(now=T + timedelta(seconds=22), observations=[down()])
    assert len(calls) == 3
    assert (await monitor.incidents())[0].status == "firing"


async def test_debounce_and_unknown_never_recovers(db, session_factory, monkeypatch):
    monitor, calls, _ = await service(session_factory, monkeypatch,
                                     failure_delay_seconds=30, recovery_delay_seconds=10)
    await monitor.tick(now=T, observations=[down()])
    await monitor.tick(now=T + timedelta(seconds=29), observations=[down()])
    assert not calls
    await monitor.tick(now=T + timedelta(seconds=30), observations=[down()])
    assert len(calls) == 1
    await monitor.tick(now=T + timedelta(seconds=31), observations=[down(False)])
    await monitor.tick(now=T + timedelta(seconds=100), observations=[])
    assert (await monitor.incidents())[0].status == "firing"
    # A fresh healthy observation after a telemetry gap restarts recovery delay.
    await monitor.tick(now=T + timedelta(seconds=101), observations=[down(False)])
    assert len(calls) == 1
    await monitor.tick(now=T + timedelta(seconds=111), observations=[down(False)])
    assert len(calls) == 2


async def test_channel_retry_does_not_resend_successful_destination(db, session_factory, monkeypatch):
    monitor, calls, first = await service(session_factory, monkeypatch)
    second = await ChannelRegistry(session_factory).add(ChannelInput(name="Second", url="https://second.test/notify"))
    attempts = {}

    def sender(channel, alerts, **kwargs):
        attempts[channel.id] = attempts.get(channel.id, 0) + 1
        ok = channel.id != second.id or attempts[channel.id] > 1
        return ChannelSendResult(channel_id=channel.id, name=channel.name, ok=ok,
                                 sent=int(ok), message="transient failure" if not ok else "ok")

    monkeypatch.setattr(module, "send", sender)
    await monitor.tick(now=T, observations=[down()])
    assert attempts == {first.id: 1, second.id: 1}
    # A new service instance (process restart) resumes persisted pending work.
    restarted = MonitoringService(session_factory)
    await restarted.tick(now=T + timedelta(seconds=31), observations=[down()])
    assert attempts == {first.id: 1, second.id: 2}
    assert all(row.status == "sent" for row in await monitor.deliveries())


async def test_cooldown_reminders_ack_and_expired_silence(db, session_factory, monkeypatch):
    monitor, calls, _ = await service(session_factory, monkeypatch)
    silence = await monitor.silence(SilenceInput(name="Maintenance", kind="backend_server",
        starts_at=T - timedelta(seconds=1), ends_at=T + timedelta(seconds=30)), "ops")
    await monitor.tick(now=T, observations=[down()])
    assert not calls
    await monitor.tick(now=T + timedelta(seconds=31), observations=[down()])
    assert len(calls) == 1
    await monitor.tick(now=T + timedelta(seconds=60), observations=[down()])
    assert len(calls) == 1
    incident = (await monitor.incidents())[0]
    await monitor.acknowledge(incident.id, True, "ops")
    await monitor.tick(now=T + timedelta(seconds=95), observations=[down()])
    assert len(calls) == 1
    await monitor.acknowledge(incident.id, False, "ops")
    await monitor.tick(now=T + timedelta(seconds=96), observations=[down()])
    assert len(calls) == 2
    await monitor.remove_silence(silence.id)


async def test_offline_node_inhibits_member_notifications(db, session_factory, monkeypatch):
    monitor, calls, _ = await service(session_factory, monkeypatch)
    node = Observation("node_offline", "node-1", True, "Node offline", "Heartbeat stale", node_id="node-1")
    await monitor.tick(now=T, observations=[down(), node], offline={"node-1"})
    assert len(calls) == 1
    assert "Node offline" in calls[0][1]
    # No member recovery inferred from an empty node snapshot.
    await monitor.tick(now=T + timedelta(seconds=5), observations=[], offline={"node-1"})
    assert len(await monitor.incidents("firing")) == 2


async def test_certificate_thresholds_notify_each_crossing_once(db, session_factory, monkeypatch):
    monitor, calls, _ = await service(session_factory, monkeypatch)
    for i, tier in enumerate(("30", "30", "14", "7", "1", "expired")):
        observation = Observation("certificate_expiry", "/etc/haproxy/site.pem", True,
                                  "Certificate expires", "Remaining time", tier=tier)
        await monitor.tick(now=T + timedelta(seconds=i * 5), observations=[observation])
    assert len(calls) == 5
    assert len(await monitor.incidents()) == 1


async def test_stronger_certificate_tier_reopens_acknowledgment(db, session_factory, monkeypatch):
    monitor, calls, _ = await service(session_factory, monkeypatch)
    first = Observation("certificate_expiry", "/etc/site.pem", True, "Expiry", "30 days", tier="30")
    await monitor.tick(now=T, observations=[first])
    incident = (await monitor.incidents())[0]
    await monitor.acknowledge(incident.id, True, "ops")
    await monitor.tick(now=T + timedelta(seconds=5), observations=[first])
    assert len(calls) == 1
    urgent = Observation("certificate_expiry", "/etc/site.pem", True, "Expiry", "14 days", tier="14")
    await monitor.tick(now=T + timedelta(seconds=10), observations=[urgent])
    assert len(calls) == 2
    assert not (await monitor.incidents())[0].acknowledged


def test_remote_missing_or_stale_inventory_is_not_certificate_recovery():
    settings = MonitoringSettings()
    node = SimpleNamespace(id="node-1", name="edge", address="edge", status="online",
                           metrics={"certificates": [{"path": "/etc/cert.pem", "days_remaining": 1}]})
    observations, _ = node_observations([node], settings, T)
    assert not any(o.kind == "certificate_expiry" for o in observations)
    node.metrics["certificate_inventory_at"] = T.timestamp() - 1000
    observations, _ = node_observations([node], settings, T)
    assert any(o.kind == "certificate_inventory" and o.active for o in observations)
    assert not any(o.kind == "certificate_expiry" for o in observations)
    node.metrics["certificate_inventory_at"] = T.timestamp()
    observations, _ = node_observations([node], settings, T)
    assert any(o.kind == "certificate_expiry" and o.active for o in observations)


def test_stale_remote_stats_are_unknown_not_backend_recovery():
    settings = MonitoringSettings(poll_interval_seconds=30)
    node = SimpleNamespace(id="node-1", name="edge", address="edge", status="online",
        metrics={"ts": T.timestamp() - 1000,
                 "stat": [{"pxname": "api", "svname": "server-1", "status": "UP"}]})
    observations, _ = node_observations([node], settings, T)
    assert not any(o.kind == "backend_server" for o in observations)
    node.metrics["ts"] = T.timestamp()
    observations, _ = node_observations([node], settings, T)
    assert any(o.kind == "backend_server" and not o.active for o in observations)
    # Older agents are still accepted when they do not supply a stats timestamp.
    node.metrics.pop("ts")
    observations, _ = node_observations([node], settings, T)
    assert any(o.kind == "backend_server" for o in observations)


async def test_recovery_ignores_changed_channel_severity_filter(db, session_factory, monkeypatch):
    monitor, calls, channel = await service(session_factory, monkeypatch)
    await monitor.tick(now=T, observations=[down()])
    from app.orm import AlertChannelRow
    async with session_factory() as session:
        row = await session.get(AlertChannelRow, channel.id)
        row.min_severity = "critical"
        await session.commit()
    await monitor.tick(now=T + timedelta(seconds=1), observations=[down(False)])
    assert len(calls) == 2
    assert calls[-1][1].startswith("[RESOLVED]")


def test_channel_validation_and_silence_validation():
    with pytest.raises(ValidationError):
        ChannelInput(name="bad", type="email", url="ops@test.test\nBcc: attacker@test.test")
    with pytest.raises(ValidationError):
        ChannelInput(name="bad", type="webhook", url="file:///etc/passwd")
    with pytest.raises(ValidationError):
        ChannelInput(name="bad", type="unknown", url="https://test.test")
    with pytest.raises(ValidationError):
        SilenceInput(name="bad", starts_at=T, ends_at=T - timedelta(seconds=1))


def test_smtp_default_is_verified_starttls_before_login(monkeypatch):
    for key, value in {"HG_SMTP_HOST": "smtp.test", "HG_SMTP_FROM": "guard@test.test",
                       "HG_SMTP_USERNAME": "guard", "HG_SMTP_PASSWORD": "secret"}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("HG_SMTP_TLS", raising=False)
    client = MagicMock()
    client.send_message.return_value = {}
    factory = MagicMock(return_value=client)
    monkeypatch.setattr(channel_module.smtplib, "SMTP", factory)
    channel = AlertChannel(id="mail", name="Email", type="email", url="ops@test.test")
    alert = Alert(severity="high", source="tls", title="Expiry", detail="7 days")
    result = send(channel, [alert])
    assert result.ok
    assert factory.call_args.args[:2] == ("smtp.test", 587)
    assert client.starttls.call_args.kwargs["context"].verify_mode == channel_module.ssl.CERT_REQUIRED
    methods = [call[0] for call in client.method_calls]
    assert methods.index("starttls") < methods.index("login") < methods.index("send_message")
    sent = client.send_message.call_args.args[0]
    assert sent["To"] == "ops@test.test"
    assert "7 days" in sent.get_content()


def test_smtp_ssl_and_failure_does_not_expose_password(monkeypatch):
    monkeypatch.setenv("HG_SMTP_HOST", "smtp.test")
    monkeypatch.setenv("HG_SMTP_FROM", "guard@test.test")
    monkeypatch.setenv("HG_SMTP_TLS", "ssl")
    client = MagicMock()
    client.send_message.side_effect = channel_module.smtplib.SMTPAuthenticationError(535, b"secret-password")
    factory = MagicMock(return_value=client)
    monkeypatch.setattr(channel_module.smtplib, "SMTP_SSL", factory)
    channel = AlertChannel(id="mail", name="Email", type="email", url="ops@test.test")
    result = send(channel, [Alert(severity="high", source="tls", title="Expiry", detail="1 day")])
    assert not result.ok
    assert "secret-password" not in result.message
    assert factory.call_args.args[:2] == ("smtp.test", 465)
    client.starttls.assert_not_called()


async def test_monitoring_api_roles_and_settings(db, client, session_factory, monkeypatch):
    import app.main as main
    monkeypatch.setattr(main.monitor, "_sf", session_factory)
    admin = await main.principals.add_with_token("monitor-admin", "admin", "admin-key")
    await main.principals.add_with_token("monitor-viewer", "viewer", "viewer-key")
    viewer = {"X-API-Key": "viewer-key"}
    headers = {"X-API-Key": "admin-key"}
    assert (await client.get("/api/monitoring/status")).status_code == 401
    assert (await client.get("/api/monitoring/settings", headers=viewer)).status_code == 200
    body = MonitoringSettings(enabled=True, read_local_certs=False).model_dump()
    assert (await client.put("/api/monitoring/settings", headers=viewer, json=body)).status_code == 403
    response = await client.put("/api/monitoring/settings", headers=headers, json=body)
    assert response.status_code == 200
    assert response.json()["enabled"] is True
    assert (await client.get("/api/monitoring/incidents?status=invalid", headers=viewer)).status_code == 422
    assert (await client.post("/api/alerts/channels", headers=viewer,
                             json={"name": "Ops", "type": "email", "url": "ops@test.test"})).status_code == 403


async def test_deployment_notification_and_recovery(db, session_factory, monkeypatch):
    monitor, calls, _ = await service(session_factory, monkeypatch)
    dep = SimpleNamespace(status="failed", version=8, message="rolled back and verified: failed probe")
    node = SimpleNamespace(name="lab", address="localhost", id="node-1", status="online",
                           metrics={}, latest_deployment=dep)
    def observations():
        return node_observations([node], MonitoringSettings(), T)[0]
    await monitor.tick(now=T, observations=observations())
    await monitor.tick(now=T + timedelta(seconds=10), observations=observations())
    assert len(calls) == 1 and "rolled back" in calls[0][1]
    dep.status = "applied"
    dep.version = 9
    await monitor.tick(now=T + timedelta(seconds=20), observations=observations())
    assert len(calls) == 2
