"""The governance engine: every enabled rule, most restrictive effect wins. No LLM, no I/O, no clock."""

from __future__ import annotations

from datetime import datetime

from autoresolve.governance.catalog import ActionSpec
from autoresolve.governance.context import DeviceHistory, GovernanceContext
from autoresolve.governance.policy import NON_DISABLABLE, Policy
from autoresolve.governance.rules import RULES, Rule
from autoresolve.models import VERDICT_SEVERITY, Device, Diagnosis, GovernanceDecision, TelemetrySnapshot, Verdict

__all__ = ["DeviceHistory", "GovernanceContext", "GovernanceEngine", "enabled_rules"]


def enabled_rules(policy: Policy) -> tuple[Rule, ...]:
    """Core rules stay on even for a Policy object that somehow skipped validation."""
    return tuple(r for r in RULES if r.id in NON_DISABLABLE or r.id not in policy.disabled_rules)


class GovernanceEngine:
    def __init__(self, catalog: dict[str, ActionSpec], policy: Policy) -> None:
        self.catalog = catalog
        self.policy = policy

    def context(
        self,
        *,
        diagnosis: Diagnosis,
        device: Device,
        telemetry: TelemetrySnapshot,
        historical_success: tuple[float, int] | None,
        device_history: DeviceHistory,
        now: datetime,
    ) -> GovernanceContext:
        """Combine the facts of one run with this engine's catalog and policy."""
        return GovernanceContext(
            diagnosis=diagnosis,
            device=device,
            telemetry=telemetry,
            catalog=self.catalog,
            policy=self.policy,
            historical_success=historical_success,
            device_history=device_history,
            now=now,
        )

    def evaluate(self, ctx: GovernanceContext) -> GovernanceDecision:
        rules = enabled_rules(ctx.policy)
        results = [result for rule in rules if (result := rule(ctx)) is not None]
        verdict = max((r.effect for r in results), key=VERDICT_SEVERITY.__getitem__, default=Verdict.SAFE)
        spec = ctx.catalog.get(ctx.diagnosis.proposed_action or "")
        return GovernanceDecision(
            verdict=verdict,
            risk=spec.risk if spec is not None else None,
            rules_fired=results,
            rules_evaluated=len(rules),
            decided_at=ctx.now,
        )
