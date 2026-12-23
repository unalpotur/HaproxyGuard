"""Optional single-operator panel login. Sessions are local to one API worker."""
import asyncio
from . import panel_mfa
import hashlib
import hmac
import os
import secrets
import time

from fastapi import HTTPException, Request, Response
from pydantic import BaseModel, Field
from starlette.requests import HTTPConnection

COOKIE = "__Host-hg_session"
TTL = 8 * 3600
_sessions: dict[str, float] = {}


class Login(BaseModel):
    code: str = Field(default="", max_length=64)
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=512)


def enabled():
    return bool(os.getenv("HG_PANEL_ORIGIN", "").startswith("https://")
                and os.getenv("HG_PANEL_PASSWORD_HASH") and os.getenv("HG_ADMIN_KEY"))


def check_proxy(connection: HTTPConnection):
    expected = os.getenv("HG_PANEL_PROXY")
    if expected and not hmac.compare_digest(connection.headers.get("x-hg-proxy", "").encode(), expected.encode()):
        raise HTTPException(403, "Use the approved HTTPS gateway")


def check_origin(connection: HTTPConnection):
    check_proxy(connection)
    origin = connection.headers.get("origin")
    if origin != os.getenv("HG_PANEL_ORIGIN"):
        raise HTTPException(403, "Use the configured HTTPS panel")


def active(connection: HTTPConnection) -> bool:
    token = connection.cookies.get(COOKIE, "")
    if not enabled() or _sessions.get(token, 0) <= time.monotonic():
        return False
    check_proxy(connection)
    if connection.scope["type"] == "websocket" or connection.scope.get("method") not in ("GET", "HEAD"):
        check_origin(connection)
    return True


async def login(request: Request, response: Response, body: Login):
    if not enabled():
        raise HTTPException(404)
    check_origin(request)
    if not await password_ok(body.password) or body.username != os.getenv("HG_PANEL_USER", "admin") or not panel_mfa.consume(body.code):
        raise HTTPException(401, "Invalid username or password")
    now = time.monotonic()
    for key, expiry in list(_sessions.items()):
        if expiry <= now:
            _sessions.pop(key, None)
    _sessions.pop(request.cookies.get(COOKIE, ""), None)
    token = secrets.token_urlsafe(32)
    _sessions[token] = now + TTL
    response.set_cookie(COOKIE, token, max_age=TTL, secure=True, httponly=True, samesite="strict", path="/")
    return {"authenticated": True}


def logout(request: Request, response: Response):
    check_origin(request)
    _sessions.pop(request.cookies.get(COOKIE, ""), None)
    response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="strict", path="/")
    return {"authenticated": False}


async def password_ok(password):
    salt, expected = os.environ["HG_PANEL_PASSWORD_HASH"].split(":")
    digest = await asyncio.to_thread(hashlib.pbkdf2_hmac, "sha256", password.encode(),
                                     bytes.fromhex(salt), 600000)
    return hmac.compare_digest(expected, digest.hex())


async def manage_mfa(request, body):
    if not active(request) or not await password_ok(body.password) or not active(request):
        raise HTTPException(401, "Panel authentication required")
    session = request.cookies[COOKIE]
    result = panel_mfa.change(session, body)
    if body.action != "begin":
        for token in list(_sessions):
            if token != session:
                _sessions.pop(token, None)
    return result
