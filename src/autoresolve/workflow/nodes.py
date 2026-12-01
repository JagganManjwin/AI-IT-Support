"""Workflow nodes. Each reads the run, does one job, audits it, saves the run and returns the new state."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any, cast

from autoresolve.agents.diagnosis import failed_diagnosis
from autoresolve.execution.executor import GovernanceViolation
from autoresolve.itsm.base import ITSMAdapter
from autoresolve.itsm.local import FALLBACK_PREFIX
from autoresolve.llm.base import LLMError
from autoresolve.models import AuditEvent, Diagnosis, Run, RunState, TelemetrySnapshot, Verdict
from autoresolve.workflow.state import Stage, WorkflowState

if TYPE_CHECKING:
    from autoresolve.services import Services

_ROUTES = {Verdict.SAFE: "execute", Verdict.APPROVAL: "await_approval", Verdict.BLOCKED: "escalate"}


class Nodes:
    def __init__(self, services: Services) -> None:
        self._s = services

    # ------------------------------------------------------------ helpers

    def audit(self, run: Run, stage: str, actor: str, message: str, **data: Any) -> None:
        self._s.audit.append(AuditEvent(run_id=run.id, stage=stage, actor=actor, message=message, data=data))

    def itsm(self, run: Run, operation: Callable[[ITSMAdapter], None]) -> None:
        """Ticketing is best effort. Whatever goes wrong there is audited and never changes the outcome."""
        number = run.incident_number or ""
        adapter = self._s.itsm_fallback if number.startswith(FALLBACK_PREFIX) else self._s.itsm
        try:
            operation(adapter)
        except Exception as exc:
            self.audit(run, Stage.INCIDENT, f"ITSM ({adapter.name})", f"ITSM update failed: {exc}", number=number)

    def note(self, run: Run, text: str) -> None:
        self.itsm(run, lambda adapter: adapter.add_work_note(run.incident_number or "", text))

    def _done(self, state: WorkflowState, **changes: Any) -> WorkflowState:
        self._s.runs.save(state["run"])
        return cast(WorkflowState, {**state, **changes})

    # ------------------------------------------------------------ main graph

    def collect_telemetry(self, state: WorkflowState) -> WorkflowState:
        run = state["run"]
        snapshot = self._s.collector.collect(run.device_id)
        # The full snapshot, not compact(): a decision must be reproducible from its record.
        run.telemetry = snapshot.model_dump(mode="json")
        self.audit(
            run,
            Stage.TELEMETRY,
            "Telemetry collector",
            f"Collected telemetry from {run.device_id}",
            telemetry=run.telemetry,
        )
        return self._done(state, telemetry=snapshot)

    def open_incident(self, state: WorkflowState) -> WorkflowState:
        run = state["run"]
        device = self._s.devices[run.device_id]
        adapter = self._s.itsm
        try:
            run.incident_number = adapter.create_incident(run.issue, device)
        except Exception as exc:
            self.audit(
                run,
                Stage.INCIDENT,
                f"ITSM ({adapter.name})",
                f"Could not open an incident there, using a local one: {exc}",
            )
            adapter = self._s.itsm_fallback
            run.incident_number = adapter.create_incident(run.issue, device)
        number = run.incident_number
        self.audit(run, Stage.INCIDENT, f"ITSM ({adapter.name})", f"Opened incident {number}", number=number)
        self.itsm(run, lambda itsm: itsm.set_in_progress(number))
        return self._done(state)

    def retrieve_context(self, state: WorkflowState) -> WorkflowState:
        run = state["run"]
        query = f"{run.issue.symptom} {run.issue.details}"
        run.knowledge = self._s.kb.search(query, k=3)
        run.similar_incidents = self._s.history.search(query, k=5)
        runbooks = ", ".join(f"{hit.id} {hit.title}" for hit in run.knowledge) or "none"
        message = f"Found {len(run.knowledge)} runbooks and {len(run.similar_incidents)} similar incidents"
        self.audit(
            run,
            Stage.KNOWLEDGE,
            "Knowledge base",
            message,
            runbooks=[hit.id for hit in run.knowledge],
            similar_incidents=[incident.number for incident in run.similar_incidents],
        )
        self.note(run, f"{message}. Runbooks: {runbooks}")
        return self._done(state)

    def diagnose(self, state: WorkflowState) -> WorkflowState:
        run = state["run"]
        diagnosis, source, details = self._diagnosis(run, state["telemetry"])
        run.diagnosis = diagnosis
        action = diagnosis.proposed_action or "no action"
        self.audit(
            run,
            Stage.DIAGNOSIS,
            f"Diagnosis agent ({source})",
            f"{diagnosis.root_cause}. Proposes {action} with confidence {diagnosis.confidence:.2f}",
            diagnosis=diagnosis.model_dump(mode="json"),
            **details,
        )
        evidence = "; ".join(f"{e.metric} = {e.observed} ({e.interpretation})" for e in diagnosis.evidence)
        self.note(run, f"Diagnosis: {diagnosis.root_cause}. Proposed: {action}. Evidence: {evidence or 'none'}")
        return self._done(state)

    def _diagnosis(self, run: Run, telemetry: TelemetrySnapshot) -> tuple[Diagnosis, str, dict[str, Any]]:
        """The diagnosis, who produced it, and call details. A failed model yields a proposal of nothing."""
        s = self._s
        inputs: dict[str, Any] = {
            "issue": run.issue,
            "telemetry": telemetry,
            "device": s.devices[run.device_id],
            "knowledge": run.knowledge,
            "similar": run.similar_incidents,
            "catalog": s.config.catalog,
        }
        try:
            diagnosis = s.diagnoser.diagnose(**inputs)
        except LLMError as exc:
            details = {**s.llm_details(), "llm_error": str(exc)}
            if s.fallback_diagnoser is None:
                return failed_diagnosis(run.issue, exc), s.provider_name, details
            self.audit(run, Stage.DIAGNOSIS, "Workflow", f"LLM failed, using the offline rules as configured: {exc}")
            return s.fallback_diagnoser.diagnose(**inputs), "offline, fallback", details
        return diagnosis, s.provider_name, s.llm_details()

    def govern(self, state: WorkflowState) -> WorkflowState:
        run, s = state["run"], self._s
        assert run.diagnosis is not None
        now = s.clock()
        action = run.diagnosis.proposed_action
        rate = s.history.success_rate(action, run.diagnosis.category) if action is not None else None
        ctx = s.engine.context(
            diagnosis=run.diagnosis,
            device=s.devices[run.device_id],
            telemetry=state["telemetry"],
            historical_success=rate,
            device_history=s.runs.device_history(run.device_id, now),
            now=now,
        )
        decision = run.decision = s.engine.evaluate(ctx)
        self.audit(
            run,
            Stage.GOVERNANCE,
            "Governance engine",
            f"{decision.verdict.value}: {decision.summary}",
            decision=decision.model_dump(mode="json"),
            # Everything the rules saw, so the verdict can be reproduced from this record alone.
            inputs=ctx.model_dump(mode="json"),
        )
        self.note(run, f"Governance verdict {decision.verdict.value}. {decision.summary}")
        return self._done(state, route=_ROUTES[decision.verdict], reason=f"Automation blocked: {decision.summary}")

    def await_approval(self, state: WorkflowState) -> WorkflowState:
        run = state["run"]
        assert run.diagnosis is not None
        assert run.decision is not None
        run.state = RunState.AWAITING_APPROVAL
        message = f"Awaiting approval for {run.diagnosis.proposed_action}"
        self.audit(run, Stage.APPROVAL, "Workflow", message, reasons=run.decision.summary)
        self.note(run, message)
        return self._done(state)

    # ------------------------------------------------------------ resume graph

    def approval_gate(self, state: WorkflowState) -> WorkflowState:
        run = state["run"]
        approval = run.approval
        assert approval is not None
        comment = f": {approval.comment}" if approval.comment else ""
        message = f"{approval.decision.capitalize()} by {approval.approver}{comment}"
        self.audit(run, Stage.APPROVAL, approval.approver, message, approval=approval.model_dump(mode="json"))
        self.note(run, message)
        route = "execute" if approval.decision == "approved" else "escalate"
        return self._done(state, route=route, reason=f"Approval rejected by {approval.approver}{comment}")

    # ------------------------------------------------------------ shared tail

    def execute(self, state: WorkflowState) -> WorkflowState:
        run = state["run"]
        assert run.diagnosis is not None
        try:
            result = self._s.executor.execute(run.device_id, run.diagnosis, run.decision, run.approval)
        except GovernanceViolation as exc:
            self.audit(run, Stage.ACTION, "Executor", f"Refused: {exc}")
            return self._done(state, route="escalate", reason=f"The executor refused: {exc}")
        run.action_result = result
        message = f"{result.action_id} {result.status}: {result.output}"
        self.audit(run, Stage.ACTION, "Endpoint agent", message, result=result.model_dump(mode="json"))
        self.note(run, f"Remote action {message}")
        route = "validate" if result.status == "succeeded" else "escalate"
        return self._done(state, route=route, reason=f"Remote action {message}")

    def validate(self, state: WorkflowState) -> WorkflowState:
        run = state["run"]
        assert run.action_result is not None
        spec = self._s.config.catalog[run.action_result.action_id]
        result = run.validation = self._s.validator.validate(run.device_id, spec, run.action_result.params)
        table = "; ".join(
            f"{c.metric} {c.op} {c.expected}: observed {c.observed}, {'pass' if c.passed else 'fail'}"
            for c in result.checks
        )
        message = f"{'Recovered' if result.recovered else 'Not recovered'}: {table or 'no success checks'}"
        self.audit(run, Stage.VALIDATION, "Validator", message, validation=result.model_dump(mode="json"))
        self.note(run, f"Validation with fresh telemetry. {message}")
        return self._done(state, route="resolve" if result.recovered else "escalate", reason=f"Validation: {message}")

    def resolve(self, state: WorkflowState) -> WorkflowState:
        run = state["run"]
        assert run.diagnosis is not None
        assert run.action_result is not None
        run.state = RunState.RESOLVED
        run.outcome_note = f"{run.diagnosis.root_cause}. {run.action_result.output}. Recovery confirmed by telemetry."
        self.audit(run, Stage.OUTCOME, "Workflow", f"Resolved: {run.outcome_note}")
        note = run.outcome_note
        self.itsm(run, lambda adapter: adapter.resolve(run.incident_number or "", note))
        return self._done(state)

    def escalate(self, state: WorkflowState) -> WorkflowState:
        run = state["run"]
        run.state = RunState.ESCALATED
        reason = run.outcome_note = state.get("reason") or "Escalated"
        self.audit(run, Stage.OUTCOME, "Workflow", f"Escalated: {reason}")
        self.itsm(run, lambda adapter: adapter.escalate(run.incident_number or "", reason))
        return self._done(state)
