"""SQLite connection, schema and migrations. Only store/ touches sqlite3."""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

# One entry per schema version, applied in order. Never edit a released entry; append a new one.
_MIGRATIONS: tuple[str, ...] = (
    """
    CREATE TABLE runs (
        id TEXT PRIMARY KEY, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, device_id TEXT NOT NULL,
        scenario_id TEXT, state TEXT NOT NULL, verdict TEXT, incident_number TEXT, body TEXT NOT NULL
    );
    CREATE INDEX runs_by_device ON runs (device_id, created_at);
    CREATE TABLE audit_events (
        id INTEGER PRIMARY KEY, run_id TEXT NOT NULL, at TEXT NOT NULL, stage TEXT NOT NULL,
        actor TEXT NOT NULL, message TEXT NOT NULL, data TEXT NOT NULL
    );
    CREATE INDEX audit_by_run ON audit_events (run_id, id);
    -- The audit trail is append-only, enforced by the database rather than by good manners.
    CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit_events
        BEGIN SELECT RAISE(ABORT, 'audit_events is append-only'); END;
    CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit_events
        BEGIN SELECT RAISE(ABORT, 'audit_events is append-only'); END;
    CREATE TABLE telemetry (
        id INTEGER PRIMARY KEY, device_id TEXT NOT NULL, collected_at TEXT NOT NULL, body TEXT NOT NULL
    );
    CREATE INDEX telemetry_by_device ON telemetry (device_id, id);
    CREATE TABLE intake_sessions (
        id TEXT PRIMARY KEY, device_id TEXT NOT NULL, created_at TEXT NOT NULL, status TEXT NOT NULL,
        body TEXT NOT NULL
    );
    CREATE TABLE incidents (
        number TEXT PRIMARY KEY, created_at TEXT NOT NULL, state TEXT NOT NULL, body TEXT NOT NULL
    );
    """,
)


class Database:
    """One shared connection behind a lock: the API runs workflows on several threads."""

    def __init__(self, path: Path | str) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._migrate()

    def _migrate(self) -> None:
        version = int(self._conn.execute("PRAGMA user_version").fetchone()[0])
        if version > len(_MIGRATIONS):
            raise RuntimeError(f"database is at schema {version}, newer than this code ({len(_MIGRATIONS)})")
        for number, script in enumerate(_MIGRATIONS[version:], start=version + 1):
            self._conn.executescript(f"BEGIN; {script} PRAGMA user_version = {number}; COMMIT;")

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            self._conn.execute("COMMIT")

    def query(self, sql: str, params: Sequence[Any] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def close(self) -> None:
        with self._lock:
            self._conn.close()
