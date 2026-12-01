"""The only code that calls the endpoint agent.

It trusts nothing upstream: verdict, approval, catalog membership, parameters and live preconditions are all
checked again here, because an approval may arrive hours after the diagnosis it approves.
"""

from __future__ import annotations

from autoresolve.endpoint.agent import ActionNotAllowed, EndpointAgent
from autoresolve.endpoint.telemetry import TelemetryCollector
from autoresolve.governance.catalog import ActionSpec
from autoresolve.governance.checks import evaluate
from autoresolve.governance.policy import Policy
from autoresolve.models import ActionResult, Approval, Diagnosis, GovernanceDecision, Verdict


class GovernanceViolation(Exception):
    """Something asked for an execution that policy does not allow. Never expected in normal operation."""


class Executor:
    def __init__(
        self, agent: EndpointAgent, collector: TelemetryCollector, catalog: dict[str, ActionSpec], policy: Policy
    ) -> None:
        self._agent = agent
        self._collector = collector
        self._catalog = catalog
        self._policy = policy

    def execute(
        self, device_id: str, diagnosis: Diagnosis, decision: GovernanceDecision | None, approval: Approval | None
    ) -> ActionResult:
        self._require_authority(decision, approval)
        spec = self._require_valid_action(diagnosis)
        if failed := self._failed_preconditions(device_id, spec, diagnosis.action_params):
            return ActionResult(
                action_id=spec.id,
                params=diagnosis.action_params,
                status="rejected",
                output=f"Not run: preconditions no longer hold ({'; '.join(failed)})",
            )
        try:
            return self._agent.run(device_id, spec.id, diagnosis.action_params)
        except ActionNotAllowed as exc:
            raise GovernanceViolation(f"endpoint refused: {exc}") from exc

    @staticmethod
    def _require_authority(decision: GovernanceDecision | None, approval: Approval | None) -> None:
        if decision is None:
            raise GovernanceViolation("no governance decision")
        if decision.verdict is Verdict.SAFE:
            return
        if decision.verdict is Verdict.APPROVAL and approval is not None and approval.decision == "approved":
            return
        raise GovernanceViolation(
            f"verdict {decision.verdict.value} with approval {approval.decision if approval else 'absent'}"
        )

    def _require_valid_action(self, diagnosis: Diagnosis) -> ActionSpec:
        spec = self._catalog.get(diagnosis.proposed_action or "")
        if spec is None:
            raise GovernanceViolation(f"{diagnosis.proposed_action!r} is not in the action catalog")
        if spec.risk == "prohibited":
            raise GovernanceViolation(f"{spec.id} is prohibited")
        params = diagnosis.action_params
        if problems := [*spec.protected_targets(params), *spec.param_problems(params)]:
            raise GovernanceViolation("; ".join(problems))
        return spec

    def _failed_preconditions(self, device_id: str, spec: ActionSpec, params: dict[str, str]) -> list[str]:
        """Grounding at the moment of execution. Follows G-07's switch, so a demo can turn both off together."""
        if "G-07" in self._policy.disabled_rules or not spec.preconditions:
            return []
        telemetry = self._collector.collect(device_id)
        results = [evaluate(check, telemetry, params) for check in spec.preconditions]
        return [f"{r.metric} is {r.observed}, needs {r.op} {r.expected}" for r in results if not r.passed]
