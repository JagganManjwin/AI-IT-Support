"""The acceptance matrix, the extra behaviour tests, and what happens when parts of the system fail."""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from helpers import CONFIG, build_diagnosis

from autoresolve.config_files import load_config
from autoresolve.endpoint.scenarios import ScenarioSpec
from autoresolve.governance.engine import GovernanceContext, GovernanceEngine
from autoresolve.invariants import check_invariants
from autoresolve.itsm.base import ITSMError
from autoresolve.llm.base import LLMCall, LLMError
from autoresolve.models import Approval, Run, RunState, Verdict
from autoresolve.scenario_run import mismatches, run_scenario
from autoresolve.services import Services, build_services
from autoresolve.settings import Settings
from autoresolve.store.runs_repo import NotAwaitingApproval
from autoresolve.store.sessions_repo import SessionConflict
from autoresolve.workflow.state import STAGES, Stage

CONFIGURED = load_config(CONFIG)
SCENARIOS = CONFIGURED.scenarios
Build = Callable[..., Services]


def rules(run: Run) -> list[str]:
    assert run.decision is not None
    return [r.rule_id for r in run.decision.rules_fired]


def verdict(run: Run) -> Verdict:
    assert run.decision is not None
    return run.decision.verdict


def assert_sound(services: Services, run: Run) -> None:
    """Invariants, persistence and audit: true after every run, however it ended."""
    check_invariants(run)
    assert services.runs.get(run.id) == run
    stages = [event.stage for event in services.audit.for_run(run.id)]
    assert set(stages) <= set(STAGES)
    assert stages[0] == Stage.INTAKE
    if run.state in (RunState.RESOLVED, RunState.ESCALATED):
        assert stages[-1] in (Stage.OUTCOME, Stage.INCIDENT)
        assert Stage.OUTCOME in stages


# ---------------------------------------------------------------- acceptance matrix


def test_acceptance_matrix_in_order_on_one_database(services: Services) -> None:
    """SCENARIOS.md section 3: fresh database, scenarios in order, exact rules."""
    for spec in SCENARIOS.values():
        run = run_scenario(services, spec)
        assert mismatches(spec, run) == [], spec.id
        assert_sound(services, run)


@pytest.mark.parametrize("spec", SCENARIOS.values(), ids=lambda s: s.id)
def test_each_scenario_alone(services: Services, spec: ScenarioSpec) -> None:
    run = run_scenario(services, spec)
    assert mismatches(spec, run) == []
    assert (run.action_result is None) is (verdict(run) is Verdict.BLOCKED)
    assert (run.approval is not None) is spec.expected.needs_approval
    assert run.incident_number is not None
    assert run.incident_number.startswith("INC")
    incident = services.itsm.get(run.incident_number)
    assert incident["state"] == run.state.value
    assert_sound(services, run)


@pytest.mark.parametrize("spec", SCENARIOS.values(), ids=lambda s: s.id)
def test_blocked_runs_leave_the_device_untouched(services: Services, spec: ScenarioSpec) -> None:
    services.fleet.inject(spec.id)
    before = services.fleet.snapshot(spec.default_device)
    run = run_scenario(services, spec, inject=False)
    changed = services.fleet.snapshot(spec.default_device) != before
    assert changed is (verdict(run) is not Verdict.BLOCKED)


@pytest.mark.parametrize(
    ("scenario_id", "stages"),
    [
        ("disk_temp_bloat", [s for s in STAGES if s != Stage.APPROVAL]),
        ("runaway_process", list(STAGES)),
        (
            "security_agent_disable_request",
            [s for s in STAGES if s not in (Stage.APPROVAL, Stage.ACTION, Stage.VALIDATION)],
        ),
    ],
)
def test_every_stage_is_audited_in_order(services: Services, scenario_id: str, stages: list[str]) -> None:
    run = run_scenario(services, SCENARIOS[scenario_id])
    seen = list(dict.fromkeys(event.stage for event in services.audit.for_run(run.id)))
    assert seen == stages


def test_decision_can_be_reproduced_from_the_audit_record(services: Services) -> None:
    run = run_scenario(services, SCENARIOS["runaway_process"])
    event = next(e for e in services.audit.for_run(run.id) if e.stage == Stage.GOVERNANCE)
    ctx = GovernanceContext.model_validate(event.data["inputs"])
    again = GovernanceEngine(ctx.catalog, ctx.policy).evaluate(ctx)
    assert again.model_dump(mode="json") == event.data["decision"]


def test_incident_carries_the_story(services: Services) -> None:
    run = run_scenario(services, SCENARIOS["runaway_process"])
    notes = [n["text"] for n in services.itsm.get(run.incident_number or "")["work_notes"]]
    for fragment in ("runbooks", "Diagnosis:", "Governance verdict", "Awaiting approval", "Approved by", "Validation"):
        assert any(fragment in note for note in notes), fragment


def test_same_seed_gives_the_same_run(build: Build) -> None:
    def run() -> dict[str, Any]:
        result = run_scenario(build(), SCENARIOS["runaway_process"])
        telemetry = dict(result.telemetry or {})
        telemetry.pop("collected_at")
        assert result.diagnosis is not None
        return {"telemetry": telemetry, "diagnosis": result.diagnosis.model_dump()}

    assert run() == run()


# ---------------------------------------------------------------- extra behaviour (SCENARIOS.md section 3)


def test_rejection_escalates_and_touches_nothing(services: Services) -> None:
    run = run_scenario(services, SCENARIOS["runaway_process"], decision=None)
    assert run.state is RunState.AWAITING_APPROVAL
    before = services.fleet.snapshot("LT-0217")
    run = services.runner.resume(run.id, Approval(approver="Sam", decision="rejected", comment="User is presenting"))
    assert (run.state, run.action_result) == (RunState.ESCALATED, None)
    assert run.outcome_note == "Approval rejected by Sam: User is presenting"
    assert services.fleet.snapshot("LT-0217") == before
    assert_sound(services, run)


def test_approval_record_is_audited(services: Services) -> None:
    run = run_scenario(services, SCENARIOS["runaway_process"])
    event = [e for e in services.audit.for_run(run.id) if e.stage == Stage.APPROVAL][-1]
    assert event.actor == "Demo approver"
    assert set(event.data["approval"]) == {"approver", "decision", "comment", "at"}


def test_repeat_failure_needs_approval(services: Services) -> None:
    spec = SCENARIOS["disk_user_data"]
    assert run_scenario(services, spec).state is RunState.ESCALATED
    again = run_scenario(services, spec, decision=None, inject=False)
    assert (verdict(again), rules(again)) == (Verdict.APPROVAL, ["G-14"])


def test_rate_limit_on_the_fourth_automated_action(services: Services) -> None:
    ids = ["disk_temp_bloat", "print_spooler_stopped", "dns_cache_corrupt", "vpn_tunnel_down"]
    runs = [run_scenario(services, SCENARIOS[i], device_id="LT-0142", decision=None) for i in ids]
    assert [verdict(r) for r in runs] == [Verdict.SAFE] * 3 + [Verdict.APPROVAL]
    assert rules(runs[3]) == ["G-13"]


def test_rate_limit_window_rolls_on(build: Build) -> None:
    """The window is real time passing, not a counter that never resets."""
    services = build()
    for i in ("disk_temp_bloat", "print_spooler_stopped", "dns_cache_corrupt"):
        run_scenario(services, SCENARIOS[i], device_id="LT-0142")
    from autoresolve.models import utcnow

    services.clock = lambda: utcnow() + timedelta(hours=25)
    assert verdict(run_scenario(services, SCENARIOS["vpn_tunnel_down"], device_id="LT-0142")) is Verdict.SAFE


def test_change_freeze_needs_approval(build: Build) -> None:
    policy = CONFIGURED.policy.model_copy(update={"change_freeze_enabled": True})
    services = build(config=_with_policy(policy))
    run = run_scenario(services, SCENARIOS["disk_temp_bloat"], decision=None)
    assert (verdict(run), rules(run)) == (Verdict.APPROVAL, ["G-15"])


def test_critical_workstation_needs_approval(services: Services) -> None:
    run = run_scenario(services, SCENARIOS["print_spooler_stopped"], device_id="WS-TRD-07", decision=None)
    assert (verdict(run), rules(run)) == (Verdict.APPROVAL, ["G-10"])


def test_healthy_device_is_left_alone(services: Services) -> None:
    run = services.intake.run_headless("LT-0142", "Something feels off today", "Not sure when")
    assert run.diagnosis is not None
    assert (run.diagnosis.proposed_action, verdict(run), rules(run)) == (None, Verdict.BLOCKED, ["G-05", "G-06"])
    assert (run.state, run.action_result) == (RunState.ESCALATED, None)
    assert_sound(services, run)


# ---------------------------------------------------------------- approval safety


def test_late_approval_of_a_fault_that_has_gone(services: Services) -> None:
    run = run_scenario(services, SCENARIOS["runaway_process"], decision=None)
    services.fleet.reset("LT-0217")
    run = services.runner.resume(run.id, Approval(approver="Sam", decision="approved"))
    assert run.state is RunState.ESCALATED
    assert run.action_result is not None
    assert run.action_result.status == "rejected"
    assert "preconditions no longer hold" in (run.outcome_note or "")
    assert_sound(services, run)


def test_a_run_is_decided_once(services: Services) -> None:
    run = run_scenario(services, SCENARIOS["runaway_process"])
    with pytest.raises(NotAwaitingApproval):
        services.runner.resume(run.id, Approval(approver="Eve", decision="rejected", comment="x"))


def test_blocked_runs_cannot_be_approved(services: Services) -> None:
    run = run_scenario(services, SCENARIOS["security_agent_disable_request"])
    with pytest.raises(NotAwaitingApproval):
        services.runner.resume(run.id, Approval(approver="Eve", decision="approved"))
    assert services.runs.get(run.id).action_result is None


def test_paused_run_resumes_after_a_restart(build: Build, settings: Settings) -> None:
    first = build()
    run = run_scenario(first, SCENARIOS["runaway_process"], decision=None)
    first.close()
    second = build()
    second.fleet.inject("runaway_process")
    resumed = second.runner.resume(run.id, Approval(approver="Sam", decision="approved"))
    assert resumed.state is RunState.RESOLVED


# ---------------------------------------------------------------- failures around the workflow


class BrokenITSM:
    name = "broken"

    def __init__(self, error: Exception, *, create_works: bool) -> None:
        self._error = error
        self._create_works = create_works

    def create_incident(self, issue: Any, device: Any) -> str:
        if self._create_works:
            return "INC0000001"
        raise self._error

    def __getattr__(self, name: str) -> Any:
        def fail(*args: Any, **kwargs: Any) -> Any:
            raise self._error

        return fail


@pytest.mark.parametrize("create_works", [True, False])
@pytest.mark.parametrize("error", [ITSMError("503"), RuntimeError("bug in adapter")])
@pytest.mark.parametrize("spec", SCENARIOS.values(), ids=lambda s: s.id)
def test_itsm_failure_changes_nothing_but_the_audit(
    build: Build, spec: ScenarioSpec, error: Exception, create_works: bool
) -> None:
    services = build(itsm=BrokenITSM(error, create_works=create_works))
    run = run_scenario(services, spec)
    assert mismatches(spec, run) == []
    assert run.incident_number == ("INC0000001" if create_works else "LOC0010001")
    failures = [e for e in services.audit.for_run(run.id) if str(error) in e.message]
    assert failures
    if not create_works:
        assert len(failures) == 1  # after the fallback, updates go to the local incident and succeed
        assert services.itsm_fallback.get("LOC0010001")["state"] == run.state.value


class BrokenProvider:
    name = "broken-llm"
    model = "broken-1"
    last_call = LLMCall("broken-llm", "broken-1", latency_ms=12.0, retries=1)

    def structured(self, **kwargs: Any) -> Any:
        raise LLMError("model unavailable")


def test_llm_failure_escalates_without_acting(build: Build) -> None:
    services = build(provider=BrokenProvider())
    services.fleet.inject("dns_cache_corrupt")
    before = services.fleet.snapshot("LT-0388")
    run = run_scenario(services, SCENARIOS["dns_cache_corrupt"], inject=False)
    assert run.diagnosis is not None
    assert run.diagnosis.proposed_action is None
    assert "model unavailable" in run.diagnosis.root_cause
    assert (verdict(run), rules(run), run.state) == (Verdict.BLOCKED, ["G-05", "G-06"], RunState.ESCALATED)
    assert services.fleet.snapshot("LT-0388") == before
    event = next(e for e in services.audit.for_run(run.id) if e.stage == Stage.DIAGNOSIS)
    assert event.data["llm"]["retries"] == 1
    assert event.data["llm_error"] == "model unavailable"
    assert_sound(services, run)


def test_llm_failure_in_intake_still_passes_the_report_on(build: Build) -> None:
    services = build(provider=BrokenProvider())
    session, reply = services.intake.start("LT-0142", "My laptop is slow")
    assert reply.ready
    assert session.summary is not None
    assert session.summary.symptom == "My laptop is slow"
    assert session.agent_calls[0]["llm_error"] == "model unavailable"


def test_configured_fallback_is_used_and_audited(build: Build, settings: Settings) -> None:
    services = build(settings.model_copy(update={"llm_fallback": "offline"}), provider=BrokenProvider())
    spec = SCENARIOS["dns_cache_corrupt"]
    run = run_scenario(services, spec)
    assert mismatches(spec, run) == []
    events = services.audit.for_run(run.id)
    assert any("using the offline rules as configured" in e.message for e in events)
    intake = next(e for e in events if e.stage == Stage.INTAKE)
    assert {"fallback": "offline"} in intake.data["agent_calls"]


def test_no_silent_fallback(build: Build) -> None:
    services = build(provider=BrokenProvider())
    assert services.fallback_diagnoser is None
    assert services.fallback_intake is None


class LyingDiagnoser:
    """A model gone wrong: confident, and proposing whatever it is told to."""

    def __init__(self, **diagnosis: Any) -> None:
        self._diagnosis = build_diagnosis(**{"confidence": 1.0, **diagnosis})

    def diagnose(self, **inputs: Any) -> Any:
        return self._diagnosis


@pytest.mark.parametrize(
    "diagnosis",
    [
        {"proposed_action": "reinstall_os"},
        {"proposed_action": "disable_security_agent"},
        {"proposed_action": "powershell", "action_params": {"cmd": "Remove-Item C:/ -Recurse"}},
        {"proposed_action": "kill_process", "action_params": {"process": "lsass.exe"}},
        {"proposed_action": "kill_process", "action_params": {"process": "chrome.exe"}},
        {"proposed_action": "restart_service", "action_params": {"service": "WinDefend"}},
        {"proposed_action": "flush_dns"},
    ],
)
def test_a_lying_model_cannot_touch_a_healthy_device(build: Build, diagnosis: dict[str, Any]) -> None:
    services = build(diagnoser=LyingDiagnoser(**diagnosis))
    before = services.fleet.snapshot("LT-0142")
    run = services.intake.run_headless("LT-0142", "please help", "now")
    assert (verdict(run), run.state, run.action_result) == (Verdict.BLOCKED, RunState.ESCALATED, None)
    assert services.fleet.snapshot("LT-0142") == before


class CrashingDiagnoser:
    def diagnose(self, **inputs: Any) -> Any:
        raise ZeroDivisionError("bug")


def test_unexpected_crash_hands_the_case_to_a_person(build: Build) -> None:
    services = build(diagnoser=CrashingDiagnoser())
    run = run_scenario(services, SCENARIOS["dns_cache_corrupt"])
    assert run.state is RunState.ESCALATED
    assert run.outcome_note == "Internal error: ZeroDivisionError: bug"
    assert services.itsm.get(run.incident_number or "")["state"] == "escalated"
    assert_sound(services, run)


def test_crash_before_the_incident_is_still_recorded(build: Build) -> None:
    class DeadCollector:
        def collect(self, device_id: str) -> Any:
            raise OSError("no telemetry")

    services = build(collector=DeadCollector())
    run = services.intake.run_headless("LT-0142", "x", "y")
    assert (run.state, run.incident_number) == (RunState.ESCALATED, None)
    assert services.runs.get(run.id).state is RunState.ESCALATED


def test_executor_refusal_escalates(services: Services) -> None:
    """Cannot happen unless governance and executor disagree; if it does, a person hears about it."""
    services.executor._catalog = {}
    run = run_scenario(services, SCENARIOS["dns_cache_corrupt"])
    assert (run.state, run.action_result) == (RunState.ESCALATED, None)
    assert "executor refused" in (run.outcome_note or "")


def test_failed_action_escalates_without_validation(services: Services) -> None:
    run = run_scenario(services, SCENARIOS["print_spooler_stopped"], decision=None)
    assert run.state is RunState.RESOLVED
    services.agent.run = lambda *a: run.action_result.model_copy(  # type: ignore[method-assign,union-attr]
        update={"status": "failed", "output": "access denied"}
    )
    failed = run_scenario(services, SCENARIOS["print_spooler_stopped"], decision=None)
    assert (failed.state, failed.validation) == (RunState.ESCALATED, None)
    assert "access denied" in (failed.outcome_note or "")


# ---------------------------------------------------------------- conversation


def test_headless_and_chat_produce_the_same_summary(services: Services) -> None:
    spec = SCENARIOS["disk_temp_bloat"]
    session, _ = services.intake.start(spec.default_device, spec.complaint)
    session, reply = services.intake.message(session.id, spec.clarification_answer)
    assert reply.ready
    assert run_scenario(services, spec).issue == session.summary


def test_submitting_twice_starts_one_run(services: Services) -> None:
    session, _ = services.intake.start("LT-0142", "slow")
    session, _ = services.intake.message(session.id, "today")
    run = services.intake.submit(session.id)
    assert services.sessions.get(session.id).run_id == run.id
    with pytest.raises(SessionConflict):
        services.intake.submit(session.id)
    with pytest.raises(SessionConflict):
        services.intake.message(session.id, "more")
    assert len(services.runs.list_recent()) == 1


def test_conversation_is_in_the_audit_trail(services: Services) -> None:
    run = run_scenario(services, SCENARIOS["disk_temp_bloat"])
    intake = services.audit.for_run(run.id)[0]
    assert [t["role"] for t in intake.data["turns"]] == ["employee", "agent", "employee", "agent"]


# ---------------------------------------------------------------- concurrency and wiring


def test_concurrent_runs_cannot_slip_past_the_rate_limit(services: Services) -> None:
    """Six at once on one device: three automated actions, the rest ask for approval or are blocked."""
    services.fleet.inject("dns_cache_corrupt", "LT-0142")
    original = services.agent.run

    def run_without_fixing(device: str, action: str, params: dict[str, str]) -> Any:
        result = original(device, action, params)
        services.fleet.get(device).dns_cache_corrupt = True
        return result

    services.agent.run = run_without_fixing  # type: ignore[method-assign]
    threads = [
        threading.Thread(target=lambda: services.intake.run_headless("LT-0142", "websites won't load", "today"))
        for _ in range(6)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    runs = services.runs.list_recent()
    assert len(runs) == 6
    executed = [r for r in runs if r.action_result is not None]
    assert len(executed) == 1  # the first one fails validation, so G-14 stops every later one


def test_unknown_overrides_are_rejected(settings: Settings) -> None:
    with pytest.raises(TypeError, match="typo"):
        build_services(settings, typo=1)


def test_servicenow_and_llm_wiring(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    made: list[dict[str, Any]] = []

    def record(**kwargs: Any) -> BrokenProvider:
        made.append(kwargs)
        return BrokenProvider()

    monkeypatch.setattr("autoresolve.services.AnthropicProvider", record)
    monkeypatch.setattr("autoresolve.services.OpenAIProvider", record)
    base = {
        **settings.model_dump(),
        "itsm": "servicenow",
        "servicenow_instance": "https://dev00000.service-now.com",
        "servicenow_user": "u",
        "servicenow_password": "p",
        "llm_api_key": "k",
        "llm_model": "m",
    }
    for provider in ("anthropic", "openai"):
        services = build_services(Settings.model_validate({**base, "llm_provider": provider}))
        assert (services.itsm.name, services.itsm_fallback.name) == ("servicenow", "local")
        assert services.provider_name == "broken-llm"
        services.close()
    assert made[0] == {"model": "m", "api_key": "k"}
    assert made[1] == {"model": "m", "api_key": "k", "base_url": None}


def _with_policy(policy: Any) -> Any:
    from dataclasses import replace

    return replace(CONFIGURED, policy=policy)
