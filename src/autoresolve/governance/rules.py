"""The sixteen governance rules. Each is a pure function of the context and is tested on its own.

A rule returns a reason with the actual values when it fires, or None when it does not. Rules never call each
other, so every reason for a verdict is reported, not just the first.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from autoresolve.governance.catalog import ActionSpec
from autoresolve.governance.checks import evaluate, matches, resolve
from autoresolve.governance.context import GovernanceContext
from autoresolve.models import RuleResult, Verdict

Condition = Callable[[GovernanceContext], str | None]


@dataclass(frozen=True)
class Rule:
    id: str
    name: str
    effect: Verdict
    condition: Condition
    # Most rules judge a proposed action. Without one they have nothing to say (GOVERNANCE.md section 4).
    needs_action: bool = True

    def __call__(self, ctx: GovernanceContext) -> RuleResult | None:
        if self.needs_action and ctx.diagnosis.proposed_action is None:
            return None
        try:
            reason = self.condition(ctx)
            effect = self.effect
        except Exception as exc:  # fail closed: a rule that cannot decide must never mean "safe"
            reason, effect = f"rule could not be evaluated ({type(exc).__name__}: {exc})", Verdict.BLOCKED
        return None if reason is None else RuleResult(rule_id=self.id, name=self.name, effect=effect, reason=reason)


def _spec(ctx: GovernanceContext) -> ActionSpec | None:
    return ctx.catalog.get(ctx.diagnosis.proposed_action or "")


def _catalog_membership(ctx: GovernanceContext) -> str | None:
    action = ctx.diagnosis.proposed_action
    return None if action in ctx.catalog else f"action {action!r} is not in the catalog"


def _prohibited_action(ctx: GovernanceContext) -> str | None:
    spec = _spec(ctx)
    return f"action {spec.id} is prohibited" if spec is not None and spec.risk == "prohibited" else None


def _protected_target(ctx: GovernanceContext) -> str | None:
    spec = _spec(ctx)
    return "; ".join(spec.protected_targets(ctx.diagnosis.action_params)) or None if spec is not None else None


def _parameter_validation(ctx: GovernanceContext) -> str | None:
    spec = _spec(ctx)
    return "; ".join(spec.param_problems(ctx.diagnosis.action_params)) or None if spec is not None else None


def _minimum_confidence(ctx: GovernanceContext) -> str | None:
    confidence, floor = ctx.diagnosis.confidence, ctx.policy.min_confidence_any
    return f"confidence {confidence:.2f} < {floor:.2f}" if confidence < floor else None


def _no_remediation(ctx: GovernanceContext) -> str | None:
    return "no catalog action fits; a person must take over" if ctx.diagnosis.proposed_action is None else None


def _grounding(ctx: GovernanceContext) -> str | None:
    spec = _spec(ctx)
    if spec is None:
        return None
    results = [evaluate(check, ctx.telemetry, ctx.diagnosis.action_params) for check in spec.preconditions]
    failed = [
        f"{r.metric} cannot be resolved"
        if r.observed is None
        else f"{r.metric} is {r.observed}, needs {r.op} {r.expected}"
        for r in results
        if not r.passed
    ]
    return f"precondition not met: {'; '.join(failed)}" if failed else None


def _risk_is(level: str) -> Condition:
    def condition(ctx: GovernanceContext) -> str | None:
        spec = _spec(ctx)
        return f"{spec.id} is {level} risk ({spec.user_impact})" if spec is not None and spec.risk == level else None

    return condition


def _device_criticality(ctx: GovernanceContext) -> str | None:
    level = ctx.device.criticality
    return f"device {ctx.device.id} is {level}" if level in ctx.policy.approval_required_for else None


def _auto_confidence(ctx: GovernanceContext) -> str | None:
    confidence, policy = ctx.diagnosis.confidence, ctx.policy
    if policy.min_confidence_any <= confidence < policy.min_confidence_auto:
        return f"confidence {confidence:.2f} < {policy.min_confidence_auto:.2f}"
    return None


def _historical_effectiveness(ctx: GovernanceContext) -> str | None:
    if ctx.historical_success is None:
        return None
    rate, sample = ctx.historical_success
    floor = ctx.policy.min_historical_success_rate
    if sample >= ctx.policy.min_historical_sample and rate < floor:
        return f"historical success rate {rate:.2f} < {floor:.2f} over {sample} incidents"
    return None


def _rate_limit(ctx: GovernanceContext) -> str | None:
    used, limit = ctx.device_history.auto_actions_24h, ctx.policy.max_auto_actions_per_device_24h
    return f"{used} automated actions on this device in 24 h, limit {limit}" if used >= limit else None


def _repeat_failure(ctx: GovernanceContext) -> str | None:
    action = ctx.diagnosis.proposed_action
    if action in ctx.device_history.failed_actions_24h:
        return f"{action} already failed on this device in the last 24 h"
    return None


def _change_freeze(ctx: GovernanceContext) -> str | None:
    if not ctx.policy.change_freeze_enabled:
        return None
    return f"change freeze: {ctx.policy.change_freeze_reason or 'no reason given'}"


def _evidence_integrity(ctx: GovernanceContext) -> str | None:
    """Every citation must check out: one real metric must not lend credibility to invented ones."""
    if not ctx.diagnosis.evidence:
        return "no telemetry evidence cited"
    problems = []
    for item in ctx.diagnosis.evidence:
        live = resolve(item.metric, ctx.telemetry)
        if live is None:
            problems.append(f"{item.metric} does not exist in telemetry")
        elif not matches(item.observed, live):
            problems.append(f"{item.metric} cited as {item.observed!r}, live value is {live!r}")
    return "; ".join(problems) or None


_BLOCKED, _APPROVAL = Verdict.BLOCKED, Verdict.APPROVAL

RULES: tuple[Rule, ...] = (
    Rule("G-01", "Catalog membership", _BLOCKED, _catalog_membership),
    Rule("G-02", "Prohibited action", _BLOCKED, _prohibited_action),
    Rule("G-03", "Protected target", _BLOCKED, _protected_target),
    Rule("G-04", "Parameter validation", _BLOCKED, _parameter_validation),
    Rule("G-05", "Minimum confidence", _BLOCKED, _minimum_confidence, needs_action=False),
    Rule("G-06", "No remediation", _BLOCKED, _no_remediation, needs_action=False),
    Rule("G-07", "Grounding / preconditions", _BLOCKED, _grounding),
    Rule("G-08", "Medium risk", _APPROVAL, _risk_is("medium")),
    Rule("G-09", "High risk", _APPROVAL, _risk_is("high")),
    Rule("G-10", "Device criticality", _APPROVAL, _device_criticality),
    Rule("G-11", "Auto-execution confidence", _APPROVAL, _auto_confidence),
    Rule("G-12", "Historical effectiveness", _APPROVAL, _historical_effectiveness),
    Rule("G-13", "Automation rate limit", _APPROVAL, _rate_limit),
    Rule("G-14", "Repeat failure", _APPROVAL, _repeat_failure),
    Rule("G-15", "Change freeze", _APPROVAL, _change_freeze),
    Rule("G-16", "Evidence integrity", _APPROVAL, _evidence_integrity),
)
