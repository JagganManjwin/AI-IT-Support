"""Request bodies and thin response wrappers. Everything else is a model from DATA_MODEL.md."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

from autoresolve.governance.policy import Policy
from autoresolve.models import Device, IntakeReply, Run, RunState, TelemetrySnapshot, Verdict
from autoresolve.store.sessions_repo import IntakeSession

Message = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Comment = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]
RequiredComment = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
Status = Literal["ok", "warn", "crit"]


class RequestBody(BaseModel):
    """Unknown fields are rejected, so a client cannot believe it set something that was ignored."""

    model_config = ConfigDict(extra="forbid")


class InjectRequest(RequestBody):
    device_id: str | None = None


class StartSessionRequest(RequestBody):
    device_id: str
    message: Message
    scenario_id: str | None = None


class SessionMessageRequest(RequestBody):
    message: Message


class StartRunRequest(RequestBody):
    device_id: str
    complaint: Message
    clarification: Message | None = None
    scenario_id: str | None = None


class ApproveRequest(RequestBody):
    approver: Name
    comment: Comment = ""


class RejectRequest(RequestBody):
    approver: Name
    comment: RequiredComment


class Health(BaseModel):
    status: Literal["ok"]
    llm_provider: str
    llm_model: str | None
    itsm_backend: str
    itsm_url: str | None
    version: str


class DeviceHealth(BaseModel):
    cpu: Status
    disk: Status
    network: Status
    services: Status


class FleetItem(BaseModel):
    device: Device
    telemetry: TelemetrySnapshot
    health: DeviceHealth
    active_scenario: str | None  # for the scenario lab; agents never see this endpoint


class ResetResponse(BaseModel):
    device_id: str
    active_scenario: str | None


class InjectResponse(BaseModel):
    device_id: str
    scenario_id: str
    complaint: str
    clarification_answer: str


class SessionResponse(BaseModel):
    session: IntakeSession
    reply: IntakeReply


class RunListItem(BaseModel):
    id: str
    created_at: datetime
    updated_at: datetime
    device_id: str
    user: str
    scenario_id: str | None
    state: RunState
    symptom: str
    category: str
    proposed_action: str | None
    verdict: Verdict | None
    incident_number: str | None

    @classmethod
    def of(cls, run: Run) -> RunListItem:
        return cls(
            id=run.id,
            created_at=run.created_at,
            updated_at=run.updated_at,
            device_id=run.device_id,
            user=run.issue.caller,
            scenario_id=run.scenario_id,
            state=run.state,
            symptom=run.issue.symptom,
            category=run.diagnosis.category if run.diagnosis else run.issue.category,
            proposed_action=run.diagnosis.proposed_action if run.diagnosis else None,
            verdict=run.decision.verdict if run.decision else None,
            incident_number=run.incident_number,
        )


class RuleInfo(BaseModel):
    id: str
    name: str
    effect: Verdict
    enabled: bool
    can_disable: bool


class PolicyResponse(BaseModel):
    policy: Policy
    rules: list[RuleInfo]


def device_health(telemetry: TelemetrySnapshot) -> DeviceHealth:
    """Colours for the console only. Governance uses preconditions, never these."""
    network_down = not telemetry.dns_ok or not telemetry.vpn_connected or telemetry.packet_loss_pct >= 10
    stopped = [name for name, status in telemetry.services.items() if status == "stopped"]
    return DeviceHealth(
        cpu=_band(telemetry.cpu_pct, warn=70, crit=85),
        disk=_band(-telemetry.disk_free_pct, warn=-15, crit=-10),
        network="crit" if network_down else _band(telemetry.packet_loss_pct, warn=2, crit=10),
        services="crit" if stopped else "ok",
    )


def _band(value: float, *, warn: float, crit: float) -> Status:
    if value > crit:
        return "crit"
    return "warn" if value > warn else "ok"
