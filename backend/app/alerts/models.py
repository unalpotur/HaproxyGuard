"""Models for the Alerting subsystem (Phase 9.5)."""
from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Literal
from urllib.parse import urlsplit
from pydantic import BaseModel, Field, model_validator

SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}


class Alert(BaseModel):
    severity: str  # critical | high | medium | low | info
    source: str    # config | tls | logs | cluster
    title: str
    detail: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class Thresholds(BaseModel):
    error_rate: float = 0.05        # alert when log error rate ≥ this
    cert_expiry_days: int = 30      # alert when a readable cert expires within N days
    alert_on_drift: bool = True     # cluster config drift
    alert_on_offline: bool = True   # any offline node


class EvaluateInput(BaseModel):
    content: str
    logs: str | None = None
    read_certs: bool = False
    thresholds: Thresholds = Field(default_factory=Thresholds)
    include_cluster: bool = True


class AlertChannel(BaseModel):
    id: str
    name: str
    type: str           # webhook | slack
    url: str
    min_severity: str = "high"


class ChannelInput(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    type: Literal["webhook", "slack", "email", "telegram"] = "webhook"
    url: str = Field(min_length=1, max_length=4096)
    min_severity: Literal["critical", "high", "medium", "low", "info"] = "high"

    @model_validator(mode="after")
    def validate_destination(self):
        self.name = self.name.strip()
        self.url = self.url.strip()
        if not self.name or any(c in self.url for c in "\r\n"):
            raise ValueError("a channel name and a single-line destination are required")
        if self.type == "telegram":
            if not re.fullmatch(r"-?[0-9]{1,20}|@[A-Za-z0-9_]{5,32}", self.url):
                raise ValueError("Use a Telegram chat ID or @channel")
        elif self.type == "email":
            recipients = [s.strip() for s in self.url.split(",")]
            if len(recipients) > 50 or not all(re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?", s) for s in recipients):
                raise ValueError("email destination must contain valid comma-separated addresses")
            self.url = ", ".join(recipients)
        else:
            parsed = urlsplit(self.url)
            if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError("webhook destination must be an HTTP(S) URL without embedded credentials")
        return self


class ChannelSendResult(BaseModel):
    channel_id: str
    name: str
    ok: bool
    sent: int
    message: str = ""


class DispatchResult(BaseModel):
    alerts: list[Alert] = Field(default_factory=list)
    results: list[ChannelSendResult] = Field(default_factory=list)


class MonitoringSettings(BaseModel):
    enabled: bool = False
    poll_interval_seconds: int = Field(default=30, ge=5, le=3600)
    failure_delay_seconds: int = Field(default=30, ge=0, le=86400)
    recovery_delay_seconds: int = Field(default=10, ge=0, le=86400)
    repeat_interval_seconds: int = Field(default=86400, ge=60, le=604800)
    cert_expiry_days: list[int] = Field(default_factory=lambda: [30, 14, 7, 1], min_length=1, max_length=12)
    config_path: str = Field(default="/etc/haproxy/haproxy.cfg", max_length=1024)
    read_local_certs: bool = True

    @model_validator(mode="after")
    def validate_thresholds(self):
        if any(day < 1 or day > 3650 for day in self.cert_expiry_days):
            raise ValueError("certificate thresholds must be between 1 and 3650 days")
        self.cert_expiry_days = sorted(set(self.cert_expiry_days), reverse=True)
        return self


class Incident(BaseModel):
    id: str
    fingerprint: str
    kind: str
    severity: str
    status: str
    title: str
    detail: str
    node_id: str | None = None
    target: str
    first_seen: datetime
    last_seen: datetime
    resolved_at: datetime | None = None
    acknowledged: bool = False
    acknowledged_by: str | None = None


class AcknowledgeInput(BaseModel):
    acknowledged: bool = True


class SilenceInput(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    node_id: str | None = Field(default=None, max_length=64)
    kind: str | None = Field(default=None, max_length=64)
    starts_at: datetime
    ends_at: datetime

    @model_validator(mode="after")
    def validate_window(self):
        if self.starts_at.tzinfo is None or self.ends_at.tzinfo is None:
            raise ValueError("silence times must include a timezone")
        if self.ends_at <= self.starts_at:
            raise ValueError("silence end must follow its start")
        if (self.ends_at - self.starts_at).total_seconds() > 366 * 86400:
            raise ValueError("a silence may span at most 366 days")
        return self


class Silence(SilenceInput):
    id: str
    created_by: str


class Delivery(BaseModel):
    id: str
    incident_id: str
    channel_id: str
    event: str
    status: str
    attempts: int
    next_attempt: datetime
    created_at: datetime
    sent_at: datetime | None = None
    last_error: str | None = None


class MonitoringStatus(BaseModel):
    running: bool
    last_run: datetime | None = None
    last_error: str | None = None
    active_incidents: int = 0
    pending_deliveries: int = 0
    smtp_configured: bool = False
