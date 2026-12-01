"""ServiceNow contract: exact method, path, query and JSON body for every operation (INTEGRATIONS.md 5.2)."""

from __future__ import annotations

import base64
import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from helpers import CONFIG, build_issue

from autoresolve.config_files import load_fleet
from autoresolve.itsm.base import ITSMError
from autoresolve.itsm.servicenow import ServiceNowITSM

DEVICE = load_fleet(CONFIG / "fleet.yaml")[0]
TABLE = "/api/now/table/incident"
CREATED = {"sys_id": "abc123", "number": "INC0012345"}

Responder = Callable[[httpx.Request], httpx.Response]


class Server:
    """Records requests. Replies from a list, repeating the last reply."""

    def __init__(self, *replies: httpx.Response | Exception) -> None:
        self.requests: list[httpx.Request] = []
        self._replies = list(replies)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        reply = self._replies.pop(0) if len(self._replies) > 1 else self._replies[0]
        if isinstance(reply, Exception):
            raise reply
        return reply

    @property
    def last(self) -> httpx.Request:
        return self.requests[-1]


def result(value: Any, status: int = 200) -> httpx.Response:
    return httpx.Response(status, json={"result": value})


def adapter(server: Server) -> ServiceNowITSM:
    return ServiceNowITSM(
        instance="https://dev00000.service-now.com/",
        user="integration",
        password="not-a-real-password",
        assignment_group="Service Desk",
        close_code="Solution provided",
        transport=httpx.MockTransport(server),
    )


def with_incident(*later: httpx.Response | Exception) -> tuple[ServiceNowITSM, Server]:
    """An adapter that has created an incident, so its sys_id is cached."""
    server = Server(result(CREATED, 201), *(later or (result({}),)))
    itsm = adapter(server)
    assert itsm.create_incident(build_issue(), DEVICE) == "INC0012345"
    return itsm, server


def sent(request: httpx.Request) -> tuple[str, str, dict[str, str], Any]:
    body = json.loads(request.content) if request.content else None
    return request.method, request.url.path, dict(request.url.params), body


def test_create() -> None:
    server = Server(result(CREATED, 201))
    issue = build_issue(symptom="s" * 200, category="vpn", urgency="high", details="No VPN since morning")
    assert adapter(server).create_incident(issue, DEVICE) == "INC0012345"
    method, path, params, body = sent(server.last)
    assert (method, path) == ("POST", TABLE)
    assert params == {"sysparm_input_display_value": "true", "sysparm_fields": "sys_id,number"}
    assert body == {
        "short_description": "s" * 160,
        "description": "No VPN since morning\n\nDevice: LT-0142 (Latitude 7440, Windows 11)\nCaller: Priya Nair",
        "category": "network",
        "urgency": "1",
        "impact": "2",
        "contact_type": "virtual_agent",
        "assignment_group": "Service Desk",
    }


def test_requests_are_authenticated_json() -> None:
    _, server = with_incident()
    expected = base64.b64encode(b"integration:not-a-real-password").decode()
    assert server.last.headers["authorization"] == f"Basic {expected}"
    assert server.last.headers["accept"] == "application/json"
    assert server.last.url.host == "dev00000.service-now.com"
    assert server.last.extensions["timeout"]["read"] == 15.0


@pytest.mark.parametrize(
    ("category", "mapped"),
    [
        ("storage", "hardware"),
        ("performance", "hardware"),
        ("network", "network"),
        ("vpn", "network"),
        ("application", "software"),
        ("printing", "software"),
        ("security", "inquiry"),
        ("other", "inquiry"),
    ],
)
def test_category_mapping(category: str, mapped: str) -> None:
    server = Server(result(CREATED, 201))
    adapter(server).create_incident(build_issue(category=category), DEVICE)
    assert sent(server.last)[3]["category"] == mapped


@pytest.mark.parametrize(("urgency", "mapped"), [("high", "1"), ("medium", "2"), ("low", "3")])
def test_urgency_mapping(urgency: str, mapped: str) -> None:
    server = Server(result(CREATED, 201))
    adapter(server).create_incident(build_issue(urgency=urgency), DEVICE)
    assert sent(server.last)[3]["urgency"] == mapped


@pytest.mark.parametrize(
    ("operation", "params", "body"),
    [
        (lambda s: s.add_work_note("INC0012345", "note"), {}, {"work_notes": "note"}),
        (lambda s: s.set_in_progress("INC0012345"), {}, {"state": "2"}),
        (
            lambda s: s.resolve("INC0012345", "fixed"),
            {},
            {"state": "6", "close_code": "Solution provided", "close_notes": "fixed"},
        ),
        (
            lambda s: s.escalate("INC0012345", "blocked"),
            {"sysparm_input_display_value": "true"},
            {"state": "2", "assignment_group": "Service Desk", "work_notes": "Escalated: blocked"},
        ),
    ],
)
def test_updates(operation: Callable[[ServiceNowITSM], None], params: dict[str, str], body: dict[str, str]) -> None:
    itsm, server = with_incident()
    operation(itsm)
    assert sent(server.last) == ("PATCH", f"{TABLE}/abc123", params, body)
    assert len(server.requests) == 2  # create, then one update: the sys_id came from the cache


def test_get() -> None:
    server = Server(result([{"sys_id": "abc123", "number": "INC0012345"}]))
    assert adapter(server).get("INC0012345")["sys_id"] == "abc123"
    assert sent(server.last) == (
        "GET",
        TABLE,
        {"sysparm_query": "number=INC0012345", "sysparm_limit": "1"},
        None,
    )


def test_list_recent() -> None:
    server = Server(result([CREATED]))
    assert adapter(server).list_recent(limit=7) == [CREATED]
    assert sent(server.last) == (
        "GET",
        TABLE,
        {"sysparm_query": "contact_type=virtual_agent^ORDERBYDESCsys_created_on", "sysparm_limit": "7"},
        None,
    )


def test_unknown_sys_id_is_looked_up_once() -> None:
    server = Server(result([{"sys_id": "xyz", "number": "INC0099999"}]), result({}))
    itsm = adapter(server)
    itsm.add_work_note("INC0099999", "a")
    itsm.add_work_note("INC0099999", "b")
    assert [r.method for r in server.requests] == ["GET", "PATCH", "PATCH"]
    assert server.last.url.path == f"{TABLE}/xyz"


@pytest.mark.parametrize("number", ["INC1^ORnumber=INC2", "", "inc1", "INC0010001 "])
def test_numbers_cannot_inject_into_the_query(number: str) -> None:
    server = Server(result([]))
    with pytest.raises(ITSMError, match="not an incident number"):
        adapter(server).get(number)
    assert server.requests == []


# ---------------------------------------------------------------- failures


@pytest.mark.parametrize("failure", [httpx.Response(503, text="busy"), httpx.ReadTimeout("slow")])
def test_retries_once_then_succeeds(failure: httpx.Response | Exception) -> None:
    itsm, server = with_incident(failure, result({}))
    itsm.set_in_progress("INC0012345")
    assert len(server.requests) == 3


@pytest.mark.parametrize(
    ("failure", "message"),
    [(httpx.Response(500, text="boom"), "HTTP 500: boom"), (httpx.ConnectTimeout("slow"), "timeout")],
)
def test_gives_up_after_one_retry(failure: httpx.Response | Exception, message: str) -> None:
    itsm, server = with_incident(failure)
    with pytest.raises(ITSMError, match=message):
        itsm.set_in_progress("INC0012345")
    assert len(server.requests) == 3


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_4xx_is_not_retried_and_keeps_the_body(status: int) -> None:
    itsm, server = with_incident(httpx.Response(status, text="Insufficient rights"))
    with pytest.raises(ITSMError, match=f"HTTP {status}: Insufficient rights"):
        itsm.set_in_progress("INC0012345")
    assert len(server.requests) == 2


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(200, text="<html>Instance hibernating</html>"),
        httpx.Response(200, json={"error": "x"}),
        httpx.Response(200, json=["x"]),
        httpx.Response(302, headers={"location": "https://signon.example.com"}),
        httpx.ConnectError("no route"),
    ],
)
def test_anything_but_a_result_is_an_error(reply: httpx.Response | Exception) -> None:
    with pytest.raises(ITSMError):
        adapter(Server(reply)).create_incident(build_issue(), DEVICE)


@pytest.mark.parametrize("record", [{}, {"number": "INC1"}, [], None])
def test_create_without_number_and_sys_id_is_an_error(record: Any) -> None:
    with pytest.raises(ITSMError, match="no number"):
        adapter(Server(result(record, 201))).create_incident(build_issue(), DEVICE)


def test_get_not_found() -> None:
    with pytest.raises(ITSMError, match="not found"):
        adapter(Server(result([]))).get("INC0000001")


def test_errors_never_contain_the_password() -> None:
    with pytest.raises(ITSMError) as caught:
        adapter(Server(httpx.Response(401, text="no"))).list_recent()
    assert "not-a-real-password" not in str(caught.value)
