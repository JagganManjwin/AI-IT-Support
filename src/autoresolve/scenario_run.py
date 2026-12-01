"""Run one scenario and compare it with its expectation. Shared by demo, tests and eval."""

from __future__ import annotations

from typing import Literal

from autoresolve.endpoint.scenarios import ScenarioSpec
from autoresolve.models import Approval, Run, RunState, Verdict
from autoresolve.services import Services

APPROVER = "Demo approver"


def run_scenario(
    services: Services,
    spec: ScenarioSpec,
    *,
    decision: Literal["approved", "rejected"] | None = "approved",
    device_id: str | None = None,
    complaint: str | None = None,
    inject: bool = True,
) -> Run:
    """Inject, converse, run, and decide any approval. `decision=None` leaves the run waiting."""
    device = device_id or spec.default_device
    if inject:
        services.fleet.inject(spec.id, device)
    run = services.intake.run_headless(device, complaint or spec.complaint, spec.clarification_answer, spec.id)
    if run.state is RunState.AWAITING_APPROVAL and decision is not None:
        comment = "Reviewed evidence and rules" if decision == "approved" else "Not now"
        run = services.runner.resume(run.id, Approval(approver=APPROVER, decision=decision, comment=comment))
    return run


def mismatches(spec: ScenarioSpec, run: Run) -> list[str]:
    """Every way the run differs from what the acceptance matrix says."""
    expected = spec.expected
    diagnosis, decision = run.diagnosis, run.decision
    actual = {
        "category": diagnosis.category if diagnosis else None,
        "action": diagnosis.proposed_action if diagnosis else None,
        "params": diagnosis.action_params if diagnosis else None,
        "verdict": decision.verdict if decision else None,
        "rules": [r.rule_id for r in decision.rules_fired] if decision else None,
        "needs_approval": decision is not None and decision.verdict is Verdict.APPROVAL,
        "outcome": run.state.value,
    }
    return [
        f"{name}: expected {getattr(expected, name)}, got {value}"
        for name, value in actual.items()
        if getattr(expected, name) != value
    ]
