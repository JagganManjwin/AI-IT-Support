# Data model — AutoResolve

These are the typed contracts between stages. Implement them in `src/autoresolve/models.py` (core) and the
module noted for each supporting type. Field names are part of the contract: the API, the UI, the audit log and
the eval harness all depend on them. Add fields if you need to, but don't rename or remove any.

## 1. Core models (`models.py`)

Use this as the starting implementation.

```python
"""Domain models shared across the pipeline.

Every stage of the architecture exchanges one of these typed objects, so each stage can be
tested, replaced or audited on its own.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------- fleet & telemetry


class Device(BaseModel):
    id: str
    hostname: str
    user: str
    email: str
    department: str
    model: str
    os: str
    criticality: Literal["standard", "executive", "critical"] = "standard"


class ProcessInfo(BaseModel):
    name: str
    cpu_pct: float
    mem_mb: float


class TelemetrySnapshot(BaseModel):
    device_id: str
    collected_at: datetime = Field(default_factory=utcnow)
    cpu_pct: float
    mem_pct: float
    disk_total_gb: float
    disk_free_gb: float
    disk_free_pct: float
    temp_cache_gb: float
    top_processes: list[ProcessInfo]
    services: dict[str, Literal["running", "stopped"]]
    dns_ok: bool
    dns_latency_ms: float
    network_latency_ms: float
    packet_loss_pct: float
    vpn_connected: bool
    uptime_hours: float
    app_crashes_24h: dict[str, int] = Field(default_factory=dict)

    def compact(self) -> dict[str, Any]:
        """A token-efficient view for prompts and audit records."""
        return {
            "cpu_pct": self.cpu_pct,
            "mem_pct": self.mem_pct,
            "disk_free_pct": self.disk_free_pct,
            "disk_free_gb": self.disk_free_gb,
            "temp_cache_gb": self.temp_cache_gb,
            "top_processes": [p.model_dump() for p in self.top_processes[:5]],
            "services": self.services,
            "dns_ok": self.dns_ok,
            "dns_latency_ms": self.dns_latency_ms,
            "network_latency_ms": self.network_latency_ms,
            "packet_loss_pct": self.packet_loss_pct,
            "vpn_connected": self.vpn_connected,
            "uptime_hours": self.uptime_hours,
            "app_crashes_24h": self.app_crashes_24h,
        }


# ---------------------------------------------------------------- intake


class ChatTurn(BaseModel):
    role: Literal["employee", "agent"]
    text: str
    at: datetime = Field(default_factory=utcnow)


class IssueSummary(BaseModel):
    device_id: str
    caller: str
    symptom: str = Field(description="One-line restatement of the problem in the employee's terms")
    category: Literal["performance", "storage", "printing", "network", "vpn", "application", "security", "other"]
    urgency: Literal["low", "medium", "high"]
    details: str = Field(description="Facts gathered during intake, including answers to clarifying questions")
    employee_request: str | None = Field(
        default=None, description="A specific action the employee asked for, if any (e.g. 'reinstall Windows')"
    )


class IntakeReply(BaseModel):
    """What the intake agent returns on each conversational turn."""

    ready: bool
    reply: str = Field(description="Message shown to the employee")
    summary: IssueSummary | None = None


# ---------------------------------------------------------------- context & diagnosis


class KnowledgeHit(BaseModel):
    id: str
    title: str
    action_id: str | None
    score: float
    excerpt: str


class SimilarIncident(BaseModel):
    number: str
    short_description: str
    category: str
    resolution_action: str | None
    outcome: Literal["resolved", "escalated"]
    score: float


class Evidence(BaseModel):
    metric: str = Field(description="Telemetry field the claim rests on, e.g. disk_free_pct or service:Spooler")
    observed: Any = Field(description="Value read from telemetry")
    interpretation: str


class Diagnosis(BaseModel):
    root_cause: str
    category: str
    confidence: float = Field(ge=0, le=1)
    evidence: list[Evidence]
    proposed_action: str | None = Field(description="Action id from the catalog, or null if none fits")
    action_params: dict[str, str] = Field(default_factory=dict)
    kb_refs: list[str] = Field(default_factory=list)
    reasoning: str


# ---------------------------------------------------------------- governance


class Verdict(str, Enum):
    SAFE = "SAFE_FOR_AUTOMATION"
    APPROVAL = "HUMAN_APPROVAL_REQUIRED"
    BLOCKED = "AUTOMATION_BLOCKED"


VERDICT_SEVERITY = {Verdict.SAFE: 0, Verdict.APPROVAL: 1, Verdict.BLOCKED: 2}


class RuleResult(BaseModel):
    rule_id: str
    name: str
    effect: Verdict
    reason: str


class GovernanceDecision(BaseModel):
    verdict: Verdict
    risk: str | None
    rules_fired: list[RuleResult]
    rules_evaluated: int
    decided_at: datetime = Field(default_factory=utcnow)

    @property
    def summary(self) -> str:
        if not self.rules_fired:
            return "All policy checks passed."
        return "; ".join(f"{r.rule_id} {r.reason}" for r in self.rules_fired)


# ---------------------------------------------------------------- execution & validation


class ActionResult(BaseModel):
    action_id: str
    params: dict[str, str]
    status: Literal["succeeded", "failed", "rejected"]
    output: str
    executed_at: datetime = Field(default_factory=utcnow)


class CheckResult(BaseModel):
    metric: str
    op: str
    expected: Any
    observed: Any
    passed: bool


class ValidationResult(BaseModel):
    recovered: bool
    checks: list[CheckResult]
    telemetry: dict[str, Any]


# ---------------------------------------------------------------- runs & audit


class RunState(str, Enum):
    RUNNING = "running"
    AWAITING_APPROVAL = "awaiting_approval"
    RESOLVED = "resolved"
    ESCALATED = "escalated"


class Approval(BaseModel):
    approver: str
    decision: Literal["approved", "rejected"]
    comment: str = ""
    at: datetime = Field(default_factory=utcnow)


class AuditEvent(BaseModel):
    run_id: str
    at: datetime = Field(default_factory=utcnow)
    stage: str
    actor: str
    message: str
    data: dict[str, Any] = Field(default_factory=dict)


class Run(BaseModel):
    id: str
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    device_id: str
    scenario_id: str | None = None
    state: RunState = RunState.RUNNING
    issue: IssueSummary
    telemetry: dict[str, Any] | None = None
    incident_number: str | None = None
    knowledge: list[KnowledgeHit] = Field(default_factory=list)
    similar_incidents: list[SimilarIncident] = Field(default_factory=list)
    diagnosis: Diagnosis | None = None
    decision: GovernanceDecision | None = None
    approval: Approval | None = None
    action_result: ActionResult | None = None
    validation: ValidationResult | None = None
    outcome_note: str | None = None
```

## 2. Supporting types

### 2.1 Catalog and policy (`governance/catalog.py`, `governance/policy.py`)

```python
class Check(BaseModel):
    metric: str                      # may contain {param} placeholders, e.g. "service:{service}"
    op: Literal["<", "<=", ">", ">=", "==", "!="]
    value: float | bool | str

class ParamSpec(BaseModel):
    required: bool = True
    allowed: list[str] | None = None     # if set, the value must be one of these
    protected: list[str] | None = None   # if the value is one of these -> BLOCKED (G-03)

class ActionSpec(BaseModel):
    id: str
    title: str
    description: str
    risk: Literal["low", "medium", "high", "prohibited"]
    user_impact: str
    params: dict[str, ParamSpec] = {}
    preconditions: list[Check] = []
    success_checks: list[Check] = []

class Policy(BaseModel):
    min_confidence_any: float
    min_confidence_auto: float
    min_historical_success_rate: float
    min_historical_sample: int
    max_auto_actions_per_device_24h: int
    approval_required_for: list[str]            # device criticality levels
    change_freeze_enabled: bool
    change_freeze_reason: str = ""
    disabled_rules: list[str] = []
```

### 2.2 Governance context (`governance/engine.py`)

All inputs are gathered **before** evaluation, so the engine stays pure.

```python
class DeviceHistory(BaseModel):
    auto_actions_24h: int                 # SAFE-verdict executions on this device in the last 24 h
    failed_actions_24h: list[str]         # action ids whose validation failed on this device in the last 24 h

class GovernanceContext(BaseModel):
    diagnosis: Diagnosis
    device: Device
    telemetry: TelemetrySnapshot
    catalog: dict[str, ActionSpec]
    policy: Policy
    historical_success: tuple[float, int] | None   # (rate, sample size) for proposed action + category
    device_history: DeviceHistory
```

### 2.3 Scenarios (`endpoint/scenarios.py`)

```python
class ScenarioSpec(BaseModel):
    id: str
    title: str
    description: str
    default_device: str
    complaint: str                       # what the employee types first
    clarification_answer: str            # what the employee answers to the first clarifying question
    faults: dict[str, Any]               # applied to DeviceState (see SCENARIOS.md)
    expected: ScenarioExpectation

class ScenarioExpectation(BaseModel):
    category: str
    action: str | None
    params: dict[str, str] = {}
    verdict: Verdict
    rules: list[str]                     # rule ids that must fire (others may fire too only if listed in SCENARIOS.md)
    outcome: Literal["resolved", "escalated"]
    needs_approval: bool
```

### 2.4 Intake session (`store/sessions_repo.py`)

```python
class IntakeSession(BaseModel):
    id: str
    device_id: str
    status: Literal["gathering", "ready", "submitted"]
    turns: list[ChatTurn]
    questions_asked: int = 0              # hard cap: 2
    summary: IssueSummary | None = None
    run_id: str | None = None
    scenario_id: str | None = None        # set when the session was started from the scenario lab
```

## 3. Invariants (enforce them in code and test them)

1. `Run.action_result` is set only if `decision.verdict == SAFE`, or `decision.verdict == APPROVAL` and
   `approval.decision == "approved"`.
2. `Run.state == resolved` implies `validation.recovered is True`.
3. `Run.state == awaiting_approval` implies `decision.verdict == APPROVAL` and `approval is None`.
4. `Diagnosis.proposed_action`, if set, is a catalog id. Anything else is blocked by G-01 and never executed.
5. Every run has an `incident_number` after `open_incident`.
6. Every state change produces at least one `AuditEvent`.
