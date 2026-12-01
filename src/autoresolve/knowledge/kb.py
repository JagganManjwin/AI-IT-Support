"""Approved runbooks: the procedures a diagnosis is expected to cite."""

from __future__ import annotations

import re
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict

from autoresolve.knowledge.bm25 import BM25Index
from autoresolve.models import KnowledgeHit

_FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n(.*)\Z", re.DOTALL)


class Runbook(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    title: str
    category: str
    action_id: str | None
    symptoms: list[str]
    body: str

    @property
    def searchable_text(self) -> str:
        """Symptoms count twice: they are written in the words employees use."""
        symptoms = " ".join(self.symptoms)
        return f"{self.title} {symptoms} {symptoms} {self.body}"

    @property
    def excerpt(self) -> str:
        """The first section's text, which says when the runbook applies."""
        text = re.sub(r"\A\s*##[^\n]*\n", "", self.body).split("\n##")[0]
        flat = " ".join(text.split())
        return flat if len(flat) <= 280 else flat[:280].rsplit(" ", 1)[0] + " …"


def parse_runbook(text: str) -> Runbook:
    match = _FRONT_MATTER.match(text)
    if match is None:
        raise ValueError("runbook has no front matter")
    return Runbook.model_validate({**yaml.safe_load(match.group(1)), "body": match.group(2)})


class KnowledgeBase:
    def __init__(self, runbooks: list[Runbook]) -> None:
        self.runbooks = runbooks
        self._index = BM25Index([runbook.searchable_text for runbook in runbooks])

    @classmethod
    def load(cls, directory: Path) -> KnowledgeBase:
        paths = sorted(directory.glob("*.md"))
        if not paths:
            raise ValueError(f"no runbooks in {directory}")
        return cls([parse_runbook(path.read_text(encoding="utf-8")) for path in paths])

    def search(self, query: str, k: int = 3) -> list[KnowledgeHit]:
        return [
            KnowledgeHit(
                id=self.runbooks[i].id,
                title=self.runbooks[i].title,
                action_id=self.runbooks[i].action_id,
                score=round(score, 3),
                excerpt=self.runbooks[i].excerpt,
            )
            for i, score in self._index.search(query, k)
        ]
