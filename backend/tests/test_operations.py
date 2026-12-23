from unittest.mock import MagicMock
import json

from app.cluster.registry import ClusterRegistry
from app.cluster.models import HeartbeatInput
from app.alerts import channels
from app.alerts.models import Alert, AlertChannel


async def test_traffic_peaks_and_separation(db, session_factory):
    reg = ClusterRegistry(session_factory)
    a = (await reg.enroll("one", "one", {})).node.id
    b = (await reg.enroll("two", "two", {})).node.id
    for rate in (7, 0):
        await reg.heartbeat(a, HeartbeatInput(metrics={"stat": [
            {"svname": "FRONTEND", "req_rate": str(rate), "scur": "0"},
            {"svname": "FRONTEND", "req_rate": "2", "scur": "3"},
            {"svname": "BACKEND", "req_rate": "100", "scur": "100"}]}))
    for hours in (1, 24, 168):
        data = await reg.history(a, hours)
        assert data[0]["requests"] == 9 and data[0]["sessions"] == 3
        assert not await reg.history(b, hours)


def test_telegram_delivery_and_secret_redaction(monkeypatch):
    channel = AlertChannel(id="test", name="Ops", type="telegram", url="-12345")
    alerts = [Alert(severity="high", source="cluster", title="offline", detail="lab")]
    monkeypatch.setenv("HG_TELEGRAM_BOT_TOKEN", "mock-token")
    request = MagicMock()
    monkeypatch.setattr(channels.urllib.request, "urlopen", request)
    request.return_value.__enter__.return_value.read.return_value = b'{"ok":true}'
    assert channels.send(channel, alerts).ok
    assert json.loads(request.call_args.args[0].data)["chat_id"] == "-12345"
    request.side_effect = OSError("mock-token")
    result = channels.send(channel, alerts)
    assert not result.ok and "mock-token" not in result.message
