import base64
import hashlib
import time

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.twofactor.totp import TOTP
from app import panel_mfa


async def test_admin_roles(client):
    import app.main as main
    await main.principals.add_with_token("admin", "admin", "owner")
    path = "/api/auth/principals"
    client.headers["X-API-Key"] = "owner"
    user = dict(name="test.viewer", role="viewer")
    result = await client.post(path, json=user)
    assert result.status_code == 200
    token = result.json()["token"]
    assert (await client.post(path, json=user)).status_code == 400
    assert (await client.delete(path + "/admin")).status_code == 409
    assert (await client.get(path, headers={"X-API-Key": token})).status_code == 403
    assert (await client.patch(path + "/test.viewer", json={**user, "role": "operator"})).status_code == 200
    assert (await client.get("/api/auth/whoami", headers={"X-API-Key": token})).json()["role"] == "operator"
    assert (await client.delete(path + "/test.viewer")).status_code == 200
    assert (await client.get("/api/auth/whoami", headers={"X-API-Key": token})).status_code == 401


async def test_panel_mfa(client, monkeypatch, tmp_path):
    import app.main as main
    from app import panel_session
    await main.principals.add_with_token("admin", "admin", "owner")
    password = "fixture-only"
    salt = b"0123456789abcdef"
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600000)
    monkeypatch.setenv("HG_PANEL_PASSWORD_HASH", salt.hex() + ":" + digest.hex())
    monkeypatch.setenv("HG_PANEL_PROXY", "test-gateway")
    monkeypatch.setenv("HG_PANEL_ORIGIN", "https://test.local")
    monkeypatch.setenv("HG_ADMIN_KEY", "owner")
    monkeypatch.setenv("HG_PANEL_MFA_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(panel_mfa, "STATE", tmp_path / "state")
    monkeypatch.setattr(panel_session, "_sessions", {})
    client.base_url = "https://test.local"
    assert (await client.get("/api/session")).status_code == 403
    client.headers.update({"X-HG-Proxy": "test-gateway", "Origin": "https://test.local"})
    auth = dict(username="admin", password=password)
    assert (await client.post("/api/session", json=auth)).status_code == 200
    url = "/api/session/mfa"
    response = await client.post(url, json=dict(action="begin", password=password))
    key = response.json()["key"]
    otp = TOTP(base64.b32decode(key), 6, hashes.SHA1(), 30).generate(time.time()).decode()
    body = dict(action="confirm", password=password)
    assert (await client.post(url, json={**body, "code": "bad"})).status_code == 401
    result = await client.post(url, json={**body, "code": otp})
    recovery = result.json()["recovery"]
    assert len(recovery) == 8 and key.encode() not in panel_mfa.STATE.read_bytes()
    assert (await client.delete("/api/session")).status_code == 200
    for code in ["", otp]:
        assert (await client.post("/api/session", json={**auth, "code": code})).status_code == 401
    assert (await client.post("/api/session", json={**auth, "code": recovery[0]})).status_code == 200
    assert (await client.post("/api/session", json={**auth, "code": recovery[0]})).status_code == 401
    assert (await client.post(url, json=dict(action="disable", password=password, code=recovery[1]))).status_code == 200
    assert not panel_mfa.enabled()
