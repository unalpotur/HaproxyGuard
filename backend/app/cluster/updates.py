"""Signed agent releases. No host commands, URLs or keys accepted from the panel."""
import base64
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import time
import uuid

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi import HTTPException
from pydantic import BaseModel, Field, StrictBool
from sqlalchemy import select

from ..orm import AgentUpdateRow, ClusterNodeRow

ROOT = Path("/opt/haproxy-guard/scripts")
ACTIVE = {"queued", "installing", "verifying"}


@lru_cache(maxsize=1)
def verify(raw, public):
    package = json.loads(raw)
    data = base64.b64decode(package["data"], validate=True)
    sig = base64.b64decode(package["signature"], validate=True)
    key = serialization.load_pem_public_key(public)
    if not isinstance(key, rsa.RSAPublicKey) or key.key_size < 3072:
        raise ValueError("Invalid release key")
    key.verify(sig, data, padding.PKCS1v15(), hashes.SHA256())
    version = re.search(rb'^AGENT_VERSION = os.environ.get\("AGENT_VERSION", "(\d+\.\d+\.\d+)"\)', data, re.M)
    if not version or len(data) > 1048576:
        raise ValueError("Invalid agent")
    return dict(data=package["data"], signature=package["signature"],
                version=version[1].decode(), pin=hashlib.sha256(public).hexdigest(),
                digest=hashlib.sha256(data).hexdigest())


def release():
    try:
        return verify((ROOT / "agent-release.json").read_bytes(), (ROOT / "agent-release.pem").read_bytes())
    except (InvalidSignature, ValueError, TypeError, KeyError, OSError):
        return None


def newer(target, current):
    return bool(re.fullmatch(r"\d+\.\d+\.\d+", current or "")) and (
        tuple(map(int, target.split("."))) > tuple(map(int, current.split("."))))


def available(row, pkg):
    return bool(pkg and (row.metrics or {}).get("update_pin") == pkg["pin"]
                and newer(pkg["version"], row.agent_version) and not row.pending_action
                and row.pending_version in (None, row.applied_version) and row.service_status == "running")


def recent(state):
    jobs = [dict(job) for job in state.history]
    if jobs and jobs[0]["status"] in ACTIVE and time.time() - jobs[0]["at"] > 240:
        jobs[0]["status"] = "timeout"
    return jobs


def enqueue(state, row, pkg, automatic):
    job = dict(id=uuid.uuid4().hex, at=int(time.time()), status="queued",
               previous=row.agent_version, version=pkg["version"], digest=pkg["digest"], automatic=automatic)
    state.history = [job, *recent(state)[:29]]


async def dispatch(db, row):
    if not (row.metrics or {}).get("update_pin"):
        return None
    state = await db.get(AgentUpdateRow, row.id)
    if not state:
        return None
    jobs = recent(state)
    job = jobs[0] if jobs else None
    pkg = release()
    if state.automatic and available(row, pkg) and (not job or (
            job["digest"] != pkg["digest"] and job["status"] not in ACTIVE)):
        enqueue(state, row, pkg, True)
        jobs = recent(state)
        job = jobs[0]
    if not job:
        return None
    report = row.metrics.get("update_result")
    if isinstance(report, dict) and report.get("id") == job["id"]:
        status = report.get("status")
        if job["status"] in ACTIVE | {"timeout"}:
            if status in ("failed", "rolled_back"):
                job["status"] = status
            elif status in ("verifying", "success") and row.agent_version == job["version"]:
                job["status"] = status
                if status == "verifying" and row.service_status == "running":
                    state.history = jobs
                    return {"ack": job["id"]}
    if job["status"] == "queued":
        if not pkg or pkg["digest"] != job["digest"]:
            job["status"] = "superseded"
        elif available(row, pkg):
            job["status"] = "installing"
            state.history = jobs
            return {**pkg, "id": job["id"]}
    if jobs != state.history:
        state.history = jobs
    return None


class Request(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=100)
    automatic: StrictBool | None = None
    digest: str | None = None


async def manage(db, request, offline_after):
    from .registry import _node_status
    pkg = release()
    query = select(ClusterNodeRow).order_by(ClusterNodeRow.id)
    if request:
        query = query.where(ClusterNodeRow.id.in_(request.ids)).with_for_update()
    rows = (await db.scalars(query)).all()
    if request and len(rows) != len(set(request.ids)):
        raise HTTPException(404, "Unknown agent")
    agents = []
    for row in rows:
        state = await db.get(AgentUpdateRow, row.id)
        if state is None:
            state = AgentUpdateRow(node_id=row.id, automatic=False, history=[])
            if request:
                db.add(state)
        jobs = recent(state)
        capable = bool(pkg and (row.metrics or {}).get("update_pin") == pkg["pin"])
        ready = (available(row, pkg) and _node_status(row.last_seen, offline_after) == "online"
                 and not (jobs and jobs[0]["status"] in ACTIVE))
        if request:
            if request.automatic is False:
                state.automatic = False
            elif not capable or request.digest != pkg["digest"]:
                raise HTTPException(409, "Release or agent changed")
            elif request.automatic is True:
                state.automatic = True
            elif ready:
                enqueue(state, row, pkg, False)
            else:
                raise HTTPException(409, "Agent not ready")
        agents.append(dict(id=row.id, capable=capable, ready=ready, automatic=state.automatic,
                           version=row.agent_version, history=recent(state)))
    if request:
        await db.commit()
    return dict(version=pkg and pkg["version"], digest=pkg and pkg["digest"], agents=agents)
