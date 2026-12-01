"""Runs: the single source of truth for a case, from which a paused workflow resumes (ADR-002)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta

from autoresolve.governance.engine import DeviceHistory
from autoresolve.invariants import check_invariants
from autoresolve.models import Approval, Run, RunState, Verdict, utcnow
from autoresolve.store.db import Database

_WINDOW = timedelta(hours=24)


class RunNotFound(KeyError):
    """No run with this id."""


class NotAwaitingApproval(Exception):
    """The run is not (or is no longer) waiting for a decision."""


class RunsRepo:
    def __init__(self, db: Database, clock: Callable[[], datetime] = utcnow) -> None:
        self._db = db
        self._clock = clock

    def save(self, run: Run) -> None:
        check_invariants(run)
        run.updated_at = self._clock()
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO runs (id, created_at, updated_at, device_id, scenario_id, state, verdict, "
                "incident_number, body) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET "
                "updated_at = excluded.updated_at, state = excluded.state, verdict = excluded.verdict, "
                "incident_number = excluded.incident_number, body = excluded.body",
                (
                    run.id,
                    run.created_at.isoformat(),
                    run.updated_at.isoformat(),
                    run.device_id,
                    run.scenario_id,
                    run.state.value,
                    run.decision.verdict.value if run.decision is not None else None,
                    run.incident_number,
                    run.model_dump_json(),
                ),
            )

    def get(self, run_id: str) -> Run:
        rows = self._db.query("SELECT body FROM runs WHERE id = ?", (run_id,))
        if not rows:
            raise RunNotFound(run_id)
        return Run.model_validate_json(rows[0]["body"])

    def list_recent(
        self, *, state: RunState | None = None, verdict: Verdict | None = None, limit: int | None = 100
    ) -> list[Run]:
        """Newest first."""
        rows = self._db.query(
            "SELECT body FROM runs WHERE (?1 IS NULL OR state = ?1) AND (?2 IS NULL OR verdict = ?2) "
            "ORDER BY created_at DESC, rowid DESC LIMIT ?3",
            (state.value if state else None, verdict.value if verdict else None, -1 if limit is None else limit),
        )
        return [Run.model_validate_json(row["body"]) for row in rows]

    def record_approval(self, run_id: str, approval: Approval) -> Run:
        """Attach a decision exactly once. Of two simultaneous reviewers, the second gets NotAwaitingApproval."""
        with self._db.transaction() as conn:
            row = conn.execute("SELECT body FROM runs WHERE id = ?", (run_id,)).fetchone()
            if row is None:
                raise RunNotFound(run_id)
            run = Run.model_validate_json(row["body"])
            if run.state is not RunState.AWAITING_APPROVAL:
                raise NotAwaitingApproval(f"run {run_id} is {run.state.value}")
            run.approval, run.state, run.updated_at = approval, RunState.RUNNING, self._clock()
            check_invariants(run)
            conn.execute(
                "UPDATE runs SET state = ?, updated_at = ?, body = ? WHERE id = ?",
                (run.state.value, run.updated_at.isoformat(), run.model_dump_json(), run_id),
            )
        return run

    def device_history(self, device_id: str, now: datetime) -> DeviceHistory:
        """What rules G-13 and G-14 need to know about the last 24 hours on this device."""
        rows = self._db.query("SELECT body FROM runs WHERE device_id = ? ORDER BY created_at", (device_id,))
        automated, failed = 0, []
        for row in rows:
            run = Run.model_validate_json(row["body"])
            result = run.action_result
            # "rejected" means the executor declined to run it, so nothing happened on the device.
            if result is None or result.status == "rejected" or result.executed_at < now - _WINDOW:
                continue
            if run.decision is not None and run.decision.verdict is Verdict.SAFE:
                automated += 1
            not_recovered = run.validation is not None and not run.validation.recovered
            if (result.status == "failed" or not_recovered) and result.action_id not in failed:
                failed.append(result.action_id)
        return DeviceHistory(auto_actions_24h=automated, failed_actions_24h=failed)
