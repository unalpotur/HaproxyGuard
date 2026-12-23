"""Cluster operations. The API can request only preconfigured maintenance jobs."""
import asyncio
import difflib
import json
from pathlib import Path
import time
from typing import Literal

from fastapi import Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..orm import RolloutRow
from . import plans, reports

SPOOL = Path("/var/lib/hg-maintenance")


class Compare(BaseModel):
    left: str = Field(max_length=500000)
    right: str = Field(max_length=500000)


class Maintenance(BaseModel):
    action: Literal["refresh", "panel", "haproxy"]
    target: str = Field(default="", max_length=64)
    version: str = Field(default="", max_length=96)


def diff(body):
    return "\n".join(difflib.unified_diff(body.left.splitlines(), body.right.splitlines(),
                                           fromfile="A", tofile="B", lineterm=""))


def routes(app, current, require, registry):
    @app.post("/api/operations/compare")
    async def compare(body: Compare, user=Depends(current)):
        await require(user, "operator", "config.compare")
        return {"diff": await asyncio.to_thread(diff, body)}

    @app.post("/api/operations/plans")
    async def schedule(body: plans.Plan, user=Depends(current)):
        await require(user, "operator", "rollout.create", ",".join(body.ids)[:240])
        if user.name == "anonymous":
            raise HTTPException(403, "Named account required")
        async with registry._sf() as db:
            return await plans.schedule(db, body, user.name)

    @app.get("/api/operations/plans")
    async def list_plans():
        async with registry._sf() as db:
            rows = await db.scalars(select(RolloutRow).order_by(
                RolloutRow.status.in_(["scheduled","paused","waiting"]).desc(), RolloutRow.created.desc()).limit(100))
            return [plans.public(row) for row in rows]

    @app.delete("/api/operations/plans/{plan_id}")
    async def cancel(plan_id: str, user=Depends(current)):
        await require(user, "operator", "rollout.cancel", plan_id)
        async with registry._sf() as db:
            row = await db.get(RolloutRow, plan_id, with_for_update=True)
            if not row:
                raise HTTPException(404, "Unknown plan")
            if row.status not in ("scheduled","waiting","paused"):
                raise HTTPException(409, "Already finished")
            plans.finish(row, "cancelled")
            await db.commit()
            return plans.public(row)

    @app.get("/api/operations/report")
    async def report(hours: int = Query(24, ge=1, le=720), goal: float = Query(99.9, gt=0, le=100),
                     kind: Literal["json","pdf","xlsx"]="json", lang: Literal["tr","en"]="en"):
        async with registry._sf() as db:
            data = await reports.report(db, hours, goal)
        if kind == "json":
            return data
        mime = "application/pdf" if kind == "pdf" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        return Response(await asyncio.to_thread(reports.export, data, kind, lang), media_type=mime,
                        headers={"Content-Disposition": "attachment; filename=haproxy-sla." + kind,
                                 "Cache-Control": "no-store"})

    @app.get("/api/operations/maintenance")
    async def status():
        if not (SPOOL / "state.json").is_file():
            return {"enabled": False}
        data = json.loads((SPOOL / "state.json").read_text())
        return {**data, "enabled": True, "busy": (SPOOL / "request.json").exists()}

    @app.post("/api/operations/maintenance")
    async def request(body: Maintenance, user=Depends(current)):
        await require(user, "admin", "maintenance." + body.action, body.target)
        info = await status()
        if user.name == "anonymous" or not info["enabled"]:
            raise HTTPException(403, "Host maintenance not enabled")
        if body.action == "panel" and (not body.version or body.version != info.get("staged")):
            raise HTTPException(409, "No matching staged release")
        if body.action == "haproxy" and not any(
                node["address"] == body.target and node.get("available") and node["candidate"] == body.version
                for node in info["nodes"]):
            raise HTTPException(409, "No matching package")
        try:
            with (SPOOL / "request.json").open("x") as f:
                json.dump({**body.model_dump(), "at": int(time.time())}, f)
        except FileExistsError:
            raise HTTPException(409, "Maintenance already in progress")
        return {"queued": True}
