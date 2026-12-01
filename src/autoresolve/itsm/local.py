"""The default ITSM: incidents in SQLite. Also the fallback when a remote ITSM cannot open an incident."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from autoresolve.itsm.base import ITSMError, description, short_description
from autoresolve.models import Device, IssueSummary, utcnow
from autoresolve.store.incidents_repo import IncidentsRepo

# Fallback incidents get their own prefix, so they can never be mistaken for ones in the remote system.
FALLBACK_PREFIX = "LOC"


class LocalITSM:
    name = "local"

    def __init__(self, repo: IncidentsRepo, *, assignment_group: str = "Service Desk", prefix: str = "INC") -> None:
        self._repo = repo
        self._group = assignment_group
        self._prefix = prefix

    def create_incident(self, issue: IssueSummary, device: Device) -> str:
        body: dict[str, Any] = {
            "state": "new",
            "short_description": short_description(issue),
            "description": description(issue, device),
            "category": issue.category,
            "urgency": issue.urgency,
            "caller": issue.caller,
            "device_id": device.id,
            "assignment_group": None,
            "work_notes": [],
            "close_notes": None,
        }
        return self._repo.create(self._prefix, body, utcnow())

    def add_work_note(self, number: str, text: str) -> None:
        self._change(number, lambda body: _append_note(body, text))

    def set_in_progress(self, number: str) -> None:
        self._change(number, lambda body: body.update(state="in_progress"))

    def resolve(self, number: str, close_notes: str) -> None:
        self._change(number, lambda body: body.update(state="resolved", close_notes=close_notes))

    def escalate(self, number: str, reason: str) -> None:
        def change(body: dict[str, Any]) -> None:
            body.update(state="escalated", assignment_group=self._group)
            _append_note(body, f"Escalated: {reason}")

        self._change(number, change)

    def get(self, number: str) -> dict[str, Any]:
        body = self._repo.get(number)
        if body is None:
            raise ITSMError(f"incident {number} not found")
        return body

    def list_recent(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._repo.list_recent(limit)

    def _change(self, number: str, change: Callable[[dict[str, Any]], None]) -> None:
        if not self._repo.change(number, change):
            raise ITSMError(f"incident {number} not found")


def _append_note(body: dict[str, Any], text: str) -> None:
    body["work_notes"].append({"at": utcnow().isoformat(), "text": text})
