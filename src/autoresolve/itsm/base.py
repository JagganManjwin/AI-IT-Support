"""The ITSM contract. The workflow only ever sees this interface (ADR-006)."""

from __future__ import annotations

from typing import Any, Protocol

from autoresolve.models import Device, IssueSummary

SHORT_DESCRIPTION_LIMIT = 160


class ITSMError(Exception):
    """The ticketing system failed. Recorded in the audit trail; never allowed to change a safety decision."""


class ITSMAdapter(Protocol):
    name: str

    def create_incident(self, issue: IssueSummary, device: Device) -> str: ...  # returns the number
    def add_work_note(self, number: str, text: str) -> None: ...
    def set_in_progress(self, number: str) -> None: ...
    def resolve(self, number: str, close_notes: str) -> None: ...
    def escalate(self, number: str, reason: str) -> None: ...
    def get(self, number: str) -> dict[str, Any]: ...
    def list_recent(self, limit: int = 50) -> list[dict[str, Any]]: ...


def short_description(issue: IssueSummary) -> str:
    return issue.symptom[:SHORT_DESCRIPTION_LIMIT]


def description(issue: IssueSummary, device: Device) -> str:
    return f"{issue.details}\n\nDevice: {device.id} ({device.model}, {device.os})\nCaller: {issue.caller}"
