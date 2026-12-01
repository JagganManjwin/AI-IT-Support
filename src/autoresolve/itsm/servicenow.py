"""ServiceNow Table API adapter, for a free Personal Developer Instance (PDI)."""

from __future__ import annotations

import re
from typing import Any

import httpx

from autoresolve.itsm.base import ITSMError, description, short_description
from autoresolve.models import Device, IssueSummary

_TABLE = "/api/now/table/incident"
_NUMBER = re.compile(r"[A-Z]+\d+")
_TIMEOUT_S = 15.0
_CATEGORY = {
    "storage": "hardware",
    "performance": "hardware",
    "network": "network",
    "vpn": "network",
    "application": "software",
    "printing": "software",
    "security": "inquiry",
    "other": "inquiry",
}
_URGENCY = {"high": "1", "medium": "2", "low": "3"}


class ServiceNowITSM:
    name = "servicenow"

    def __init__(
        self,
        *,
        instance: str,
        user: str,
        password: str,
        assignment_group: str,
        close_code: str,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._group = assignment_group
        self._close_code = close_code
        self._sys_ids: dict[str, str] = {}
        self._client = httpx.Client(
            base_url=instance.rstrip("/"),
            auth=(user, password),
            headers={"Accept": "application/json"},
            timeout=_TIMEOUT_S,
            transport=transport,
        )

    def create_incident(self, issue: IssueSummary, device: Device) -> str:
        record = self._request(
            "POST",
            _TABLE,
            params={"sysparm_input_display_value": "true", "sysparm_fields": "sys_id,number"},
            body={
                "short_description": short_description(issue),
                "description": description(issue, device),
                "category": _CATEGORY[issue.category],
                "urgency": _URGENCY[issue.urgency],
                "impact": "2",
                "contact_type": "virtual_agent",
                "assignment_group": self._group,
            },
        )
        try:
            number, sys_id = str(record["number"]), str(record["sys_id"])
        except (KeyError, TypeError) as exc:
            raise ITSMError(f"create returned no number: {record!r}") from exc
        self._sys_ids[number] = sys_id
        return number

    def add_work_note(self, number: str, text: str) -> None:
        self._patch(number, {"work_notes": text})

    def set_in_progress(self, number: str) -> None:
        self._patch(number, {"state": "2"})

    def resolve(self, number: str, close_notes: str) -> None:
        self._patch(number, {"state": "6", "close_code": self._close_code, "close_notes": close_notes})

    def escalate(self, number: str, reason: str) -> None:
        # The group is configured by name, and reference fields take names only with this parameter.
        self._patch(
            number,
            {"state": "2", "assignment_group": self._group, "work_notes": f"Escalated: {reason}"},
            params={"sysparm_input_display_value": "true"},
        )

    def get(self, number: str) -> dict[str, Any]:
        # The number goes into an encoded query, where ^ and = have meaning.
        if not _NUMBER.fullmatch(number):
            raise ITSMError(f"not an incident number: {number!r}")
        records = self._request("GET", _TABLE, params={"sysparm_query": f"number={number}", "sysparm_limit": "1"})
        if not isinstance(records, list) or not records:
            raise ITSMError(f"incident {number} not found")
        record: dict[str, Any] = records[0]
        self._sys_ids[number] = str(record.get("sys_id", ""))
        return record

    def list_recent(self, limit: int = 50) -> list[dict[str, Any]]:
        records = self._request(
            "GET",
            _TABLE,
            params={
                "sysparm_query": "contact_type=virtual_agent^ORDERBYDESCsys_created_on",
                "sysparm_limit": str(limit),
            },
        )
        return records if isinstance(records, list) else []

    def _patch(self, number: str, body: dict[str, str], params: dict[str, str] | None = None) -> None:
        if number not in self._sys_ids:
            self.get(number)
        self._request("PATCH", f"{_TABLE}/{self._sys_ids[number]}", params=params, body=body)

    def _request(
        self, method: str, path: str, *, params: dict[str, str] | None = None, body: dict[str, str] | None = None
    ) -> Any:
        """One retry on a timeout or 5xx: PDIs are slow to wake. A 4xx is our mistake and is not retried."""
        error = ""
        for _ in range(2):
            try:
                response = self._client.request(method, path, params=params, json=body)
            except httpx.TimeoutException as exc:
                error = f"timeout ({type(exc).__name__})"
                continue
            except httpx.HTTPError as exc:
                raise ITSMError(f"{method} {path}: {exc}") from exc
            if response.is_success:
                return self._result(response)
            error = f"HTTP {response.status_code}: {response.text[:500]}"
            if response.status_code < 500:
                break
        raise ITSMError(f"{method} {path}: {error}")

    @staticmethod
    def _result(response: httpx.Response) -> Any:
        """A hibernating PDI answers 200 with an HTML page, which must not pass for success."""
        try:
            return response.json()["result"]
        except (ValueError, KeyError, TypeError) as exc:
            raise ITSMError(f"unexpected response (is the instance awake?): {response.text[:200]}") from exc
