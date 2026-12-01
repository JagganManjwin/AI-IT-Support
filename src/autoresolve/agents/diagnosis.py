"""Diagnosis: propose a root cause and at most one action. Proposing is all it can do."""

from __future__ import annotations

import json
from typing import Any, Protocol

from autoresolve.agents.prompts import DIAGNOSIS_SYSTEM
from autoresolve.governance.catalog import ActionSpec
from autoresolve.llm.base import LLMProvider
from autoresolve.models import (
    Device,
    Diagnosis,
    IssueSummary,
    KnowledgeHit,
    SimilarIncident,
    TelemetrySnapshot,
)


class Diagnoser(Protocol):
    def diagnose(
        self,
        *,
        issue: IssueSummary,
        telemetry: TelemetrySnapshot,
        device: Device,
        knowledge: list[KnowledgeHit],
        similar: list[SimilarIncident],
        catalog: dict[str, ActionSpec],
    ) -> Diagnosis: ...


def failed_diagnosis(issue: IssueSummary, error: Exception) -> Diagnosis:
    """What an unavailable model amounts to: no proposal and no confidence, which governance blocks."""
    return Diagnosis(
        root_cause=f"Diagnosis unavailable: {error}",
        category=issue.category,
        confidence=0.0,
        evidence=[],
        proposed_action=None,
        reasoning="No diagnosis was produced, so nothing is proposed and a person takes over.",
    )


def relevant_kb_refs(knowledge: list[KnowledgeHit], action: str | None) -> list[str]:
    return [hit.id for hit in knowledge if action is not None and hit.action_id == action]


class LLMDiagnoser:
    def __init__(self, provider: LLMProvider) -> None:
        self._provider = provider

    def diagnose(
        self,
        *,
        issue: IssueSummary,
        telemetry: TelemetrySnapshot,
        device: Device,
        knowledge: list[KnowledgeHit],
        similar: list[SimilarIncident],
        catalog: dict[str, ActionSpec],
    ) -> Diagnosis:
        facts = {
            "issue": issue.model_dump(),
            "device": device.model_dump(),
            "telemetry": telemetry.compact(),
            "knowledge": [hit.model_dump(exclude={"score"}) for hit in knowledge],
            "similar_incidents": [incident.model_dump(exclude={"score"}) for incident in similar],
            "catalog": [_catalog_row(spec) for spec in catalog.values()],
        }
        diagnosis = self._provider.structured(
            system=DIAGNOSIS_SYSTEM, user=json.dumps(facts, ensure_ascii=False), schema=Diagnosis
        )
        # A citation to a runbook that was never retrieved is invented; do not show it to an approver.
        retrieved = {hit.id for hit in knowledge}
        return diagnosis.model_copy(update={"kb_refs": [ref for ref in diagnosis.kb_refs if ref in retrieved]})


def _catalog_row(spec: ActionSpec) -> dict[str, Any]:
    return {
        "id": spec.id,
        "title": spec.title,
        "risk": spec.risk,
        "params": {name: param.model_dump(exclude_none=True) for name, param in spec.params.items()},
        "preconditions": [f"{check.metric} {check.op} {check.value}" for check in spec.preconditions],
    }
