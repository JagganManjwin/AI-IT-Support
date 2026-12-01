"""Intake sessions: the employee's side of the conversation before a run exists."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from autoresolve.models import ChatTurn, IssueSummary, utcnow
from autoresolve.store.db import Database


class IntakeSession(BaseModel):
    id: str
    device_id: str
    status: Literal["gathering", "ready", "submitted"]
    turns: list[ChatTurn]
    questions_asked: int = Field(default=0, ge=0, le=2, description="Hard cap: 2")
    summary: IssueSummary | None = None
    run_id: str | None = None
    scenario_id: str | None = Field(default=None, description="Set when started from the scenario lab")
    agent_calls: list[dict[str, Any]] = Field(default_factory=list, description="LLM calls and failures, for audit")


class SessionNotFound(KeyError):
    """No session with this id."""


class SessionConflict(Exception):
    """The session is not in the right status for this step."""


class SessionsRepo:
    def __init__(self, db: Database) -> None:
        self._db = db

    def save(self, session: IntakeSession) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO intake_sessions (id, device_id, created_at, status, body) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT (id) DO UPDATE SET status = excluded.status, body = excluded.body",
                (
                    session.id,
                    session.device_id,
                    utcnow().isoformat(),
                    session.status,
                    session.model_dump_json(),
                ),
            )

    def get(self, session_id: str) -> IntakeSession:
        rows = self._db.query("SELECT body FROM intake_sessions WHERE id = ?", (session_id,))
        if not rows:
            raise SessionNotFound(session_id)
        return IntakeSession.model_validate_json(rows[0]["body"])

    def claim_for_submission(self, session_id: str) -> IntakeSession:
        """ready -> submitted exactly once, so a double click cannot start two runs."""
        with self._db.transaction() as conn:
            row = conn.execute("SELECT body FROM intake_sessions WHERE id = ?", (session_id,)).fetchone()
            if row is None:
                raise SessionNotFound(session_id)
            session = IntakeSession.model_validate_json(row["body"])
            if session.status != "ready":
                raise SessionConflict(f"session {session_id} is {session.status}, not ready")
            session.status = "submitted"
            conn.execute(
                "UPDATE intake_sessions SET status = ?, body = ? WHERE id = ?",
                (session.status, session.model_dump_json(), session_id),
            )
        return session
