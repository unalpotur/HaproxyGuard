"""Backend-level health, notification policy and evidence of traffic."""
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select

from ..orm import BackendPolicyRow


class PolicyInput(BaseModel):
    pool: str = Field(min_length=1, max_length=256, pattern=r"^[^/\x00-\x1f]+$")
    mode: Literal["normal", "maintenance", "ignored"]
    until: datetime | None = None
    muted: bool = False
    mute_until: datetime | None = None

    @model_validator(mode="after")
    def validate_dates(self):
        for date in (self.until, self.mute_until):
            if date and (date.tzinfo is None or date <= datetime.now(timezone.utc)):
                raise ValueError("Expiry must be a future time with time zone")
        if (self.until and self.mode != "maintenance") or (self.mute_until and not self.muted):
            raise ValueError("Expiry requires an active maintenance or mute setting")
        return self


def effective(row, now):
    def active(end):
        return end is None or end.replace(tzinfo=end.tzinfo or timezone.utc) > now
    mode = row.mode if row and active(row.until) else "normal"
    muted = bool(row and row.muted and active(row.mute_until))
    def aware(value):
        return value.replace(tzinfo=value.tzinfo or timezone.utc) if value else None
    return dict(mode=mode, muted=muted, until=aware(row.until) if mode == "maintenance" else None,
                mute_until=aware(row.mute_until) if muted else None)


async def policies(db, now):
    return {(p.node_id, p.pool): effective(p, now)
            for p in await db.scalars(select(BackendPolicyRow))}


def pools(rows):
    groups = {}
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or not row.get("pxname") or not row.get("svname"):
            continue
        name = str(row["pxname"])
        member = row["svname"]
        if member == "FRONTEND":
            continue
        group = groups.setdefault(name, {"name": name, "status": "unknown", "down": [], "members": 0})
        status = str(row.get("status", "")).upper()
        if member == "BACKEND":
            if status.startswith("DOWN"):
                group["status"] = "down"
            elif status.startswith("UP"):
                group["status"] = "healthy"
        else:
            group["members"] += 1
            if status.startswith("DOWN"):
                group["down"].append(str(member))
    for group in groups.values():
        if group["status"] == "healthy" and group["down"]:
            group["status"] = "degraded"
    return groups


def update_traffic(previous, metrics, now, same_config):
    # Store the receive time of actual counter growth, not the counter total.
    def counters(data):
        return {str(r["pxname"]): r for r in (data["stat"] if isinstance(data.get("stat"), list) else [])
                if isinstance(r, dict) and r.get("svname") == "BACKEND" and r.get("pxname")}
    old = counters(previous) if same_config else {}
    recent = {k: t for k, t in previous.get("traffic_seen", {}).items()
              if same_config and 0 <= now - t < 300}
    for name, row in counters(metrics).items():
        if not str(row.get("status", "")).upper().startswith("DOWN"):
            recent.pop(name, None)
            continue
        if name not in old or not str(old[name].get("status", "")).upper().startswith("DOWN"):
            continue
        keys = ("stot", "hrsp_2xx", "hrsp_3xx", "hrsp_4xx", "hrsp_5xx")
        values = [(int(str(old[name][k])), int(str(row[k]))) for k in keys
                  if all(str(r.get(k, "")).isascii() and str(r.get(k, "")).isdigit()
                         and len(str(r[k])) <= 20 for r in (old[name], row))]
        if values and all(b >= a for a, b in values) and any(b > a for a, b in values):
            recent[name] = now
    return recent


def recent_traffic(metrics, pool, now):
    stamp = metrics.get("traffic_seen", {}).get(pool)
    return bool(stamp and 0 <= now.timestamp() - stamp < 300)


def backend_view(node, rules, now):
    groups = pools(node.metrics.get("stat"))
    for nid, name in rules:
        if nid == node.id:
            groups.setdefault(name, dict(name=name, status="unknown", members=0, down=[]))
    stamp = node.metrics.get("ts")
    fresh = node.status == "online" and not node.metrics.get("error") and (
        stamp is None or isinstance(stamp, (int, float)) and -5 <= now.timestamp() - stamp <= 90)
    result = []
    for name, group in groups.items():
        setting = rules.get((node.id, name), effective(None, now))
        actual = group["status"] if fresh else "unknown"
        result.append({**group, **setting, "status": actual,
                       "traffic": actual == "down" and recent_traffic(node.metrics, name, now)})
    return result


def hidden(incident, rules, grouped):
    key = (incident.node_id, incident.target.split("/", 1)[0])
    if incident.kind == "backend_server" and key in grouped:
        return True
    if incident.kind in ("backend_server", "backend_pool", "backend_traffic"):
        mode = rules.get(key, {}).get("mode", "normal")
        return mode == "ignored" or (mode == "maintenance" and incident.kind != "backend_traffic")
    return False


def muted(incident, rules):
    return incident.kind in ("backend_pool", "backend_server", "backend_traffic") and rules.get(
        (incident.node_id, incident.target.split("/", 1)[0]), {}).get("muted", False)
