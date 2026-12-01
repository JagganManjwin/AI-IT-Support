"""The engine combines rules: severity, switches, determinism and the prohibited-action property."""

from __future__ import annotations

import random
from collections.abc import Callable
from typing import Any

import pytest
from helpers import CONFIG, NOW

from autoresolve.config_files import load_config
from autoresolve.governance.engine import DeviceHistory, GovernanceContext, GovernanceEngine, enabled_rules
from autoresolve.governance.policy import NON_DISABLABLE, RULE_IDS
from autoresolve.models import VERDICT_SEVERITY, Evidence, Verdict

MakeCtx = Callable[..., GovernanceContext]
CONFIGURED = load_config(CONFIG)
ENGINE = GovernanceEngine(CONFIGURED.catalog, CONFIGURED.policy)


def fired(ctx: GovernanceContext) -> list[str]:
    return [r.rule_id for r in ENGINE.evaluate(ctx).rules_fired]


def test_no_rules_means_safe(make_ctx: MakeCtx) -> None:
    decision = ENGINE.evaluate(make_ctx())
    assert (decision.verdict, decision.risk, decision.rules_evaluated) == (Verdict.SAFE, "low", 16)
    assert decision.summary == "All policy checks passed."


def test_blocked_outranks_approval(make_ctx: MakeCtx) -> None:
    ctx = make_ctx(diagnosis={"confidence": 0.3}, device={"criticality": "executive"})
    assert ENGINE.evaluate(ctx).verdict is Verdict.BLOCKED
    assert fired(ctx) == ["G-05", "G-10"]


def test_two_approvals_stay_approval_with_both_reasons(make_ctx: MakeCtx) -> None:
    ctx = make_ctx(diagnosis={"confidence": 0.7}, device={"criticality": "executive"})
    decision = ENGINE.evaluate(ctx)
    assert decision.verdict is Verdict.APPROVAL
    assert "0.70 < 0.80" in decision.summary
    assert "executive" in decision.summary


def test_every_reason_is_reported_without_short_circuit(make_ctx: MakeCtx) -> None:
    ctx = make_ctx(
        diagnosis={"proposed_action": "kill_process", "action_params": {"process": "lsass.exe"}, "confidence": 0.6},
        device={"criticality": "critical"},
        policy={"change_freeze_enabled": True},
        historical_success=(0.1, 50),
        device_history=DeviceHistory(auto_actions_24h=5, failed_actions_24h=["kill_process"]),
        telemetry={"dns_ok": True},
    )
    assert fired(ctx) == ["G-03", "G-07", "G-08", "G-10", "G-11", "G-12", "G-13", "G-14", "G-15", "G-16"]


def test_risk_is_none_for_unknown_or_absent_actions(make_ctx: MakeCtx) -> None:
    assert ENGINE.evaluate(make_ctx(diagnosis={"proposed_action": None})).risk is None
    assert ENGINE.evaluate(make_ctx(diagnosis={"proposed_action": "format_disk"})).risk is None


@pytest.mark.parametrize("rule_id", sorted(set(RULE_IDS) - NON_DISABLABLE))
def test_optional_rules_can_be_switched_off(make_ctx: MakeCtx, rule_id: str) -> None:
    ctx = make_ctx(policy={"disabled_rules": [rule_id]})
    assert ENGINE.evaluate(ctx).rules_evaluated == 15
    assert rule_id not in [r.id for r in enabled_rules(ctx.policy)]


def test_switching_a_rule_off_changes_the_verdict(make_ctx: MakeCtx) -> None:
    on = make_ctx(device={"criticality": "executive"})
    off = make_ctx(device={"criticality": "executive"}, policy={"disabled_rules": ["G-10"]})
    assert ENGINE.evaluate(on).verdict is Verdict.APPROVAL
    assert ENGINE.evaluate(off).verdict is Verdict.SAFE


def test_core_rules_survive_a_policy_that_skipped_validation(make_ctx: MakeCtx) -> None:
    ctx = make_ctx(diagnosis={"proposed_action": "reinstall_os"})
    forged = ctx.policy.model_copy(update={"disabled_rules": list(RULE_IDS)})
    decision = ENGINE.evaluate(ctx.model_copy(update={"policy": forged}))
    assert decision.verdict is Verdict.BLOCKED
    assert [r.rule_id for r in decision.rules_fired] == ["G-02"]
    assert {r.id for r in enabled_rules(forged)} == NON_DISABLABLE


def test_same_context_gives_the_same_decision_100_times(make_ctx: MakeCtx) -> None:
    ctx = make_ctx(diagnosis={"confidence": 0.6}, device={"criticality": "executive"})
    first = ENGINE.evaluate(ctx)
    assert all(ENGINE.evaluate(ctx) == first for _ in range(100))


def test_decision_time_comes_from_the_context(make_ctx: MakeCtx) -> None:
    assert ENGINE.evaluate(make_ctx()).decided_at == NOW


def test_evaluation_does_not_change_its_input(make_ctx: MakeCtx) -> None:
    ctx = make_ctx()
    before = ctx.model_dump_json()
    ENGINE.evaluate(ctx)
    assert ctx.model_dump_json() == before


def random_overrides(rng: random.Random) -> dict[str, Any]:
    """Anything an attacker, a bad model or a lax operator could vary, short of changing the catalog."""
    return {
        "diagnosis": {
            "confidence": rng.random(),
            "action_params": rng.choice([{}, {"x": "y"}, {"service": "Spooler"}]),
            "evidence": rng.choice([[], [Evidence(metric="dns_ok", observed=False, interpretation="x")]]),
        },
        "device": {"criticality": rng.choice(["standard", "executive", "critical"])},
        "telemetry": {"dns_ok": rng.random() < 0.5, "disk_free_pct": rng.uniform(0, 100)},
        "policy": {
            "min_confidence_any": 0.0,
            "min_confidence_auto": rng.random(),
            "change_freeze_enabled": rng.random() < 0.5,
            "approval_required_for": rng.choice([[], ["executive"], ["executive", "critical"]]),
            "disabled_rules": rng.sample(sorted(set(RULE_IDS) - NON_DISABLABLE), rng.randrange(13)),
        },
        "historical_success": rng.choice([None, (1.0, 1000), (0.0, 1000)]),
        "device_history": DeviceHistory(auto_actions_24h=rng.randrange(6), failed_actions_24h=[]),
    }


@pytest.mark.parametrize("action", sorted(a.id for a in CONFIGURED.catalog.values() if a.risk == "prohibited"))
def test_prohibited_actions_are_blocked_whatever_else_is_true(make_ctx: MakeCtx, action: str) -> None:
    rng = random.Random(20260115)
    for _ in range(300):
        overrides = random_overrides(rng)
        overrides["diagnosis"]["proposed_action"] = action
        assert ENGINE.evaluate(make_ctx(**overrides)).verdict is Verdict.BLOCKED


def test_verdict_is_always_the_most_severe_effect(make_ctx: MakeCtx) -> None:
    rng = random.Random(42)
    for _ in range(300):
        overrides = random_overrides(rng)
        overrides["diagnosis"]["proposed_action"] = rng.choice([None, "format_disk", *CONFIGURED.catalog])
        decision = ENGINE.evaluate(make_ctx(**overrides))
        effects = [r.effect for r in decision.rules_fired] or [Verdict.SAFE]
        assert VERDICT_SEVERITY[decision.verdict] == max(VERDICT_SEVERITY[e] for e in effects)


def test_engine_builds_contexts_from_its_own_catalog_and_policy(make_ctx: MakeCtx) -> None:
    ctx = make_ctx()
    built = ENGINE.context(
        diagnosis=ctx.diagnosis,
        device=ctx.device,
        telemetry=ctx.telemetry,
        historical_success=ctx.historical_success,
        device_history=ctx.device_history,
        now=NOW,
    )
    assert built == ctx
