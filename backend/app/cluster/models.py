"""Models for the Multi-Node Cluster control plane (Phase 9)."""
from __future__ import annotations

from datetime import datetime
import re
from typing import Literal
from pydantic import BaseModel, Field, field_validator, model_validator

NodeStatus = str  # online | offline | pending
SSH_HOST_PATTERN = r"^[A-Za-z0-9:][A-Za-z0-9.:%_-]*$"


class Deployment(BaseModel):
    id: str
    node_id: str
    version: int
    config_hash: str
    status: str  # pending | applied | failed
    created_at: datetime
    message: str = ""
    findings_summary: dict[str, int] = Field(default_factory=dict)


class Node(BaseModel):
    latest_deployment: Deployment | None = None
    id: str
    name: str
    address: str
    labels: dict[str, str] = Field(default_factory=dict)
    status: NodeStatus = "pending"
    enrolled_at: datetime
    last_seen: datetime | None = None
    agent_version: str | None = None
    haproxy_version: str | None = None
    config_hash: str | None = None
    pending_version: int | None = None
    applied_version: int | None = None
    metrics: dict = Field(default_factory=dict)
    deploy_status: str = "pending"  # pending | deploying | deployed | failed
    service_status: str = "unknown"  # running | stopped | unknown
    last_action_result: dict | None = None
    ssh_host: str | None = None


class EnrollInput(BaseModel):
    # Name/address are optional: for an SSH enrollment the host itself is used.
    name: str | None = None
    address: str | None = None
    labels: dict[str, str] = Field(default_factory=dict)
    ssh_host: str | None = Field(default=None, pattern=SSH_HOST_PATTERN)
    ssh_user: str | None = Field(default=None, pattern=r"^[A-Za-z_][A-Za-z0-9_-]*[$]?$")
    # Optional. Without it the agent is installed with SSH key auth (sudo -n for non-root).
    ssh_password: str | None = None
    auto_deploy: bool = False
    manage_mode: Literal["auto", "systemd", "docker"] = "auto"

    @field_validator("ssh_host", mode="before")
    @classmethod
    def normalize_ssh_host(cls, value):
        return (value.strip() or None) if isinstance(value, str) else value

    @model_validator(mode="after")
    def default_ssh_host(self):
        if self.auto_deploy and self.ssh_host is None:
            host = (self.address or "").strip()
            if not re.fullmatch(SSH_HOST_PATTERN, host):
                raise ValueError("Address must be a valid SSH hostname or IP for auto-install")
            self.ssh_host = host
        if self.address is None:
            if self.ssh_host is None:
                raise ValueError("ssh_host or address is required")
            self.address = self.ssh_host
        if not self.name:
            self.name = self.address
        return self


class EnrollResponse(BaseModel):
    node: Node
    token: str  # shown once; the server only stores a hash



class DeployInput(BaseModel):
    content: str
    node_ids: list[str] | None = None
    selector: dict[str, str] | None = None  # label match, e.g. {"role": "edge"}
    validate_config: bool = True
    # auxiliary files to write on the target before applying: path -> base64
    files: dict[str, str] = Field(default_factory=dict)


class DeployResult(BaseModel):
    deployments: list[Deployment] = Field(default_factory=list)
    skipped: list[str] = Field(default_factory=list)  # node ids that failed validation


class DeployCheckInput(BaseModel):
    content: str
    provided_files: list[str] = Field(default_factory=list)  # paths already in hand


class DeployCheck(BaseModel):
    """Pre-deploy lint: which external files the config needs, and warnings."""
    file_refs: list[str] = Field(default_factory=list)     # all referenced paths
    provided: list[str] = Field(default_factory=list)      # refs we can ship
    missing: list[str] = Field(default_factory=list)       # refs we don't have
    warnings: list[str] = Field(default_factory=list)
    findings_summary: dict[str, int] = Field(default_factory=dict)


class DeploymentFailure(BaseModel):
    version: int = Field(gt=0)
    message: str = Field(max_length=800)


class HeartbeatInput(BaseModel):
    deployment_failure: DeploymentFailure | None = None
    agent_version: str | None = None
    haproxy_version: str | None = None
    config_version: int | None = None  # version the agent currently runs
    config_hash: str | None = None
    metrics: dict = Field(default_factory=dict)
    last_action: dict | None = None  # result of previous action {type, ok, error|output}
    service_status: str | None = None  # running | stopped


class HeartbeatResult(BaseModel):
    update_ack: str | None = None
    agent_update: dict | None = None
    desired_version: int | None = None
    desired_config: str | None = None  # populated only when the agent is behind
    desired_files: dict | None = None  # path -> base64; null value removes a previously managed file
    action: dict | None = None  # pending action {type, params} for the agent to execute


class NodeAction(BaseModel):
    """Admin-triggered action for a specific node."""
    type: str  # restart | stop | start | cert-list | cert-upload | cert-delete
    params: dict = Field(default_factory=dict)


class ClusterOverview(BaseModel):
    total: int = 0
    online: int = 0
    offline: int = 0
    pending: int = 0
    pending_deploys: int = 0
    haproxy_versions: dict[str, int] = Field(default_factory=dict)
    agent_versions: dict[str, int] = Field(default_factory=dict)
    distinct_config_hashes: int = 0  # >1 ⇒ configuration drift across the fleet
