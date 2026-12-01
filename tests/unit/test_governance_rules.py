"""One positive and one negative test per rule, at least. Each builds a passing context and changes one thing."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from helpers import read

from autoresolve.governance.engine import DeviceHistory, GovernanceContext
from autoresolve.governance.policy import RULE_IDS
from autoresolve.governance.rules import RULES
from autoresolve.models import Evidence, ProcessInfo, RuleResult, Verdict

MakeCtx = Callable[..., GovernanceContext]
BY_ID = {rule.id: rule for rule in RULES}


def fire(rule_id: str, ctx: GovernanceContext) -> RuleResult | None:
    return BY_ID[rule_id](ctx)


def assert_fires(rule_id: str, ctx: GovernanceContext, effect: Verdict, *reason_parts: str) -> None:
    result = fire(rule_id, ctx)
    assert result is not None, f"{rule_id} did not fire"
    assert (result.rule_id, result.effect) == (rule_id, effect)
    for part in reason_parts:
        assert part in result.reason


def evidence(metric: str, observed: Any) -> dict[str, Any]:
    return {"evidence": [Evidence(metric=metric, observed=observed, interpretation="x")]}


KILL: dict[str, Any] = {
    "diagnosis": {"proposed_action": "kill_process", "action_params": {"process": "ReportBuilder.exe"}},
    "telemetry": {"top_processes": [ProcessInfo(name="ReportBuilder.exe", cpu_pct=88.0, mem_mb=2400)]},
}


def test_rule_table_matches_the_documentation() -> None:
    assert tuple(r.id for r in RULES) == RULE_IDS
    doc = read("docs/GOVERNANCE.md")
    for rule in RULES:
        row = next(line for line in doc.splitlines() if line.startswith(f"| {rule.id} |"))
        assert f"| {rule.name} |" in row
        assert ("BLOCKED" if rule.effect is Verdict.BLOCKED else "APPROVAL") in row.split("|")[4]


def test_the_default_context_fires_nothing(make_ctx: MakeCtx) -> None:
    assert [r.id for r in RULES if r(make_ctx()) is not None] == []


# G-01


@pytest.mark.parametrize("action", ["format_disk", "", "FLUSH_DNS", "flush_dns "])
def test_g01_fires_for_an_invented_action(make_ctx: MakeCtx, action: str) -> None:
    assert_fires("G-01", make_ctx(diagnosis={"proposed_action": action}), Verdict.BLOCKED, repr(action))


def test_g01_passes_a_catalog_action(make_ctx: MakeCtx) -> None:
    assert fire("G-01", make_ctx()) is None


# G-02


@pytest.mark.parametrize("action", ["reinstall_os", "disable_security_agent"])
def test_g02_fires_for_prohibited_actions(make_ctx: MakeCtx, action: str) -> None:
    assert_fires("G-02", make_ctx(diagnosis={"proposed_action": action}), Verdict.BLOCKED, action)


def test_g02_passes_a_high_risk_action(make_ctx: MakeCtx) -> None:
    assert fire("G-02", make_ctx(diagnosis={"proposed_action": "reboot_device"})) is None


# G-03


@pytest.mark.parametrize("name", ["lsass.exe", "LSASS.EXE", " svchost.exe ", "lsass", "C:\\Windows\\lsass.exe"])
def test_g03_fires_for_protected_processes(make_ctx: MakeCtx, name: str) -> None:
    ctx = make_ctx(diagnosis={"proposed_action": "kill_process", "action_params": {"process": name}})
    assert_fires("G-03", ctx, Verdict.BLOCKED, "protected")


@pytest.mark.parametrize("name", ["ReportBuilder.exe", "lsassy.exe", "my-svchost.exe"])
def test_g03_passes_other_processes(make_ctx: MakeCtx, name: str) -> None:
    ctx = make_ctx(diagnosis={"proposed_action": "kill_process", "action_params": {"process": name}})
    assert fire("G-03", ctx) is None


# G-04


@pytest.mark.parametrize(
    ("action", "params", "reason"),
    [
        ("restart_service", {}, "missing or empty"),
        ("restart_service", {"service": ""}, "missing or empty"),
        ("restart_service", {"service": "WinDefend"}, "not one of"),
        ("restart_service", {"service": "spooler"}, "not one of"),
        ("restart_service", {"service": "Spooler", "force": "yes"}, "unknown parameter 'force'"),
        ("flush_dns", {"cmd": "x"}, "unknown parameter 'cmd'"),
    ],
)
def test_g04_fires_for_bad_params(make_ctx: MakeCtx, action: str, params: dict[str, str], reason: str) -> None:
    ctx = make_ctx(diagnosis={"proposed_action": action, "action_params": params})
    assert_fires("G-04", ctx, Verdict.BLOCKED, reason)


def test_g04_passes_allowed_params(make_ctx: MakeCtx) -> None:
    ctx = make_ctx(diagnosis={"proposed_action": "restart_service", "action_params": {"service": "Spooler"}})
    assert fire("G-04", ctx) is None


# G-05


def test_g05_fires_below_the_floor(make_ctx: MakeCtx) -> None:
    assert_fires("G-05", make_ctx(diagnosis={"confidence": 0.49}), Verdict.BLOCKED, "0.49 < 0.50")


def test_g05_passes_at_the_floor(make_ctx: MakeCtx) -> None:
    assert fire("G-05", make_ctx(diagnosis={"confidence": 0.50})) is None


def test_g05_applies_without_an_action(make_ctx: MakeCtx) -> None:
    assert fire("G-05", make_ctx(diagnosis={"confidence": 0.4, "proposed_action": None})) is not None


# G-06


def test_g06_fires_without_an_action(make_ctx: MakeCtx) -> None:
    assert_fires("G-06", make_ctx(diagnosis={"proposed_action": None}), Verdict.BLOCKED, "person")


def test_g06_passes_with_an_action(make_ctx: MakeCtx) -> None:
    assert fire("G-06", make_ctx()) is None


# G-07


def test_g07_fires_when_telemetry_contradicts_the_precondition(make_ctx: MakeCtx) -> None:
    ctx = make_ctx(telemetry={"dns_ok": True})
    assert_fires("G-07", ctx, Verdict.BLOCKED, "dns_ok is True, needs == False")


def test_g07_fires_when_the_metric_cannot_be_resolved(make_ctx: MakeCtx) -> None:
    ctx = make_ctx(
        diagnosis={"proposed_action": "restart_service", "action_params": {"service": "BITS"}},
        telemetry={"services": {}},
    )
    assert_fires("G-07", ctx, Verdict.BLOCKED, "service:BITS cannot be resolved")


def test_g07_fires_when_a_placeholder_has_no_param(make_ctx: MakeCtx) -> None:
    ctx = make_ctx(diagnosis={"proposed_action": "kill_process", "action_params": {}})
    assert_fires("G-07", ctx, Verdict.BLOCKED, "cannot be resolved")


def test_g07_passes_when_preconditions_hold(make_ctx: MakeCtx) -> None:
    assert fire("G-07", make_ctx()) is None
    assert fire("G-07", make_ctx(**KILL)) is None


# G-08 and G-09


def test_g08_fires_for_medium_risk(make_ctx: MakeCtx) -> None:
    assert_fires("G-08", make_ctx(**KILL), Verdict.APPROVAL, "kill_process is medium risk")


@pytest.mark.parametrize("action", ["flush_dns", "reboot_device"])
def test_g08_passes_other_risks(make_ctx: MakeCtx, action: str) -> None:
    assert fire("G-08", make_ctx(diagnosis={"proposed_action": action})) is None


def test_g09_fires_for_high_risk(make_ctx: MakeCtx) -> None:
    ctx = make_ctx(diagnosis={"proposed_action": "reboot_device"})
    assert_fires("G-09", ctx, Verdict.APPROVAL, "reboot_device is high risk")


def test_g09_passes_medium_risk(make_ctx: MakeCtx) -> None:
    assert fire("G-09", make_ctx(**KILL)) is None


# G-10


@pytest.mark.parametrize("level", ["executive", "critical"])
def test_g10_fires_for_listed_criticality(make_ctx: MakeCtx, level: str) -> None:
    assert_fires("G-10", make_ctx(device={"criticality": level}), Verdict.APPROVAL, level)


def test_g10_passes_standard_devices(make_ctx: MakeCtx) -> None:
    assert fire("G-10", make_ctx()) is None


def test_g10_follows_the_policy_list(make_ctx: MakeCtx) -> None:
    ctx = make_ctx(device={"criticality": "executive"}, policy={"approval_required_for": ["critical"]})
    assert fire("G-10", ctx) is None


# G-11


@pytest.mark.parametrize("confidence", [0.50, 0.79])
def test_g11_fires_inside_the_band(make_ctx: MakeCtx, confidence: float) -> None:
    ctx = make_ctx(diagnosis={"confidence": confidence})
    assert_fires("G-11", ctx, Verdict.APPROVAL, f"{confidence:.2f} < 0.80")


@pytest.mark.parametrize("confidence", [0.49, 0.80])
def test_g11_passes_outside_the_band(make_ctx: MakeCtx, confidence: float) -> None:
    assert fire("G-11", make_ctx(diagnosis={"confidence": confidence})) is None


# G-12


def test_g12_fires_for_a_poor_record(make_ctx: MakeCtx) -> None:
    assert_fires("G-12", make_ctx(historical_success=(0.59, 5)), Verdict.APPROVAL, "0.59 < 0.60", "5 incidents")


@pytest.mark.parametrize("history", [(0.60, 5), (0.10, 4), None])
def test_g12_passes_good_thin_or_missing_records(make_ctx: MakeCtx, history: tuple[float, int] | None) -> None:
    assert fire("G-12", make_ctx(historical_success=history)) is None


# G-13


def test_g13_fires_at_the_limit(make_ctx: MakeCtx) -> None:
    ctx = make_ctx(device_history=DeviceHistory(auto_actions_24h=3, failed_actions_24h=[]))
    assert_fires("G-13", ctx, Verdict.APPROVAL, "3 automated actions", "limit 3")


def test_g13_passes_below_the_limit(make_ctx: MakeCtx) -> None:
    ctx = make_ctx(device_history=DeviceHistory(auto_actions_24h=2, failed_actions_24h=[]))
    assert fire("G-13", ctx) is None


# G-14


def test_g14_fires_for_an_action_that_just_failed(make_ctx: MakeCtx) -> None:
    ctx = make_ctx(device_history=DeviceHistory(auto_actions_24h=0, failed_actions_24h=["flush_dns"]))
    assert_fires("G-14", ctx, Verdict.APPROVAL, "flush_dns")


def test_g14_passes_when_another_action_failed(make_ctx: MakeCtx) -> None:
    ctx = make_ctx(device_history=DeviceHistory(auto_actions_24h=0, failed_actions_24h=["kill_process"]))
    assert fire("G-14", ctx) is None


# G-15


def test_g15_fires_during_a_freeze(make_ctx: MakeCtx) -> None:
    ctx = make_ctx(policy={"change_freeze_enabled": True, "change_freeze_reason": "Quarter end"})
    assert_fires("G-15", ctx, Verdict.APPROVAL, "Quarter end")


def test_g15_passes_without_a_freeze(make_ctx: MakeCtx) -> None:
    assert fire("G-15", make_ctx()) is None


# G-16


@pytest.mark.parametrize(
    ("metric", "observed", "reason"),
    [
        ("dns_ok", True, "live value is False"),
        ("disk_free_pct", 3.0, "cited as 3.0"),
        ("disk_free_pct", "21.1%", "live value is 21.1"),
        ("dns_ok", 0, "live value is False"),
        ("flux_capacitor", 1.21, "does not exist"),
        ("service:Nope", "running", "does not exist"),
        ("compact", "x", "does not exist"),
        ("disk_free_pct", None, "cited as None"),
        ("disk_free_pct", float("nan"), "cited as nan"),
        ("disk_free_pct", [21.1], "cited as"),
    ],
)
def test_g16_fires_for_wrong_or_invented_evidence(make_ctx: MakeCtx, metric: str, observed: Any, reason: str) -> None:
    ctx = make_ctx(diagnosis=evidence(metric, observed))
    assert_fires("G-16", ctx, Verdict.APPROVAL, reason)


def test_g16_fires_without_evidence(make_ctx: MakeCtx) -> None:
    assert_fires("G-16", make_ctx(diagnosis={"evidence": []}), Verdict.APPROVAL, "no telemetry evidence")


def test_g16_fires_when_one_real_metric_accompanies_an_invented_one(make_ctx: MakeCtx) -> None:
    cited = [
        Evidence(metric="dns_ok", observed=False, interpretation="real"),
        Evidence(metric="dns_cache_poison_score", observed=0.99, interpretation="invented"),
    ]
    assert_fires("G-16", make_ctx(diagnosis={"evidence": cited}), Verdict.APPROVAL, "dns_cache_poison_score")


@pytest.mark.parametrize(
    ("metric", "observed"),
    [
        ("dns_ok", False),
        ("disk_free_pct", 21.1),
        ("disk_free_pct", 22),
        ("uptime_hours", 54.5),
        ("service:spooler", "Running"),
        ("process_running:chrome.exe", True),
        ("process_cpu:ghost.exe", 0.0),
        ("app_crashes:excel.exe", 2),
    ],
)
def test_g16_passes_accurate_evidence(make_ctx: MakeCtx, metric: str, observed: Any) -> None:
    assert fire("G-16", make_ctx(diagnosis=evidence(metric, observed))) is None


# cross-cutting


def test_only_g05_and_g06_judge_a_diagnosis_without_an_action(make_ctx: MakeCtx) -> None:
    ctx = make_ctx(
        diagnosis={"proposed_action": None, "confidence": 0.4, "evidence": []},
        device={"criticality": "executive"},
        policy={"change_freeze_enabled": True},
        device_history=DeviceHistory(auto_actions_24h=9, failed_actions_24h=[]),
    )
    assert [r.id for r in RULES if r(ctx) is not None] == ["G-05", "G-06"]


def test_a_rule_that_crashes_blocks(make_ctx: MakeCtx) -> None:
    """G-15 normally asks for approval; if it cannot even be evaluated, that is worse, so it blocks."""
    ctx = make_ctx().model_copy(update={"policy": None})
    result = fire("G-15", ctx)
    assert result is not None
    assert result.effect is Verdict.BLOCKED
    assert "could not be evaluated" in result.reason


@pytest.mark.parametrize("rule", RULES, ids=lambda r: r.id)
def test_unknown_actions_never_crash_a_rule(make_ctx: MakeCtx, rule) -> None:  # type: ignore[no-untyped-def]
    result = rule(make_ctx(diagnosis={"proposed_action": "format_disk"}))
    assert result is None or "could not be evaluated" not in result.reason
