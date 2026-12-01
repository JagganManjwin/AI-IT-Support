"""Workflow state and the stage names shared by the audit trail and the console's stepper."""

from __future__ import annotations

from typing import TypedDict

from autoresolve.models import Run, TelemetrySnapshot


class Stage:
    """The target architecture's boxes, in order."""

    INTAKE = "Intake"
    TELEMETRY = "Endpoint telemetry"
    INCIDENT = "Incident"
    KNOWLEDGE = "Knowledge"
    DIAGNOSIS = "Diagnosis"
    GOVERNANCE = "Governance"
    APPROVAL = "Approval"
    ACTION = "Remote action"
    VALIDATION = "Validation"
    OUTCOME = "Outcome"


STAGES: tuple[str, ...] = (
    Stage.INTAKE,
    Stage.TELEMETRY,
    Stage.INCIDENT,
    Stage.KNOWLEDGE,
    Stage.DIAGNOSIS,
    Stage.GOVERNANCE,
    Stage.APPROVAL,
    Stage.ACTION,
    Stage.VALIDATION,
    Stage.OUTCOME,
)


class WorkflowState(TypedDict, total=False):
    run: Run  # the typed record, saved after every node
    telemetry: TelemetrySnapshot
    route: str  # set by routing nodes
    reason: str  # why the case is being escalated
