"""Past incidents: similar cases for the diagnosis, and success rates for rule G-12."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from autoresolve.knowledge.bm25 import BM25Index
from autoresolve.models import SimilarIncident


class PastIncident(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    number: str
    opened_at: datetime
    short_description: str
    category: str
    device_model: str
    resolution_action: str | None
    outcome: Literal["resolved", "escalated"]
    resolution_notes: str


class IncidentHistory:
    def __init__(self, incidents: list[PastIncident]) -> None:
        self.incidents = incidents
        self._index = BM25Index([f"{i.short_description} {i.category}" for i in incidents])

    @classmethod
    def load(cls, path: Path) -> IncidentHistory:
        lines = path.read_text(encoding="utf-8").splitlines()
        return cls([PastIncident.model_validate_json(line) for line in lines if line])

    def search(self, query: str, k: int = 5) -> list[SimilarIncident]:
        return [
            SimilarIncident(
                number=self.incidents[i].number,
                short_description=self.incidents[i].short_description,
                category=self.incidents[i].category,
                resolution_action=self.incidents[i].resolution_action,
                outcome=self.incidents[i].outcome,
                score=round(score, 3),
            )
            for i, score in self._index.search(query, k)
        ]

    def success_rate(self, action_id: str, category: str) -> tuple[float, int] | None:
        """(rate, sample size), or None with no history: absence of evidence is not a rate of zero."""
        outcomes = [i.outcome for i in self.incidents if i.resolution_action == action_id and i.category == category]
        return (outcomes.count("resolved") / len(outcomes), len(outcomes)) if outcomes else None
