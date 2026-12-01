"""Runs and approvals. Handlers are plain functions, so FastAPI runs the workflow in its threadpool."""

from __future__ import annotations

from fastapi import APIRouter

from autoresolve.api.deps import Limit, ServicesDep
from autoresolve.api.schemas import ApproveRequest, RejectRequest, RunListItem, StartRunRequest
from autoresolve.endpoint.simulator import UnknownScenario
from autoresolve.models import Approval, AuditEvent, Run, RunState, Verdict

router = APIRouter(prefix="/runs")


@router.post("")
def start_run(body: StartRunRequest, services: ServicesDep) -> Run:
    if body.scenario_id is not None and body.scenario_id not in services.config.scenarios:
        raise UnknownScenario(body.scenario_id)
    return services.intake.run_headless(body.device_id, body.complaint, body.clarification, body.scenario_id)


@router.get("")
def list_runs(
    services: ServicesDep, state: RunState | None = None, verdict: Verdict | None = None, limit: Limit = 100
) -> list[RunListItem]:
    return [RunListItem.of(run) for run in services.runs.list_recent(state=state, verdict=verdict, limit=limit)]


@router.get("/{run_id}")
def get_run(run_id: str, services: ServicesDep) -> Run:
    return services.runs.get(run_id)


@router.post("/{run_id}/approve")
def approve_run(run_id: str, body: ApproveRequest, services: ServicesDep) -> Run:
    return services.runner.resume(run_id, Approval(approver=body.approver, decision="approved", comment=body.comment))


@router.post("/{run_id}/reject")
def reject_run(run_id: str, body: RejectRequest, services: ServicesDep) -> Run:
    return services.runner.resume(run_id, Approval(approver=body.approver, decision="rejected", comment=body.comment))


@router.get("/{run_id}/audit")
def run_audit(run_id: str, services: ServicesDep) -> list[AuditEvent]:
    services.runs.get(run_id)
    return services.audit.for_run(run_id)
