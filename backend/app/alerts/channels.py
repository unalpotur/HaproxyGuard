"""DB-backed notification channel registry.

Delivery (HTTP webhook / Slack) is still synchronous urllib — the network call
itself is fast and not on the hot path. Only the registry state (CRUD) is
persisted to the database.
"""
from __future__ import annotations

import asyncio
import json
import os
import smtplib
import ssl
from email.message import EmailMessage
import urllib.error
import urllib.request
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..db import AsyncSessionLocal
from ..orm import AlertChannelRow
from .models import (
    Alert, AlertChannel, ChannelInput, ChannelSendResult, SEVERITY_ORDER,
)

_TIMEOUT = 5.0


def smtp_configured() -> bool:
    return bool(os.environ.get("HG_SMTP_HOST") and os.environ.get("HG_SMTP_FROM"))


def _send_email(channel: AlertChannel, alerts: list[Alert]) -> ChannelSendResult:
    if not smtp_configured():
        return ChannelSendResult(channel_id=channel.id, name=channel.name, ok=False,
                                 sent=0, message="SMTP is not configured")
    mode = os.environ.get("HG_SMTP_TLS", "starttls").lower()
    if mode not in ("starttls", "ssl", "plain"):
        raise ValueError("HG_SMTP_TLS must be starttls, ssl or explicitly plain")
    host = os.environ["HG_SMTP_HOST"]
    sender = os.environ["HG_SMTP_FROM"]
    # Validate envelope and headers even for older channels loaded from the DB.
    ChannelInput(name="SMTP sender", type="email", url=sender)
    recipients = ChannelInput(name=channel.name, type="email", url=channel.url).url.split(", ")
    message = EmailMessage()
    message["From"] = sender
    message["To"] = ", ".join(recipients)
    message["Subject"] = f"HAProxy Guard — {len(alerts)} alert(s)"
    message.set_content("\n\n".join(f"[{a.severity.upper()}] {a.title}\n{a.detail}" for a in alerts))
    port = int(os.environ.get("HG_SMTP_PORT") or ("465" if mode == "ssl" else "587"))
    timeout = max(1, min(60, float(os.environ.get("HG_SMTP_TIMEOUT", "10"))))
    if mode == "ssl":
        client = smtplib.SMTP_SSL(host, port, timeout=timeout, context=ssl.create_default_context())
    else:
        client = smtplib.SMTP(host, port, timeout=timeout)
    with client:
        client.ehlo()
        if mode == "starttls":
            client.starttls(context=ssl.create_default_context())
            client.ehlo()
        username = os.environ.get("HG_SMTP_USERNAME")
        if username:
            client.login(username, os.environ.get("HG_SMTP_PASSWORD", ""))
        refused = client.send_message(message, from_addr=sender, to_addrs=recipients)
        if refused:
            # Partial acceptance cannot be retried without duplicating mail to
            # accepted recipients. Surface it as a terminal configuration issue.
            return ChannelSendResult(channel_id=channel.id, name=channel.name,
                                     ok=False, sent=len(recipients) - len(refused),
                                     message="SMTP partially accepted recipients; check delivery settings")
    return ChannelSendResult(channel_id=channel.id, name=channel.name, ok=True,
                             sent=len(alerts), message="SMTP accepted message")


def _eligible(alerts: list[Alert], min_severity: str) -> list[Alert]:
    cutoff = SEVERITY_ORDER.get(min_severity, 1)
    return [a for a in alerts if SEVERITY_ORDER.get(a.severity, 5) <= cutoff]


def build_payload(channel: AlertChannel, alerts: list[Alert]) -> dict:
    if channel.type == "slack":
        lines = [f"*HAProxy Guard* — {len(alerts)} alert(s)"]
        lines += [f"• [{a.severity}] {a.title}: {a.detail}" for a in alerts]
        return {"text": "\n".join(lines)}
    return {
        "source": "haproxy-guard",
        "count": len(alerts),
        "alerts": [a.model_dump(mode="json") for a in alerts],
    }


def send(channel: AlertChannel, alerts: list[Alert], *, force: bool = False) -> ChannelSendResult:
    eligible = alerts if force else _eligible(alerts, channel.min_severity)
    if not eligible:
        return ChannelSendResult(channel_id=channel.id, name=channel.name,
                                 ok=True, sent=0, message="no alerts at/above min_severity")
    try:
        ChannelInput(name=channel.name, type=channel.type, url=channel.url,
                     min_severity=channel.min_severity)
        if channel.type == "email":
            return _send_email(channel, eligible)
        if channel.type == "telegram":
            token = os.environ.get("HG_TELEGRAM_BOT_TOKEN", "").strip()
            if not token:
                return ChannelSendResult(channel_id=channel.id, name=channel.name, ok=False,
                                         sent=0, message="Telegram bot token is not configured")
            sent = 0
            try:
                for alert in eligible:
                    text = f"[{alert.severity.upper()}] {alert.title}\n{alert.detail}"
                    data = json.dumps({"chat_id": channel.url, "text": text[:4000]}).encode()
                    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage",
                        data=data, headers={"Content-Type": "application/json"})
                    with urllib.request.urlopen(req, timeout=_TIMEOUT) as response:
                        if json.load(response).get("ok") is not True:
                            raise ValueError("Rejected")
                    sent += 1
                return ChannelSendResult(channel_id=channel.id, name=channel.name, ok=True, sent=sent)
            except (OSError, ValueError, AttributeError):
                return ChannelSendResult(channel_id=channel.id, name=channel.name, ok=False,
                                         sent=sent, message="Telegram delivery failed")
        data = json.dumps(build_payload(channel, eligible)).encode()
        req = urllib.request.Request(
            channel.url, data=data, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
            return ChannelSendResult(channel_id=channel.id, name=channel.name,
                                     ok=200 <= resp.status < 300, sent=len(eligible),
                                     message=f"HTTP {resp.status}")
    except (urllib.error.URLError, OSError, ValueError, smtplib.SMTPException) as exc:
        return ChannelSendResult(channel_id=channel.id, name=channel.name,
                                 ok=False, sent=0,
                                 message=(f"{type(exc).__name__}: SMTP delivery failed" if channel.type == "email" else str(exc)))


def _row_to_channel(row: AlertChannelRow) -> AlertChannel:
    return AlertChannel(
        id=row.id, name=row.name, type=row.type,
        url=row.url, min_severity=row.min_severity,
    )


class ChannelRegistry:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession] | None = None) -> None:
        self._sf = session_factory or AsyncSessionLocal

    async def add(self, body: ChannelInput) -> AlertChannel:
        cid = "chan_" + uuid.uuid4().hex[:8]
        async with self._sf() as db:
            row = AlertChannelRow(
                id=cid, name=body.name, type=body.type,
                url=body.url, min_severity=body.min_severity,
            )
            db.add(row)
            await db.commit()
            return _row_to_channel(row)

    async def list(self) -> list[AlertChannel]:
        async with self._sf() as db:
            result = await db.execute(select(AlertChannelRow))
            return [_row_to_channel(r) for r in result.scalars()]

    async def remove(self, channel_id: str) -> bool:
        async with self._sf() as db:
            row = await db.get(AlertChannelRow, channel_id)
            if row is None:
                return False
            await db.delete(row)
            await db.commit()
            return True

    async def dispatch(self, alerts: list[Alert]) -> list[ChannelSendResult]:
        channels = await self.list()
        return list(await asyncio.gather(*(asyncio.to_thread(send, ch, alerts) for ch in channels)))
