"""Persistent, debounced monitoring and per-destination notification outbox.

The API process runs one scheduler task; a DB lease serializes scans across
accidental additional workers. Delivery is at-least-once: network acceptance
followed by a process crash cannot offer exactly-once SMTP/webhook delivery.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import logging
from pathlib import Path
import time
import uuid

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError

from ..db import AsyncSessionLocal
from ..orm import ClusterNodeRow, BackendPolicyRow
from .backend_health import (backend_view, hidden, muted, policies,
                             pools, recent_traffic)
from ..orm import (AlertChannelRow, IncidentRow, MonitoringSettingsRow,
                   NotificationDeliveryRow, SilenceRow)
from ..parser.parser import parse_config
from ..sslmgr import scan
from .channels import _row_to_channel, send, smtp_configured
from .models import (Alert, ChannelSendResult, Delivery, Incident, MonitoringSettings, MonitoringStatus,
                     SEVERITY_ORDER, Silence, SilenceInput)

log = logging.getLogger(__name__)


def utc(value: datetime | None) -> datetime | None:
    return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value


def now_utc():
    return datetime.now(timezone.utc)


@dataclass
class Observation:
    kind: str
    target: str
    active: bool
    title: str
    detail: str
    severity: str = "high"
    node_id: str | None = None
    tier: str = ""

    @property
    def fingerprint(self):
        return hashlib.sha256(f"{self.kind}\0{self.node_id or ''}\0{self.target}".encode()).hexdigest()


def _certificate_observation(cert: dict, node_id: str | None, settings: MonitoringSettings,
                             now: datetime) -> Observation | None:
    path = str(cert.get("path") or cert.get("subject_cn") or "")
    if not path:
        return None
    days = cert.get("days_remaining")
    if cert.get("not_after"):
        try:
            expiry = datetime.fromisoformat(str(cert["not_after"]).replace("Z", "+00:00"))
            days = (utc(expiry) - now).days
        except (ValueError, TypeError):
            pass
    if not isinstance(days, (int, float)):
        return None
    thresholds = sorted(settings.cert_expiry_days)
    tier = next((str(n) for n in thresholds if days <= n), "")
    if days < 0:
        tier = "expired"
    name = str(cert.get("subject_cn") or path)
    return Observation("certificate_expiry", path, bool(tier),
                       f"Certificate {'expired' if days < 0 else 'expiring'}: {name}",
                       f"{name} at {path}: {int(days)} day(s) remaining",
                       severity="critical" if days <= 1 else "high", node_id=node_id, tier=tier)


def stat_observations(rows: list[dict], node_id: str | None, name: str) -> list[Observation]:
    result = []
    groups = pools(rows)
    for pool, group in groups.items():
        status = group["status"]
        if status == "unknown":
            continue
        members = ", ".join(group["down"])
        detail = f"{name}: {pool} is {status}"
        if members:
            detail += f". Unavailable members: {members}"
        result.append(Observation("backend_pool", f"{pool}/BACKEND", status != "healthy",
            f"Backend {status.upper()}: {pool}", detail,
            severity="critical" if status == "down" else "high", node_id=node_id))
    for row in rows:
        if not isinstance(row, dict):
            continue
        member = str(row.get("svname") or "")
        pool = str(row.get("pxname") or "")
        status = str(row.get("status") or "").upper()
        if not pool or not member or member == "FRONTEND":
            continue
        # MAINT/DRAIN/no-check/missing are unknown/intentional, never healthy.
        if not status.startswith(("UP", "DOWN")):
            continue
        if member == "BACKEND" or groups.get(pool, {}).get("status") != "unknown":
            continue
        result.append(Observation(
            "backend_server", f"{pool}/{member}",
            status.startswith("DOWN"),
            f"Backend server DOWN: {pool}/{member}",
            f"{name}: {pool}/{member} reports {status}" + (f" ({row['check_status']})" if row.get("check_status") else ""),
            severity="high", node_id=node_id))
    return result


def node_observations(nodes, settings: MonitoringSettings, now: datetime):
    result: list[Observation] = []
    offline: set[str] = set()
    for node in nodes:
        if node.status == "pending":
            continue
        is_offline = node.status == "offline"
        if is_offline:
            offline.add(node.id)
        result.append(Observation("node_offline", node.id, is_offline,
                                  f"Node offline: {node.name}",
                                  f"{node.name} ({node.address}) stopped reporting heartbeats",
                                  node_id=node.id))
        if is_offline:
            continue
        metrics = node.metrics if isinstance(node.metrics, dict) else {}
        # Heartbeats alone are not proof that HAProxy stats were collected.
        stats = metrics.get("stat")
        stats_fresh = True
        if "ts" in metrics:
            stamp = metrics.get("ts")
            stats_fresh = isinstance(stamp, (int, float)) and 0 <= now.timestamp() - stamp <= max(90, settings.poll_interval_seconds * 3)
        if isinstance(stats, list) and not metrics.get("error") and stats_fresh:
            result.extend(stat_observations(stats, node.id, node.name))
            for name, group in pools(stats).items():
                if group["status"] == "unknown":
                    continue
                active = group["status"] == "down" and recent_traffic(metrics, name, now)
                result.append(Observation("backend_traffic", name, active,
                    f"Traffic to unavailable backend: {name}",
                    f"{node.name}: {name} " + ("received traffic while down" if active else "no longer has a traffic warning"),
                    severity="critical", node_id=node.id))
        deployment = getattr(node, "latest_deployment", None)
        if deployment and deployment.status != "pending":
            failed = deployment.status == "failed"
            outcome = "Deployment failed" if failed else "Deployment applied"
            if failed and deployment.message.startswith("rolled back and verified"):
                outcome = "Deployment rolled back"
            elif failed and deployment.message.startswith("ROLLBACK FAILED"):
                outcome = "Automatic rollback failed"
            result.append(Observation(
                "deployment", node.id, failed, f"{outcome}: {node.name}",
                f"Version {deployment.version} on {node.name}. See Cluster for details.",
                severity="critical" if outcome == "Automatic rollback failed" else "high",
                node_id=node.id, tier=str(deployment.version)))
        renewal = metrics.get("certificate_renewal")
        if isinstance(renewal, dict) and renewal.get("enabled") and renewal.get("last_checked"):
            error = str(renewal.get("last_error") or "")
            result.append(Observation("certificate_renewal", node.id, bool(error),
                                      f"Certificate renewal failed: {node.name}",
                                      error or "Certificate renewal worker completed successfully", node_id=node.id))
        inventory_error = metrics.get("certificate_inventory_error")
        inventory_at = metrics.get("certificate_inventory_at")
        if inventory_error and not isinstance(inventory_at, (int, float)):
            result.append(Observation("certificate_inventory", node.id, True,
                                      f"Certificate inventory unavailable: {node.name}",
                                      str(inventory_error), node_id=node.id))
        if isinstance(inventory_at, (int, float)):
            fresh = 0 <= now.timestamp() - inventory_at <= 900
            result.append(Observation("certificate_inventory", node.id, bool(inventory_error) or not fresh,
                                      f"Certificate inventory unavailable: {node.name}",
                                      str(inventory_error or "Certificate inventory is stale"), node_id=node.id))
            if fresh and not inventory_error and isinstance(metrics.get("certificates"), list):
                for cert in metrics["certificates"]:
                    if isinstance(cert, dict):
                        observation = _certificate_observation(cert, node.id, settings, now)
                        if observation:
                            result.append(observation)
    return result, offline


def local_observations(settings: MonitoringSettings, now: datetime):
    if not settings.read_local_certs:
        return []
    try:
        config = parse_config(Path(settings.config_path).read_text(encoding="utf-8"))
        report = scan(config, read_files=True, now=now)
    except (OSError, ValueError) as exc:
        return [Observation("local_config", settings.config_path, True,
                            "Local monitoring configuration unavailable", str(exc))]
    result = [Observation("local_config", settings.config_path, False,
                          "Local monitoring configuration available", "Configuration was read")]
    for entry in report.certificates:
        path = entry.reference.path
        result.append(Observation("local_certificate_read", path, not entry.readable or bool(entry.error),
                                  "Certificate could not be inspected", entry.error or path))
        for cert in entry.certificates:
            observation = _certificate_observation({**cert.model_dump(mode="json"), "path": path}, None, settings, now)
            if observation:
                result.append(observation)
    return result


def _model(cls, row):
    return cls(**{key: utc(getattr(row, key)) if isinstance(getattr(row, key), datetime)
                  else getattr(row, key) for key in cls.model_fields})


class MonitoringService:
    def __init__(self, session_factory=None, node_provider=None, collector_provider=None):
        self._sf = session_factory
        self.node_provider = node_provider
        self.collector_provider = collector_provider
        self.owner = uuid.uuid4().hex
        self._task = None
        self._lock = asyncio.Lock()
        self._wake = asyncio.Event()

    @property
    def sf(self):
        return self._sf or AsyncSessionLocal

    async def settings(self):
        async with self.sf() as db:
            row = await db.get(MonitoringSettingsRow, 1)
            return MonitoringSettings.model_validate(row.settings if row else {})

    async def configure(self, settings: MonitoringSettings):
        async with self.sf() as db:
            row = await db.get(MonitoringSettingsRow, 1)
            if row is None:
                row = MonitoringSettingsRow(id=1, settings={})
                db.add(row)
            row.settings = settings.model_dump(mode="json")
            await db.commit()
        self._wake.set()
        return settings

    async def backend_states(self, node):
        async with self.sf() as db:
            now = now_utc()
            return backend_view(node, await policies(db, now), now)

    async def set_backend_policy(self, node, body, actor):
        async with self.sf() as db:
            row = await db.get(BackendPolicyRow, (node.id, body.pool))
            if not row and body.pool not in pools(node.metrics.get("stat")):
                raise KeyError(body.pool)
            if body.mode == "normal" and not body.muted:
                if row:
                    await db.delete(row)
            else:
                await db.merge(BackendPolicyRow(node_id=node.id, **body.model_dump(), actor=actor))
            await db.commit()
        self._wake.set()
        return await self.backend_states(node)

    async def _filters(self, db, now):
        grouped = set()
        for nid, metrics in await db.execute(select(ClusterNodeRow.id, ClusterNodeRow.metrics)):
            for name, group in pools((metrics or {}).get("stat")).items():
                if group["status"] != "unknown":
                    grouped.add((nid, name))
        grouped.update((None, t.split("/", 1)[0]) for t in await db.scalars(
            select(IncidentRow.target).where(IncidentRow.node_id.is_(None), IncidentRow.kind == "backend_pool")))
        return await policies(db, now), grouped

    async def status(self):
        settings = await self.settings()
        async with self.sf() as db:
            row = await db.get(MonitoringSettingsRow, 1)
            rules, grouped = await self._filters(db, now_utc())
            active = sum(not hidden(item, rules, grouped) for item in await db.scalars(
                select(IncidentRow).where(IncidentRow.status == "firing")))
            queued = await db.scalar(select(func.count()).select_from(NotificationDeliveryRow).where(NotificationDeliveryRow.status.in_(["pending", "sending"])))
            return MonitoringStatus(running=settings.enabled and self._task is not None and not self._task.done(),
                                    last_run=utc(row.last_run) if row else None,
                                    last_error=row.last_error if row else None,
                                    active_incidents=active or 0, pending_deliveries=queued or 0,
                                    smtp_configured=smtp_configured())

    async def incidents(self, status: str | None = None, limit: int = 100):
        async with self.sf() as db:
            rules, grouped = await self._filters(db, now_utc())
            query = select(IncidentRow).order_by(IncidentRow.last_seen.desc())
            if status:
                query = query.where(IncidentRow.status == status)
            return [_model(Incident, row) for row in await db.scalars(query)
                    if row.status == "resolved" or not hidden(row, rules, grouped)][:limit]

    async def acknowledge(self, incident_id: str, acknowledged: bool, actor: str):
        async with self.sf() as db:
            row = await db.get(IncidentRow, incident_id)
            if row is None:
                raise KeyError(incident_id)
            row.acknowledged = acknowledged
            row.acknowledged_by = actor if acknowledged else None
            await db.commit()
            return _model(Incident, row)

    async def silences(self):
        async with self.sf() as db:
            rows = await db.scalars(select(SilenceRow).where(SilenceRow.ends_at > now_utc()).order_by(SilenceRow.starts_at).limit(100))
            return [_model(Silence, row) for row in rows]

    async def silence(self, body: SilenceInput, actor: str):
        async with self.sf() as db:
            row = SilenceRow(id="sil_" + uuid.uuid4().hex, created_by=actor,
                             **body.model_dump())
            db.add(row)
            await db.commit()
            return _model(Silence, row)

    async def remove_silence(self, silence_id: str):
        async with self.sf() as db:
            row = await db.get(SilenceRow, silence_id)
            if row is None:
                raise KeyError(silence_id)
            await db.delete(row)
            await db.commit()

    async def deliveries(self, limit: int = 100):
        async with self.sf() as db:
            rows = await db.scalars(select(NotificationDeliveryRow).order_by(NotificationDeliveryRow.created_at.desc()).limit(limit))
            return [_model(Delivery, row) for row in rows]

    def start(self):
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run(), name="haproxy-guard-monitoring")

    async def stop(self):
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _run(self):
        while True:
            try:
                settings = await self.settings()
                if settings.enabled:
                    await self.tick()
                delay = settings.poll_interval_seconds
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Monitoring cycle failed")
                delay = 30
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=delay)
            except TimeoutError:
                pass

    async def _lease(self, now):
        async with self.sf() as db:
            if await db.get(MonitoringSettingsRow, 1) is None:
                db.add(MonitoringSettingsRow(id=1, settings={}))
                try:
                    await db.commit()
                except IntegrityError:
                    await db.rollback()
            result = await db.execute(update(MonitoringSettingsRow).where(
                MonitoringSettingsRow.id == 1,
                or_(MonitoringSettingsRow.lease_until.is_(None), MonitoringSettingsRow.lease_until < now,
                    MonitoringSettingsRow.lease_owner == self.owner),
            ).values(lease_owner=self.owner, lease_until=now + timedelta(seconds=600)).execution_options(synchronize_session=False))
            await db.commit()
            return result.rowcount == 1

    async def tick(self, *, now: datetime | None = None, observations=None, offline=None):
        """One persisted cycle. Tests may supply deterministic observations/time."""
        now = utc(now) or now_utc()
        if self._lock.locked():
            return
        async with self._lock:
            settings = await self.settings()
            if not settings.enabled or not await self._lease(now):
                return
            error = None
            try:
                if observations is None:
                    nodes = await self.node_provider() if self.node_provider else []
                    observations, offline = node_observations(nodes, settings, now)
                    observations.extend(await asyncio.to_thread(local_observations, settings, now))
                    collector = self.collector_provider() if self.collector_provider else None
                    if collector and collector.history:
                        snapshot = collector.history[-1]
                        if snapshot.get("ok") and now.timestamp() - snapshot.get("timestamp", 0) < max(90, settings.poll_interval_seconds * 3):
                            observations.extend(stat_observations(snapshot.get("rows", []), None, "Control plane"))
                await self.reconcile(observations, settings, now, offline or set())
                await self.deliver_pending(now, offline or set())
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                # SMTP credentials and raw endpoint responses are never included.
                error = f"{type(exc).__name__}: monitoring cycle failed"
                log.exception("Monitoring cycle failed")
            finally:
                async with self.sf() as db:
                    await db.execute(update(MonitoringSettingsRow).where(
                        MonitoringSettingsRow.id == 1, MonitoringSettingsRow.lease_owner == self.owner,
                    ).values(last_run=now, last_error=error, lease_owner=None, lease_until=None).execution_options(synchronize_session=False))
                    await db.commit()

    @staticmethod
    def _silenced(row, silences, now):
        return any(utc(s.starts_at) <= now < utc(s.ends_at)
                   and (s.node_id is None or s.node_id == row.node_id)
                   and (s.kind is None or s.kind == row.kind) for s in silences)

    async def _enqueue(self, db, row, channels, event, event_key, now, *, silences, offline, rules):
        if row.acknowledged or self._silenced(row, silences, now) or muted(row, rules):
            return
        if row.node_id in offline and row.kind != "node_offline":
            return
        queued = False
        for channel in channels:
            if event == "resolved":
                # Recovery only goes to destinations that received this incident.
                previous = await db.scalar(select(NotificationDeliveryRow.id).where(
                    NotificationDeliveryRow.incident_id == row.id,
                    NotificationDeliveryRow.channel_id == channel.id,
                    NotificationDeliveryRow.event_key.like(f"{row.generation}:%"),
                    NotificationDeliveryRow.event != "resolved",
                    NotificationDeliveryRow.status == "sent"))
                if not previous:
                    continue
            elif SEVERITY_ORDER.get(row.severity, 99) > SEVERITY_ORDER.get(channel.min_severity, 1):
                continue
            key = f"{row.generation}:{event_key}"
            exists = await db.scalar(select(NotificationDeliveryRow.id).where(
                NotificationDeliveryRow.incident_id == row.id,
                NotificationDeliveryRow.channel_id == channel.id,
                NotificationDeliveryRow.event_key == key))
            if exists:
                continue
            payload = Alert(severity=row.severity, source=row.kind,
                            title=("[RESOLVED] " if event == "resolved" else "") + row.title,
                            detail=("Recovered. " if event == "resolved" else "") + row.detail).model_dump(mode="json")
            db.add(NotificationDeliveryRow(id="delivery_" + uuid.uuid4().hex,
                incident_id=row.id, channel_id=channel.id, event=event, event_key=key,
                payload=payload, status="pending", attempts=0, next_attempt=now, created_at=now))
            queued = True
        if queued:
            row.last_notified = now

    async def reconcile(self, observations, settings, now, offline):
        async with self.sf() as db:
            channels = list((await db.scalars(select(AlertChannelRow))).all())
            silences = list((await db.scalars(select(SilenceRow).where(SilenceRow.ends_at > now))).all())
            rules, grouped = await self._filters(db, now)
            for observation in observations:
                excluded = hidden(observation, rules, grouped)
                if excluded and observation.active:
                    continue
                row = await db.scalar(select(IncidentRow).where(IncidentRow.fingerprint == observation.fingerprint))
                if row and (now - utc(row.last_seen)).total_seconds() > max(10, settings.poll_interval_seconds * 2):
                    # Unknown telemetry breaks consecutive failure/recovery
                    # debounce, but never resolves an existing firing incident.
                    row.healthy_since = None
                    if row.status == "pending":
                        row.first_seen = now
                if not observation.active:
                    if row is None or row.status == "resolved":
                        continue
                    row.last_seen = now
                    row.healthy_since = row.healthy_since or now
                    if (now - utc(row.healthy_since)).total_seconds() >= settings.recovery_delay_seconds:
                        was_firing = row.status == "firing"
                        row.status = "resolved"
                        row.resolved_at = now
                        if was_firing and not excluded:
                            row.detail = observation.detail
                            await self._enqueue(db, row, channels, "resolved", "resolved", now,
                                                silences=silences, offline=offline, rules=rules)
                    continue
                if row is None:
                    row = IncidentRow(id="inc_" + uuid.uuid4().hex,
                        fingerprint=observation.fingerprint, kind=observation.kind,
                        severity=observation.severity, status="pending", title=observation.title,
                        detail=observation.detail, node_id=observation.node_id, target=observation.target,
                        first_seen=now, last_seen=now, generation=1, tier=observation.tier,
                        acknowledged=False)
                    db.add(row)
                    await db.flush()
                elif row.status == "resolved":
                    row.status = "pending"
                    row.first_seen = now
                    row.resolved_at = None
                    row.acknowledged = False
                    row.acknowledged_by = None
                    row.generation += 1
                    row.last_notified = None
                changed_tier = row.tier != observation.tier
                stronger = SEVERITY_ORDER.get(observation.severity, 99) < SEVERITY_ORDER.get(row.severity, 99)
                if observation.kind == "certificate_expiry" and changed_tier and row.tier:
                    rank = lambda tier: -1 if tier == "expired" else int(tier) if tier.isdigit() else 9999
                    stronger = stronger or rank(observation.tier) < rank(row.tier)
                if stronger:
                    row.acknowledged = False
                    row.acknowledged_by = None
                row.last_seen = now
                row.healthy_since = None
                row.tier = observation.tier
                row.severity = observation.severity
                row.title = observation.title
                row.detail = observation.detail
                elapsed = (now - utc(row.first_seen)).total_seconds()
                if row.status == "pending" and elapsed >= settings.failure_delay_seconds:
                    row.status = "firing"
                if row.status != "firing":
                    continue
                # Reconcile the initial event on every scan: new channels and
                # expired silences can receive it without duplicate deliveries.
                await self._enqueue(db, row, channels, "firing", f"firing:{row.tier}:{row.severity}", now,
                                    silences=silences, offline=offline, rules=rules)
                if changed_tier:
                    row.last_notified = now
                elif row.last_notified and (now - utc(row.last_notified)).total_seconds() >= settings.repeat_interval_seconds:
                    slot = int((now - utc(row.first_seen)).total_seconds() // settings.repeat_interval_seconds)
                    await self._enqueue(db, row, channels, "reminder", f"reminder:{slot}", now,
                                        silences=silences, offline=offline, rules=rules)
            await db.commit()

    async def deliver_pending(self, now, offline):
        # Claim before I/O; a crash leaves a reclaimable outbox item. Successful
        # channels are never resent because another channel failed.
        async with self.sf() as db:
            candidates = list((await db.scalars(select(NotificationDeliveryRow).where(
                NotificationDeliveryRow.status.in_(["pending", "sending"]),
                NotificationDeliveryRow.next_attempt <= now,
            ).order_by(NotificationDeliveryRow.created_at).limit(50))).all())
            ids = [row.id for row in candidates]
        for delivery_id in ids:
            async with self.sf() as db:
                row = await db.get(NotificationDeliveryRow, delivery_id)
                if row is None or row.status not in ("pending", "sending") or utc(row.next_attempt) > now:
                    continue
                incident = await db.get(IncidentRow, row.incident_id)
                channel_row = await db.get(AlertChannelRow, row.channel_id)
                silences = list((await db.scalars(select(SilenceRow).where(SilenceRow.ends_at > now))).all())
                stale = incident is None or (row.event != "resolved" and incident.status != "firing")
                rules, grouped = await self._filters(db, now)
                suppressed = incident is not None and (hidden(incident, rules, grouped) or muted(incident, rules) or incident.acknowledged or self._silenced(incident, silences, now)
                    or (incident.node_id in offline and incident.kind != "node_offline"))
                if stale or channel_row is None:
                    row.status = "suppressed"
                    row.last_error = "Incident recovered or destination removed before delivery"
                    await db.commit()
                    continue
                if suppressed:
                    row.next_attempt = now + timedelta(seconds=30)
                    await db.commit()
                    continue
                claim = await db.execute(update(NotificationDeliveryRow).where(
                    NotificationDeliveryRow.id == delivery_id,
                    NotificationDeliveryRow.status.in_(["pending", "sending"]),
                    NotificationDeliveryRow.next_attempt <= now,
                ).values(status="sending", next_attempt=now + timedelta(seconds=600)).execution_options(synchronize_session=False))
                if claim.rowcount != 1:
                    await db.rollback()
                    continue
                channel = _row_to_channel(channel_row)
                payload = Alert.model_validate(row.payload)
                await db.commit()
            try:
                result = await asyncio.to_thread(send, channel, [payload], force=True)
            except Exception as exc:
                result = ChannelSendResult(channel_id=channel.id, name=channel.name,
                    ok=False, sent=0, message=f"{type(exc).__name__}: notification delivery failed")
            async with self.sf() as db:
                row = await db.get(NotificationDeliveryRow, delivery_id)
                row.attempts += 1
                if result.ok:
                    row.status = "sent"
                    row.sent_at = now
                    row.last_error = None
                elif result.sent > 0 or row.attempts >= 8:
                    row.status = "failed"
                    row.last_error = result.message[:1000]
                else:
                    row.status = "pending"
                    row.next_attempt = now + timedelta(seconds=min(3600, 30 * 2 ** (row.attempts - 1)))
                    row.last_error = result.message[:1000]
                await db.commit()
