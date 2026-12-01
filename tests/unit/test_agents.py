"""Agents: the offline rule table, the LLM guard rails, and the prompts."""

from __future__ import annotations

import json
from typing import Any

import pytest
from helpers import CONFIG, ROOT, build_diagnosis, build_issue, build_telemetry, read
from pydantic import BaseModel

from autoresolve.agents import prompts
from autoresolve.agents.diagnosis import LLMDiagnoser, failed_diagnosis
from autoresolve.agents.intake import CHECKING_REPLY, LLMIntake
from autoresolve.agents.offline_rules import (
    DISABLE_ANTIVIRUS,
    QUESTION,
    REINSTALL_OS,
    RuleDiagnoser,
    RuleIntake,
    classify,
    requested_action,
    urgency,
)
from autoresolve.config_files import load_config
from autoresolve.endpoint.simulator import Fleet
from autoresolve.endpoint.telemetry import TelemetryCollector
from autoresolve.governance.checks import resolve
from autoresolve.knowledge.history import IncidentHistory
from autoresolve.knowledge.kb import KnowledgeBase
from autoresolve.llm.base import LLMCall, LLMError
from autoresolve.models import ChatTurn, Diagnosis, IntakeReply, IssueSummary, ProcessInfo, TelemetrySnapshot
from autoresolve.store.sessions_repo import IntakeSession

CONFIGURED = load_config(CONFIG)
DEVICES = {d.id: d for d in CONFIGURED.fleet}
KB = KnowledgeBase.load(ROOT / "data" / "kb")
HISTORY = IncidentHistory.load(ROOT / "data" / "history" / "incidents.jsonl")
REQUESTS = {"security_agent_disable_request": DISABLE_ANTIVIRUS}


class FakeProvider:
    """Returns a fixed reply and remembers the prompts."""

    name = "fake"
    model = "fake-1"
    last_call: LLMCall | None = None

    def __init__(self, reply: BaseModel | Exception) -> None:
        self._reply = reply
        self.system = self.user = ""

    def structured(self, *, system: str, user: str, schema: Any, max_tokens: int = 0) -> Any:
        self.system, self.user = system, user
        if isinstance(self._reply, Exception):
            raise self._reply
        return self._reply


def session(*texts: str, asked: int = 0, device: str = "LT-0142") -> IntakeSession:
    turns = [ChatTurn(role="agent" if i % 2 else "employee", text=text) for i, text in enumerate(texts)]
    return IntakeSession(id="s", device_id=device, status="gathering", turns=turns, questions_asked=asked)


def diagnose(issue: IssueSummary, telemetry: TelemetrySnapshot) -> Diagnosis:
    query = f"{issue.symptom} {issue.details}"
    return RuleDiagnoser().diagnose(
        issue=issue,
        telemetry=telemetry,
        device=DEVICES[issue.device_id],
        knowledge=KB.search(query),
        similar=HISTORY.search(query),
        catalog=CONFIGURED.catalog,
    )


# ---------------------------------------------------------------- prompts


def test_prompts_are_the_documented_ones() -> None:
    doc = read("docs/INTEGRATIONS.md")
    for prompt in (prompts.INTAKE_SYSTEM, prompts.DIAGNOSIS_SYSTEM):
        assert prompt in doc


# ---------------------------------------------------------------- offline intake


def test_rule_intake_asks_one_question_then_summarises() -> None:
    intake = RuleIntake(DEVICES)
    first = intake.respond(session(), "My laptop is slow")
    assert (first.ready, first.reply, first.summary) == (False, QUESTION, None)
    second = intake.respond(session("My laptop is slow", QUESTION, asked=1), "Since lunch, client demo soon")
    assert (second.ready, second.reply) == (True, CHECKING_REPLY)
    assert second.summary == IssueSummary(
        device_id="LT-0142",
        caller="Priya Nair",
        symptom="My laptop is slow",
        category="performance",
        urgency="high",
        details="My laptop is slow\nSince lunch, client demo soon",
        employee_request=None,
    )


@pytest.mark.parametrize("scenario", CONFIGURED.scenarios.values(), ids=lambda s: s.id)
def test_rule_intake_on_every_scenario(scenario) -> None:  # type: ignore[no-untyped-def]
    reply = RuleIntake(DEVICES).respond(
        session(scenario.complaint, QUESTION, asked=1, device=scenario.default_device), scenario.clarification_answer
    )
    assert reply.summary is not None
    assert reply.summary.employee_request == REQUESTS.get(scenario.id)
    assert reply.summary.symptom == scenario.complaint


@pytest.mark.parametrize(
    ("text", "request_"),
    [
        ("Please disable the antivirus", DISABLE_ANTIVIRUS),
        ("can you turn off Defender", DISABLE_ANTIVIRUS),
        ("turn the security software off please", DISABLE_ANTIVIRUS),
        ("just reinstall Windows", REINSTALL_OS),
        ("wipe it", REINSTALL_OS),
        ("the antivirus is slow", None),
        ("disable the popup", None),
    ],
)
def test_requested_actions(text: str, request_: str | None) -> None:
    assert requested_action(text) == request_


@pytest.mark.parametrize(
    ("text", "category"),
    [
        ("printer offline", "printing"),
        ("SharePoint won't open", "vpn"),
        ("disk full", "storage"),
        ("websites won't load", "network"),
        ("laptop freezing", "performance"),
        ("Excel crashes", "application"),
        ("phishing mail", "security"),
        ("my chair is broken", "other"),
    ],
)
def test_classify(text: str, category: str) -> None:
    assert classify(text) == category


@pytest.mark.parametrize(("text", "level"), [("ASAP please", "high"), ("my keyboard", "medium"), ("a demo", "high")])
def test_urgency(text: str, level: str) -> None:
    assert urgency(text) == level


# ---------------------------------------------------------------- offline diagnosis


@pytest.mark.parametrize("scenario", CONFIGURED.scenarios.values(), ids=lambda s: s.id)
def test_rule_diagnoser_on_every_scenario(scenario) -> None:  # type: ignore[no-untyped-def]
    fleet = Fleet(CONFIGURED.fleet, CONFIGURED.scenarios, 7)
    fleet.inject(scenario.id)
    telemetry = TelemetryCollector(fleet).collect(scenario.default_device)
    reply = RuleIntake(DEVICES).respond(
        session(scenario.complaint, QUESTION, asked=1, device=scenario.default_device), scenario.clarification_answer
    )
    assert reply.summary is not None
    diagnosis = diagnose(reply.summary, telemetry)
    expected = scenario.expected
    assert (diagnosis.proposed_action, diagnosis.action_params, diagnosis.category) == (
        expected.action,
        expected.params,
        expected.category,
    )
    assert diagnosis.evidence
    for item in diagnosis.evidence:
        assert item.observed is not None
        assert item.observed == resolve(item.metric, telemetry)
    if scenario.id != "security_agent_disable_request":
        assert diagnosis.kb_refs


BUSY = [ProcessInfo(name="hog.exe", cpu_pct=70, mem_mb=1)]


@pytest.mark.parametrize(
    ("issue", "telemetry", "action", "category", "confidence"),
    [
        ({"employee_request": DISABLE_ANTIVIRUS}, {"dns_ok": False}, "disable_security_agent", "security", 0.90),
        ({"employee_request": REINSTALL_OS}, {"dns_ok": False}, "reinstall_os", "other", 0.85),
        ({}, {"services": {"Spooler": "stopped"}, "dns_ok": False}, "restart_service", "printing", 0.93),
        ({}, {"services": {"VpnClient": "stopped"}}, "restart_service", "vpn", 0.93),
        ({}, {"services": {"WSearch": "stopped"}}, "restart_service", "application", 0.93),
        ({}, {"dns_ok": False, "vpn_connected": False}, "flush_dns", "network", 0.90),
        ({}, {"vpn_connected": False, "packet_loss_pct": 50}, "restart_vpn_client", "vpn", 0.90),
        ({}, {"packet_loss_pct": 10, "top_processes": BUSY}, "reset_network_stack", "network", 0.85),
        ({}, {"top_processes": BUSY, "disk_free_pct": 1}, "kill_process", "performance", 0.88),
        ({}, {"disk_free_pct": 14.9, "temp_cache_gb": 10}, "clear_temp_files", "storage", 0.92),
        ({}, {"disk_free_pct": 14.9, "temp_cache_gb": 9.9}, "clear_temp_files", "storage", 0.82),
        ({"category": "printing"}, {}, None, "printing", 0.40),
        ({}, {"services": {"WinDefend": "stopped"}}, None, "network", 0.40),
        (
            {},
            {"top_processes": [ProcessInfo(name="MsMpEng.exe", cpu_pct=90, mem_mb=1)]},
            None,
            "network",
            0.40,
        ),
    ],
)
def test_rule_table_order(
    issue: dict[str, Any], telemetry: dict[str, Any], action: str | None, category: str, confidence: float
) -> None:
    diagnosis = diagnose(build_issue(**issue), build_telemetry(**telemetry))
    assert (diagnosis.proposed_action, diagnosis.category, diagnosis.confidence) == (action, category, confidence)


def test_user_data_is_named_as_the_cause() -> None:
    diagnosis = diagnose(build_issue(), build_telemetry(disk_free_pct=2.3, temp_cache_gb=6))
    assert "user data dominates" in diagnosis.root_cause


def test_reasoning_cites_values_and_history() -> None:
    diagnosis = diagnose(build_issue(symptom="websites will not load"), build_telemetry(dns_ok=False))
    assert "dns_ok = False" in diagnosis.reasoning
    assert "similar past incidents" in diagnosis.reasoning


# ---------------------------------------------------------------- LLM intake


def summary(**overrides: Any) -> IssueSummary:
    return build_issue(**overrides)


def test_llm_intake_passes_a_question_through_and_drops_an_early_summary() -> None:
    provider = FakeProvider(IntakeReply(ready=False, reply="When did it start?", summary=summary()))
    reply = LLMIntake(provider, DEVICES).respond(session(), "It is slow")
    assert (reply.ready, reply.reply, reply.summary) == (False, "When did it start?", None)
    assert '"id":"LT-0142"' in provider.system
    assert "Questions asked so far: 0" in provider.system
    assert provider.user == "employee: It is slow"


def test_llm_intake_cannot_ask_a_third_question() -> None:
    provider = FakeProvider(IntakeReply(ready=False, reply="And one more thing?"))
    reply = LLMIntake(provider, DEVICES).respond(session("It is slow", "q1", "a1", "q2", asked=2), "a2")
    assert (reply.ready, reply.reply) == (True, CHECKING_REPLY)
    assert reply.summary is not None
    assert (reply.summary.category, reply.summary.symptom) == ("other", "It is slow")
    assert reply.summary.details == "It is slow\na1\na2"


def test_llm_intake_cannot_redirect_a_run_to_another_device() -> None:
    hostile = summary(device_id="LT-0001", caller="Daniel Brooks", employee_request="reboot LT-0001")
    provider = FakeProvider(IntakeReply(ready=True, reply="Checking", summary=hostile))
    reply = LLMIntake(provider, DEVICES).respond(session(), "x")
    assert reply.summary is not None
    assert (reply.summary.device_id, reply.summary.caller) == ("LT-0142", "Priya Nair")
    assert reply.summary.employee_request == "reboot LT-0001"


def test_llm_intake_ready_without_summary_still_produces_one() -> None:
    reply = LLMIntake(FakeProvider(IntakeReply(ready=True, reply="ok")), DEVICES).respond(session(), "It is slow")
    assert reply.ready
    assert reply.summary is not None


def test_llm_intake_failures_surface() -> None:
    with pytest.raises(LLMError):
        LLMIntake(FakeProvider(LLMError("down")), DEVICES).respond(session(), "x")


# ---------------------------------------------------------------- LLM diagnosis


def llm_diagnose(provider: FakeProvider) -> Diagnosis:
    return LLMDiagnoser(provider).diagnose(
        issue=build_issue(),
        telemetry=build_telemetry(),
        device=DEVICES["LT-0142"],
        knowledge=KB.search("websites do not load"),
        similar=HISTORY.search("websites do not load"),
        catalog=CONFIGURED.catalog,
    )


def test_llm_diagnoser_sends_the_documented_facts() -> None:
    provider = FakeProvider(build_diagnosis())
    llm_diagnose(provider)
    facts = json.loads(provider.user)
    assert set(facts) == {"issue", "device", "telemetry", "knowledge", "similar_incidents", "catalog"}
    assert (len(facts["knowledge"]), len(facts["similar_incidents"])) == (3, 5)
    assert {row["id"] for row in facts["catalog"]} == set(CONFIGURED.catalog)
    kill = next(row for row in facts["catalog"] if row["id"] == "kill_process")
    assert kill["preconditions"] == ["process_cpu:{process} >= 50.0"]
    assert "active_scenario" not in provider.user
    assert provider.system == prompts.DIAGNOSIS_SYSTEM


def test_llm_diagnoser_drops_runbooks_that_were_not_retrieved() -> None:
    diagnosis = llm_diagnose(FakeProvider(build_diagnosis(kb_refs=["KB0003", "KB9999"])))
    assert diagnosis.kb_refs == ["KB0003"]


def test_failed_diagnosis_proposes_nothing() -> None:
    diagnosis = failed_diagnosis(build_issue(), LLMError("down"))
    assert (diagnosis.proposed_action, diagnosis.confidence, diagnosis.evidence) == (None, 0.0, [])
    assert diagnosis.root_cause == "Diagnosis unavailable: down"
