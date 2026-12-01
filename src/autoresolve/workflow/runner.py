"""Starts and resumes runs. An exception inside a run escalates it, so it is never silently lost.

Killing the process mid-run is not covered: such a run stays `running` until someone looks at it.
"""

from __future__ import annotations

import threading
import uuid
from typing import TYPE_CHECKING, Any

from autoresolve.models import Approval, IssueSummary, Run, RunState
from autoresolve.workflow.graph import build_main_graph, build_resume_graph
from autoresolve.workflow.nodes import Nodes
from autoresolve.workflow.state import Stage

if TYPE_CHECKING:
    from autoresolve.services import Services


class WorkflowRunner:
    def __init__(self, services: Services) -> None:
        self._s = services
        self._nodes = Nodes(services)
        self._main = build_main_graph(self._nodes)
        self._resume = build_resume_graph(self._nodes)
        # One run at a time per device: two at once could each pass the rate limit, or undo each other.
        self._locks = {device_id: threading.Lock() for device_id in services.devices}

    def start(self, issue: IssueSummary, *, scenario_id: str | None = None, **intake: Any) -> Run:
        """Run the main graph. `intake` holds conversation details for the audit trail."""
        now = self._s.clock()
        run = Run(
            id=f"run-{uuid.uuid4().hex[:10]}",
            created_at=now,
            updated_at=now,
            device_id=issue.device_id,
            scenario_id=scenario_id,
            issue=issue,
        )
        with self._locks[run.device_id]:
            self._s.runs.save(run)
            message = f"{issue.caller} reported: {issue.symptom}"
            self._nodes.audit(run, Stage.INTAKE, "Intake agent", message, issue=issue.model_dump(mode="json"), **intake)
            return self._invoke(self._main, run)

    def resume(self, run_id: str, approval: Approval) -> Run:
        """Record the decision (exactly once) and continue from the stored run."""
        run = self._s.runs.record_approval(run_id, approval)
        with self._locks[run.device_id]:
            return self._invoke(self._resume, run)

    def _invoke(self, graph: Any, run: Run) -> Run:
        try:
            result: Run = graph.invoke({"run": run})["run"]
        except Exception as exc:
            return self._fail(run.id, exc)
        return result

    def _fail(self, run_id: str, exc: Exception) -> Run:
        """Hand an unexpected failure to a person. Starts from the last saved run, which is known to be valid."""
        run = self._s.runs.get(run_id)
        run.state = RunState.ESCALATED
        reason = run.outcome_note = f"Internal error: {type(exc).__name__}: {exc}"
        self._nodes.audit(run, Stage.OUTCOME, "Workflow", f"Escalated: {reason}")
        if run.incident_number is not None:
            self._nodes.itsm(run, lambda adapter: adapter.escalate(run.incident_number or "", reason))
        self._s.runs.save(run)
        return run
