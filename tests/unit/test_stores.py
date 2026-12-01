"""Runs, audit and sessions: invariants on save, one-time approval and submission, device history."""

from __future__ import annotations

import threading
from datetime import timedelta
from typing import Any

import pytest
from helpers import NOW, build_diagnosis, build_issue

from autoresolve.invariants import InvariantViolation
from autoresolve.models import (
    ActionResult,
    Approval,
    AuditEvent,
    GovernanceDecision,
    Run,
    RunState,
    ValidationResult,
    Verdict,
)
from autoresolve.store.audit_repo import AuditRepo
from autoresolve.store.db import Database
from autoresolve.store.runs_repo import NotAwaitingApproval, RunNotFound, RunsRepo
from autoresolve.store.sessions_repo import IntakeSession, SessionConflict, SessionNotFound, SessionsRepo

APPROVED = Approval(approver="Sam", decision="approved")
REJECTED = Approval(approver="Sam", decision="rejected", comment="no")


def decision(verdict: Verdict) -> GovernanceDecision:
    return GovernanceDecision(verdict=verdict, risk="low", rules_fired=[], rules_evaluated=16)


def action(status: str = "succeeded", at: Any = NOW, action_id: str = "flush_dns") -> ActionResult:
    return ActionResult.model_validate(
        {"action_id": action_id, "params": {}, "status": status, "output": "x", "executed_at": at}
    )


def validation(recovered: bool) -> ValidationResult:
    return ValidationResult(recovered=recovered, checks=[], telemetry={})


def make_run(run_id: str = "run-1", **overrides: Any) -> Run:
    values: dict[str, Any] = {
        "id": run_id,
        "device_id": "LT-0142",
        "issue": build_issue(),
        "incident_number": "INC0010001",
        "diagnosis": build_diagnosis(),
        "decision": decision(Verdict.SAFE),
    }
    return Run.model_validate({**values, **overrides})


def waiting_run(run_id: str = "run-1") -> Run:
    return make_run(run_id, decision=decision(Verdict.APPROVAL), state=RunState.AWAITING_APPROVAL)


@pytest.fixture
def db() -> Database:
    return Database(":memory:")


@pytest.fixture
def runs(db: Database) -> RunsRepo:
    return RunsRepo(db, clock=lambda: NOW)


# ---------------------------------------------------------------- invariants


@pytest.mark.parametrize(
    "overrides",
    [
        {"decision": decision(Verdict.BLOCKED), "action_result": action()},
        {"decision": decision(Verdict.BLOCKED), "action_result": action(), "approval": APPROVED},
        {"decision": decision(Verdict.APPROVAL), "action_result": action()},
        {"decision": decision(Verdict.APPROVAL), "action_result": action(), "approval": REJECTED},
        {"decision": None, "action_result": action()},
        {"action_result": action(action_id="reboot_device")},
        {"action_result": action(), "diagnosis": None},
        {"state": RunState.RESOLVED},
        {"state": RunState.RESOLVED, "validation": validation(False)},
        {"state": RunState.AWAITING_APPROVAL},
        {"state": RunState.AWAITING_APPROVAL, "decision": None},
        {"state": RunState.AWAITING_APPROVAL, "decision": decision(Verdict.APPROVAL), "approval": APPROVED},
        {"incident_number": None},
    ],
)
def test_invalid_runs_are_never_saved(runs: RunsRepo, overrides: dict[str, Any]) -> None:
    with pytest.raises(InvariantViolation):
        runs.save(make_run(**overrides))
    with pytest.raises(RunNotFound):
        runs.get("run-1")


@pytest.mark.parametrize(
    "overrides",
    [
        {"action_result": action(), "validation": validation(True), "state": RunState.RESOLVED},
        {"decision": decision(Verdict.APPROVAL), "approval": APPROVED, "action_result": action()},
        {"decision": decision(Verdict.APPROVAL), "state": RunState.AWAITING_APPROVAL},
        {"decision": decision(Verdict.BLOCKED), "state": RunState.ESCALATED},
        {"incident_number": None, "diagnosis": None, "decision": None},
    ],
)
def test_valid_runs_round_trip(runs: RunsRepo, overrides: dict[str, Any]) -> None:
    run = make_run(**overrides)
    runs.save(run)
    assert runs.get("run-1") == run
    assert run.updated_at == NOW


# ---------------------------------------------------------------- runs


def test_saving_again_updates(runs: RunsRepo) -> None:
    run = make_run()
    runs.save(run)
    run.outcome_note = "changed"
    runs.save(run)
    assert len(runs.list_recent()) == 1
    assert runs.get("run-1").outcome_note == "changed"


def test_list_filters_and_orders(runs: RunsRepo) -> None:
    runs.save(make_run("a", created_at=NOW))
    runs.save(waiting_run("b").model_copy(update={"created_at": NOW + timedelta(minutes=1)}))
    runs.save(
        make_run(
            "c",
            created_at=NOW + timedelta(minutes=2),
            decision=decision(Verdict.BLOCKED),
            state=RunState.ESCALATED,
        )
    )
    assert [r.id for r in runs.list_recent()] == ["c", "b", "a"]
    assert [r.id for r in runs.list_recent(limit=2)] == ["c", "b"]
    assert [r.id for r in runs.list_recent(limit=None)] == ["c", "b", "a"]
    assert [r.id for r in runs.list_recent(state=RunState.AWAITING_APPROVAL)] == ["b"]
    assert [r.id for r in runs.list_recent(verdict=Verdict.BLOCKED)] == ["c"]
    assert runs.list_recent(state=RunState.ESCALATED, verdict=Verdict.SAFE) == []


def test_approval_is_recorded_once(runs: RunsRepo) -> None:
    runs.save(waiting_run())
    run = runs.record_approval("run-1", APPROVED)
    assert (run.state, run.approval) == (RunState.RUNNING, APPROVED)
    with pytest.raises(NotAwaitingApproval, match="running"):
        runs.record_approval("run-1", REJECTED)
    assert runs.get("run-1").approval == APPROVED


def test_approval_of_unknown_run(runs: RunsRepo) -> None:
    with pytest.raises(RunNotFound):
        runs.record_approval("nope", APPROVED)


def test_simultaneous_approvals_have_one_winner(runs: RunsRepo) -> None:
    runs.save(waiting_run())
    outcomes: list[str] = []
    barrier = threading.Barrier(8)

    def decide() -> None:
        barrier.wait()
        try:
            runs.record_approval("run-1", APPROVED)
            outcomes.append("won")
        except NotAwaitingApproval:
            outcomes.append("lost")

    threads = [threading.Thread(target=decide) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(outcomes) == ["lost"] * 7 + ["won"]


def test_device_history_counts_safe_executions_and_failures(runs: RunsRepo) -> None:
    runs.save(make_run("ok", action_result=action(), validation=validation(True)))
    runs.save(make_run("unrecovered", action_result=action(), validation=validation(False)))
    runs.save(make_run("failed", action_result=action("failed")))
    runs.save(make_run("declined", action_result=action("rejected")))
    runs.save(make_run("approved", decision=decision(Verdict.APPROVAL), approval=APPROVED, action_result=action()))
    runs.save(make_run("old", action_result=action("failed", NOW - timedelta(hours=24, seconds=1))))
    runs.save(make_run("elsewhere", device_id="LT-0217", action_result=action()))
    runs.save(make_run("none"))
    history = runs.device_history("LT-0142", NOW)
    assert (history.auto_actions_24h, history.failed_actions_24h) == (3, ["flush_dns"])
    later = runs.device_history("LT-0142", NOW + timedelta(hours=25))
    assert (later.auto_actions_24h, later.failed_actions_24h) == (0, [])


# ---------------------------------------------------------------- audit


def test_audit_keeps_order_and_data(db: Database) -> None:
    audit = AuditRepo(db)
    events = [
        AuditEvent(run_id="r", stage=stage, actor="x", message="m", data={"n": {"deep": [1]}})
        for stage in ("Intake", "Governance", "Outcome")
    ]
    for event in events:
        audit.append(event)
    audit.append(AuditEvent(run_id="other", stage="Intake", actor="x", message="m"))
    assert audit.for_run("r") == events
    assert [e.run_id for e in audit.recent(limit=2)] == ["other", "r"]
    assert [e.stage for e in audit.recent(stage="Governance")] == ["Governance"]


# ---------------------------------------------------------------- sessions


def test_session_submits_once(db: Database) -> None:
    sessions = SessionsRepo(db)
    session = IntakeSession(id="s", device_id="LT-0142", status="gathering", turns=[])
    sessions.save(session)
    with pytest.raises(SessionConflict, match="gathering"):
        sessions.claim_for_submission("s")
    session.status = "ready"
    sessions.save(session)
    assert sessions.claim_for_submission("s").status == "submitted"
    with pytest.raises(SessionConflict, match="submitted"):
        sessions.claim_for_submission("s")


def test_unknown_session(db: Database) -> None:
    sessions = SessionsRepo(db)
    with pytest.raises(SessionNotFound):
        sessions.get("nope")
    with pytest.raises(SessionNotFound):
        sessions.claim_for_submission("nope")
