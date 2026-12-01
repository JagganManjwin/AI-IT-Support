"""Local ITSM: numbering, states, notes and errors."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from helpers import CONFIG, build_issue

from autoresolve.config_files import load_fleet
from autoresolve.itsm.base import ITSMError
from autoresolve.itsm.local import FALLBACK_PREFIX, LocalITSM
from autoresolve.store.db import Database
from autoresolve.store.incidents_repo import IncidentsRepo

DEVICE = load_fleet(CONFIG / "fleet.yaml")[0]


@pytest.fixture
def repo() -> IncidentsRepo:
    return IncidentsRepo(Database(":memory:"))


@pytest.fixture
def itsm(repo: IncidentsRepo) -> LocalITSM:
    return LocalITSM(repo)


def test_numbers_start_at_10001_and_count_up(itsm: LocalITSM) -> None:
    assert [itsm.create_incident(build_issue(), DEVICE) for _ in range(3)] == [
        "INC0010001",
        "INC0010002",
        "INC0010003",
    ]


def test_fallback_numbers_are_separate(repo: IncidentsRepo, itsm: LocalITSM) -> None:
    fallback = LocalITSM(repo, prefix=FALLBACK_PREFIX)
    itsm.create_incident(build_issue(), DEVICE)
    assert fallback.create_incident(build_issue(), DEVICE) == "LOC0010001"
    assert itsm.create_incident(build_issue(), DEVICE) == "INC0010002"


def test_created_incident_holds_the_issue(itsm: LocalITSM) -> None:
    number = itsm.create_incident(build_issue(symptom="x" * 300, urgency="high"), DEVICE)
    incident = itsm.get(number)
    assert incident["state"] == "new"
    assert len(incident["short_description"]) == 160
    assert incident["urgency"] == "high"
    assert "LT-0142" in incident["description"]
    assert "Priya Nair" in incident["description"]


def test_resolve_lifecycle(itsm: LocalITSM) -> None:
    number = itsm.create_incident(build_issue(), DEVICE)
    itsm.set_in_progress(number)
    assert itsm.get(number)["state"] == "in_progress"
    itsm.add_work_note(number, "first")
    itsm.add_work_note(number, "second")
    itsm.resolve(number, "fixed")
    incident = itsm.get(number)
    assert (incident["state"], incident["close_notes"]) == ("resolved", "fixed")
    assert [note["text"] for note in incident["work_notes"]] == ["first", "second"]
    assert all(note["at"] for note in incident["work_notes"])


def test_escalate_assigns_and_explains(repo: IncidentsRepo) -> None:
    itsm = LocalITSM(repo, assignment_group="SecOps")
    number = itsm.create_incident(build_issue(), DEVICE)
    itsm.escalate(number, "blocked")
    incident = itsm.get(number)
    assert (incident["state"], incident["assignment_group"]) == ("escalated", "SecOps")
    assert incident["work_notes"][-1]["text"] == "Escalated: blocked"


def test_list_recent_is_newest_first_and_limited(itsm: LocalITSM) -> None:
    numbers = [itsm.create_incident(build_issue(), DEVICE) for _ in range(3)]
    assert [i["number"] for i in itsm.list_recent(limit=2)] == [numbers[2], numbers[1]]


@pytest.mark.parametrize(
    "operation",
    [
        lambda itsm: itsm.get("INC0000000"),
        lambda itsm: itsm.add_work_note("INC0000000", "x"),
        lambda itsm: itsm.set_in_progress("INC0000000"),
        lambda itsm: itsm.resolve("INC0000000", "x"),
        lambda itsm: itsm.escalate("INC0000000", "x"),
    ],
)
def test_unknown_numbers_are_errors(itsm: LocalITSM, operation: Callable[[LocalITSM], object]) -> None:
    with pytest.raises(ITSMError, match="not found"):
        operation(itsm)
