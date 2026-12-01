"""Storage for the local ITSM. Incident bodies are JSON because their shape belongs to the ITSM, not to us."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime
from typing import Any

from autoresolve.store.db import Database

_FIRST_NUMBER = 10001


class IncidentsRepo:
    def __init__(self, db: Database) -> None:
        self._db = db

    def create(self, prefix: str, body: dict[str, Any], created_at: datetime) -> str:
        """Number and insert in one transaction, so two runs can never share a number."""
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT MAX(CAST(SUBSTR(number, ?) AS INTEGER)) AS last FROM incidents WHERE SUBSTR(number, 1, ?) = ?",
                (len(prefix) + 1, len(prefix), prefix),
            ).fetchone()
            number = f"{prefix}{(row['last'] or _FIRST_NUMBER - 1) + 1:07d}"
            stored = {**body, "number": number, "created_at": created_at.isoformat()}
            conn.execute(
                "INSERT INTO incidents (number, created_at, state, body) VALUES (?, ?, ?, ?)",
                (number, created_at.isoformat(), stored["state"], json.dumps(stored)),
            )
        return number

    def change(self, number: str, change: Callable[[dict[str, Any]], None]) -> bool:
        """Read, modify and write in one transaction. False if there is no such incident."""
        with self._db.transaction() as conn:
            row = conn.execute("SELECT body FROM incidents WHERE number = ?", (number,)).fetchone()
            if row is None:
                return False
            body = json.loads(row["body"])
            change(body)
            conn.execute(
                "UPDATE incidents SET state = ?, body = ? WHERE number = ?", (body["state"], json.dumps(body), number)
            )
        return True

    def get(self, number: str) -> dict[str, Any] | None:
        rows = self._db.query("SELECT body FROM incidents WHERE number = ?", (number,))
        return json.loads(rows[0]["body"]) if rows else None

    def list_recent(self, limit: int) -> list[dict[str, Any]]:
        rows = self._db.query("SELECT body FROM incidents ORDER BY created_at DESC, number DESC LIMIT ?", (limit,))
        return [json.loads(row["body"]) for row in rows]
