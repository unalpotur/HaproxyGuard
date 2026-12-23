"""Durable, explicit-target rollout queue. Commit the batch and its cursor together."""
import asyncio
import logging
import time
import uuid
from collections import Counter

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..orm import ClusterNodeRow, ClusterDeploymentRow, RolloutRow, PrincipalRow
from .registry import (analyze, parse_config, config_hash, _node_status,
                       OFFLINE_AFTER_SECONDS, queue_deployment)


class Plan(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=100)
    content: str = Field(min_length=1, max_length=2_000_000)
    files: dict[str, str] = Field(default_factory=dict, max_length=256)
    due: int = Field(ge=0)
    batch: int = Field(default=1, ge=1, le=100)
    pause: int = Field(default=30, ge=0, le=86400)


def public(plan):
    return {k: getattr(plan, k) for k in (
        "id", "actor", "created", "due", "status", "reason", "digest", "targets", "batch", "pause", "steps")}


def finish(plan, status, reason=""):
    plan.status, plan.reason = status, reason
    plan.content, plan.files = "", {}


async def schedule(db, body, actor):
    now = int(time.time())
    if (len(set(body.ids)) != len(body.ids) or not body.content.strip()
            or body.due > now + 366 * 86400 or sum(map(len, body.files.values())) > 16777216):
        raise HTTPException(422, "Invalid schedule, targets or size")
    rows = (await db.scalars(select(ClusterNodeRow).where(ClusterNodeRow.id.in_(body.ids)))).all()
    if len(rows) != len(body.ids):
        raise HTTPException(404, "Unknown server")
    lookup = {r.id: r for r in rows}
    content = body.content.rstrip("\n") + "\n"
    row = RolloutRow(id=uuid.uuid4().hex, created=now, actor=actor, status="scheduled",
        due=max(body.due, now), batch=body.batch, pause=body.pause,
        targets=[dict(id=k, name=lookup[k].name, baseline=lookup[k].config_hash) for k in body.ids],
        digest=config_hash(content), content=content, files=body.files)
    db.add(row)
    await db.commit()
    return public(row)


def healthy(row):
    return (row and row.service_status == "running"
            and _node_status(row.last_seen, OFFLINE_AFTER_SECONDS) == "online")


async def advance(db, plan, now):
    owner = await db.get(PrincipalRow, plan.actor)
    if not owner or owner.role not in ("operator", "admin"):
        return finish(plan, "halted", "permissions")
    targets = plan.targets
    steps = plan.steps
    limit = min(len(targets), len(steps) + plan.batch)
    rows = (await db.scalars(select(ClusterNodeRow).where(ClusterNodeRow.id.in_(
        [t["id"] for t in targets[:limit]])).order_by(ClusterNodeRow.id).with_for_update())).all()
    nodes = {r.id: r for r in rows}
    waiting = False
    for step in steps:
        row = nodes.get(step["node"])
        dep = await db.get(ClusterDeploymentRow, step["deployment"])
        if not dep or dep.status == "failed" or not row or row.version_counter != step["version"]:
            return finish(plan, "halted", "rejected")
        if dep.status == "pending":
            if now - step["sent"] > 180:
                return finish(plan, "halted", "timeout")
            waiting = True
        elif not healthy(row) or row.config_hash != plan.digest or row.applied_version != step["version"]:
            return finish(plan, "halted", "health")
    if waiting:
        return
    if len(steps) == len(targets):
        return finish(plan, "completed")
    if plan.status == "waiting":
        plan.status = "paused"
        plan.due = now + plan.pause
        return
    if now - plan.due > 300:
        return finish(plan, "halted", "expired")
    batch = targets[len(steps):limit]
    for target in batch:
        row = nodes.get(target["id"])
        if (not healthy(row) or row.pending_action or row.pending_version not in (None, row.applied_version)
                or not (row.metrics or {}).get("target_validation") or not row.config_hash
                or target["baseline"] != row.config_hash):
            return finish(plan, "halted", "not_ready")
    summary = dict(Counter(f.severity for f in analyze(parse_config(plan.content))))
    sent = []
    for target in batch:
        dep = queue_deployment(db, nodes[target["id"]], plan.content, plan.files, summary)
        sent.append(dict(node=dep.node_id, deployment=dep.id, version=dep.version, sent=now))
    plan.steps = steps + sent
    plan.status = "waiting"


async def tick(factory):
    now = int(time.time())
    async with factory() as db:
        ids = (await db.scalars(select(RolloutRow.id).where(
            RolloutRow.status.in_(["scheduled", "waiting", "paused"]), RolloutRow.due <= now)
            .order_by(RolloutRow.due))).all()
    for key in ids:
        try:
            async with factory() as db:
                row = await db.get(RolloutRow, key, with_for_update=True)
                if row and row.status in ("scheduled", "waiting", "paused") and row.due <= now:
                    await advance(db, row, now)
                    await db.commit()
        except Exception:
            logging.exception("Could not advance rollout %s", key)


async def worker(factory):
    while True:
        try:
            await tick(factory)
        except Exception:
            logging.exception("Rollout scheduler unavailable")
        await asyncio.sleep(3)
