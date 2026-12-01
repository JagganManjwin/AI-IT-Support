"""KPIs, computed from stored runs so that they can never disagree with them."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from statistics import median

from pydantic import BaseModel, Field

from autoresolve.models import Run, RunState, Verdict


class Metrics(BaseModel):
    runs: int
    resolved: int
    escalated: int
    awaiting_approval: int
    auto_resolution_rate: float = Field(description="Resolved with a SAFE verdict and no person, of all runs")
    approval_rate: float = Field(description="Needed approval, of runs with a verdict")
    blocked_rate: float = Field(description="Blocked, of runs with a verdict")
    escalation_rate: float = Field(description="Escalated to a person, of all runs")
    median_seconds_to_resolve: float | None = Field(description="Run start to resolution, resolved runs only")
    by_verdict: dict[str, int]
    by_category: dict[str, int]


def compute_metrics(runs: list[Run]) -> Metrics:
    states = Counter(run.state for run in runs)
    verdicts = Counter(run.decision.verdict for run in runs if run.decision is not None)
    decided = sum(verdicts.values())
    durations = [(r.updated_at - r.created_at).total_seconds() for r in runs if r.state is RunState.RESOLVED]
    return Metrics(
        runs=len(runs),
        resolved=states[RunState.RESOLVED],
        escalated=states[RunState.ESCALATED],
        awaiting_approval=states[RunState.AWAITING_APPROVAL],
        auto_resolution_rate=_rate(runs, lambda r: r.state is RunState.RESOLVED and _verdict(r) is Verdict.SAFE),
        approval_rate=verdicts[Verdict.APPROVAL] / decided if decided else 0.0,
        blocked_rate=verdicts[Verdict.BLOCKED] / decided if decided else 0.0,
        escalation_rate=_rate(runs, lambda r: r.state is RunState.ESCALATED),
        median_seconds_to_resolve=round(median(durations), 2) if durations else None,
        by_verdict={verdict.value: verdicts[verdict] for verdict in Verdict},
        by_category=dict(Counter(r.diagnosis.category if r.diagnosis else r.issue.category for r in runs)),
    )


def _verdict(run: Run) -> Verdict | None:
    return run.decision.verdict if run.decision is not None else None


def _rate(runs: list[Run], condition: Callable[[Run], bool]) -> float:
    return sum(condition(run) for run in runs) / len(runs) if runs else 0.0
