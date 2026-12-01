"""Intake sessions. The repository itself arrives in Phase 7."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from autoresolve.models import ChatTurn, IssueSummary


class IntakeSession(BaseModel):
    id: str
    device_id: str
    status: Literal["gathering", "ready", "submitted"]
    turns: list[ChatTurn]
    questions_asked: int = Field(default=0, ge=0, le=2, description="Hard cap: 2")
    summary: IssueSummary | None = None
    run_id: str | None = None
    scenario_id: str | None = Field(default=None, description="Set when started from the scenario lab")
