"""The audit trail. Append and read; the database itself refuses anything else."""

from __future__ import annotations

import json
from typing import Any

from autoresolve.models import AuditEvent
from autoresolve.store.db import Database


class AuditRepo:
    def __init__(self, db: Database) -> None:
        self._db = db

    def append(self, event: AuditEvent) -> None:
        body = event.model_dump(mode="json")
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO audit_events (run_id, at, stage, actor, message, data) VALUES (?, ?, ?, ?, ?, ?)",
                (body["run_id"], body["at"], body["stage"], body["actor"], body["message"], json.dumps(body["data"])),
            )

    def for_run(self, run_id: str) -> list[AuditEvent]:
        """In the order they happened."""
        return self._read("SELECT * FROM audit_events WHERE run_id = ? ORDER BY id", (run_id,))

    def recent(self, limit: int = 200, stage: str | None = None) -> list[AuditEvent]:
        """Newest first."""
        return self._read(
            "SELECT * FROM audit_events WHERE (?1 IS NULL OR stage = ?1) ORDER BY id DESC LIMIT ?2", (stage, limit)
        )

    def _read(self, sql: str, params: tuple[Any, ...]) -> list[AuditEvent]:
        return [
            AuditEvent(
                run_id=row["run_id"],
                at=row["at"],
                stage=row["stage"],
                actor=row["actor"],
                message=row["message"],
                data=json.loads(row["data"]),
            )
            for row in self._db.query(sql, params)
        ]
