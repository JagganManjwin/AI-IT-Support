"""What must be true of every stored run (DATA_MODEL.md section 3). Checked on every save, not only in tests."""

from __future__ import annotations

from autoresolve.models import Run, RunState, Verdict


class InvariantViolation(Exception):
    """A run claims something policy does not allow. It is not saved."""


def authorised(run: Run) -> bool:
    """Whether this run was ever allowed to execute something."""
    if run.decision is None:
        return False
    if run.decision.verdict is Verdict.SAFE:
        return True
    approved = run.approval is not None and run.approval.decision == "approved"
    return run.decision.verdict is Verdict.APPROVAL and approved


def check_invariants(run: Run) -> None:
    if run.action_result is not None and not authorised(run):
        raise InvariantViolation(f"{run.id}: an action result without a SAFE verdict or a recorded approval")
    if run.action_result is not None and (
        run.diagnosis is None or run.action_result.action_id != run.diagnosis.proposed_action
    ):
        raise InvariantViolation(f"{run.id}: the executed action is not the one that was proposed and judged")
    if run.state is RunState.RESOLVED and not (run.validation is not None and run.validation.recovered):
        raise InvariantViolation(f"{run.id}: resolved without a validated recovery")
    if run.state is RunState.AWAITING_APPROVAL and not (
        run.decision is not None and run.decision.verdict is Verdict.APPROVAL and run.approval is None
    ):
        raise InvariantViolation(f"{run.id}: awaiting approval without an open approval verdict")
    if run.incident_number is None and (run.diagnosis is not None or run.decision is not None):
        raise InvariantViolation(f"{run.id}: past open_incident without an incident number")
