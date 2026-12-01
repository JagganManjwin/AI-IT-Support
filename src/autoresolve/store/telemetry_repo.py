"""Telemetry history, for sparklines and for reproducing decisions."""

from __future__ import annotations

from autoresolve.models import TelemetrySnapshot
from autoresolve.store.db import Database


class TelemetryRepo:
    # The console polls, so history is capped. Decisions stay reproducible: runs keep their own snapshots.
    KEEP_PER_DEVICE = 500

    def __init__(self, db: Database) -> None:
        self._db = db

    def save(self, snapshot: TelemetrySnapshot) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO telemetry (device_id, collected_at, body) VALUES (?, ?, ?)",
                (snapshot.device_id, snapshot.collected_at.isoformat(), snapshot.model_dump_json()),
            )
            conn.execute(
                "DELETE FROM telemetry WHERE device_id = ? AND id <= (SELECT id FROM telemetry "
                "WHERE device_id = ? ORDER BY id DESC LIMIT 1 OFFSET ?)",
                (snapshot.device_id, snapshot.device_id, self.KEEP_PER_DEVICE),
            )

    def history(self, device_id: str, limit: int = 50) -> list[TelemetrySnapshot]:
        """The latest snapshots, oldest first, so charts read left to right."""
        rows = self._db.query(
            "SELECT body FROM telemetry WHERE device_id = ? ORDER BY id DESC LIMIT ?", (device_id, limit)
        )
        return [TelemetrySnapshot.model_validate_json(row["body"]) for row in reversed(rows)]
