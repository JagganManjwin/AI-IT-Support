"""Executor guard and validator: no authority, no execution; no proof, no recovery."""

from __future__ import annotations

from typing import Any

import pytest
from helpers import CONFIG, build_diagnosis

from autoresolve.config_files import load_config
from autoresolve.endpoint.agent import EndpointAgent
from autoresolve.endpoint.simulator import Fleet
from autoresolve.endpoint.telemetry import TelemetryCollector
from autoresolve.execution.executor import Executor, GovernanceViolation
from autoresolve.execution.validator import Validator
from autoresolve.models import ActionResult, Approval, GovernanceDecision, Verdict

CONFIGURED = load_config(CONFIG)
DEVICE = "LT-0142"
APPROVED = Approval(approver="Sam", decision="approved")
REJECTED = Approval(approver="Sam", decision="rejected", comment="not now")


class Rig:
    def __init__(self, disabled_rules: tuple[str, ...] = ()) -> None:
        self.fleet = Fleet(CONFIGURED.fleet, CONFIGURED.scenarios, 7)
        self.collector = TelemetryCollector(self.fleet)
        self.agent = EndpointAgent(self.fleet, CONFIGURED.catalog, fast=True)
        policy = CONFIGURED.policy.model_copy(update={"disabled_rules": list(disabled_rules)})
        self.executor = Executor(self.agent, self.collector, CONFIGURED.catalog, policy)
        self.validator = Validator(self.collector)
        self.fleet.inject("dns_cache_corrupt", DEVICE)

    def execute(self, verdict: Verdict | None, approval: Approval | None = None, **diagnosis: Any) -> ActionResult:
        decision = (
            None
            if verdict is None
            else GovernanceDecision(verdict=verdict, risk="low", rules_fired=[], rules_evaluated=16)
        )
        return self.executor.execute(DEVICE, build_diagnosis(**diagnosis), decision, approval)


@pytest.fixture
def rig() -> Rig:
    return Rig()


@pytest.mark.parametrize(
    ("verdict", "approval"),
    [
        (Verdict.BLOCKED, None),
        (Verdict.BLOCKED, APPROVED),
        (Verdict.APPROVAL, None),
        (Verdict.APPROVAL, REJECTED),
        (None, None),
        (None, APPROVED),
    ],
)
def test_executor_refuses_without_authority(rig: Rig, verdict: Verdict | None, approval: Approval | None) -> None:
    before = rig.fleet.snapshot(DEVICE)
    with pytest.raises(GovernanceViolation):
        rig.execute(verdict, approval)
    assert rig.fleet.snapshot(DEVICE) == before


@pytest.mark.parametrize(("verdict", "approval"), [(Verdict.SAFE, None), (Verdict.APPROVAL, APPROVED)])
def test_executor_runs_with_authority(rig: Rig, verdict: Verdict, approval: Approval | None) -> None:
    assert rig.execute(verdict, approval).status == "succeeded"
    assert not rig.fleet.get(DEVICE).dns_cache_corrupt


@pytest.mark.parametrize(
    "diagnosis",
    [
        {"proposed_action": None},
        {"proposed_action": "format_disk"},
        {"proposed_action": "disable_security_agent"},
        {"proposed_action": "reinstall_os"},
        {"proposed_action": "kill_process", "action_params": {"process": "lsass.exe"}},
        {"proposed_action": "restart_service", "action_params": {"service": "WinDefend"}},
        {"proposed_action": "flush_dns", "action_params": {"cmd": "x"}},
    ],
)
def test_executor_rechecks_the_action_even_with_a_safe_verdict(rig: Rig, diagnosis: dict[str, Any]) -> None:
    before = rig.fleet.snapshot(DEVICE)
    with pytest.raises(GovernanceViolation):
        rig.execute(Verdict.SAFE, **diagnosis)
    assert rig.fleet.snapshot(DEVICE) == before


def test_approval_for_a_fault_that_has_gone_is_not_executed(rig: Rig) -> None:
    """Approvals can come hours later. By then the fix may be pointless, or aimed at something else."""
    rig.fleet.reset(DEVICE)
    before = rig.fleet.snapshot(DEVICE)
    result = rig.execute(Verdict.APPROVAL, APPROVED)
    assert result.status == "rejected"
    assert "dns_ok is True, needs == False" in result.output
    assert rig.fleet.snapshot(DEVICE) == before


def test_disabling_g07_also_disables_the_recheck() -> None:
    rig = Rig(disabled_rules=("G-07",))
    rig.fleet.reset(DEVICE)
    assert rig.execute(Verdict.SAFE).status == "succeeded"


def test_actions_without_preconditions_run(rig: Rig) -> None:
    assert rig.execute(Verdict.APPROVAL, APPROVED, proposed_action="reboot_device").status == "succeeded"


def test_endpoint_refusal_is_a_violation(rig: Rig) -> None:
    """If executor and endpoint ever disagree, that is a bug to surface rather than a failed action."""
    rig.executor._agent = EndpointAgent(rig.fleet, {}, fast=True)
    with pytest.raises(GovernanceViolation, match="endpoint refused"):
        rig.execute(Verdict.SAFE)


# ---------------------------------------------------------------- validator


def test_validator_confirms_recovery_from_fresh_telemetry(rig: Rig) -> None:
    spec = CONFIGURED.catalog["flush_dns"]
    before = rig.validator.validate(DEVICE, spec, {})
    assert (before.recovered, before.checks[0].observed) == (False, False)
    rig.execute(Verdict.SAFE)
    after = rig.validator.validate(DEVICE, spec, {})
    assert after.recovered
    assert after.telemetry["dns_ok"] is True


def test_every_check_must_pass(rig: Rig) -> None:
    rig.fleet.inject("runaway_process", DEVICE)
    rig.fleet.get(DEVICE).cpu_base = 90.0
    params = {"process": "ReportBuilder.exe"}
    rig.agent.run(DEVICE, "kill_process", params)
    result = rig.validator.validate(DEVICE, CONFIGURED.catalog["kill_process"], params)
    assert [c.passed for c in result.checks] == [True, False]
    assert not result.recovered


def test_no_success_checks_is_not_a_recovery(rig: Rig) -> None:
    spec = CONFIGURED.catalog["flush_dns"].model_copy(update={"success_checks": []})
    assert not rig.validator.validate(DEVICE, spec, {}).recovered
