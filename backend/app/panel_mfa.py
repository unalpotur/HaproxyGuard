"""Single-worker HTTPS panel MFA. The encryption key stays outside the state volume."""
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import time

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.twofactor import InvalidToken
from cryptography.hazmat.primitives.twofactor.totp import TOTP
from fastapi import HTTPException
from pydantic import BaseModel, Field
from typing import Literal

STATE = Path("/var/lib/hg-panel/auth.enc")
_pending = {}


class Change(BaseModel):
    action: Literal["begin", "confirm", "disable"]
    password: str = Field(min_length=1, max_length=512)
    code: str = Field(default="", max_length=64)


def configured():
    return bool(os.getenv("HG_PANEL_MFA_KEY")) and STATE.parent.is_dir()


def enabled():
    return STATE.is_file()


def save(data):
    tmp = STATE.with_suffix(".tmp")
    tmp.write_bytes(Fernet(os.environ["HG_PANEL_MFA_KEY"]).encrypt(json.dumps(data).encode()))
    tmp.chmod(0o600)
    os.replace(tmp, STATE)


def check(data, code):
    counter = int(time.time()) // 30
    if len(code) == 6 and code.isascii() and code.isdigit():
        totp = TOTP(base64.b32decode(data["key"]), 6, hashes.SHA1(), 30)
        for step in (counter, counter - 1, counter + 1):
            if step <= data.get("last", -1):
                continue
            try:
                totp.verify(code.encode(), step * 30)
                data["last"] = step
                return True
            except InvalidToken:
                pass
    digest = hashlib.sha256(code.encode()).hexdigest()
    for item in data.get("recovery", []):
        if hmac.compare_digest(digest, item):
            data["recovery"].remove(item)
            return True
    return False


def consume(code):
    if not enabled():
        return True
    data = json.loads(Fernet(os.environ["HG_PANEL_MFA_KEY"]).decrypt(STATE.read_bytes()))
    if not check(data, code.strip()):
        return False
    save(data)
    return True


def change(session, body):
    if not configured():
        raise HTTPException(409, "Configure panel security first")
    if body.action == "disable":
        if not enabled() or not consume(body.code):
            raise HTTPException(401, "Invalid code")
        STATE.unlink()
        _pending.clear()
        return {"enabled": False}
    if enabled():
        raise HTTPException(409, "Already enabled")
    if body.action == "begin":
        key = base64.b32encode(secrets.token_bytes(20)).decode()
        _pending.clear()
        _pending[session] = (key, time.monotonic() + 300)
        return {"key": key}
    key, until = _pending.get(session, (None, 0))
    if time.monotonic() >= until:
        raise HTTPException(409, "Start setup again")
    data = {"key": key}
    if not check(data, body.code.strip()):
        raise HTTPException(401, "Invalid code")
    recovery = [secrets.token_hex(10) for _ in range(8)]
    data["recovery"] = [hashlib.sha256(value.encode()).hexdigest() for value in recovery]
    save(data)
    _pending.clear()
    return {"enabled": True, "recovery": recovery}
