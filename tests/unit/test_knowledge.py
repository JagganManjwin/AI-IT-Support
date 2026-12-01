"""Knowledge: runbooks are complete, retrieval finds the right one, history matches its documented rates."""

from __future__ import annotations

import importlib.util
from types import ModuleType

import pytest
from helpers import CONFIG, ROOT

from autoresolve.config_files import load_config
from autoresolve.knowledge.bm25 import BM25Index, tokenize
from autoresolve.knowledge.history import IncidentHistory
from autoresolve.knowledge.kb import KnowledgeBase, parse_runbook

CONFIGURED = load_config(CONFIG)
KB = KnowledgeBase.load(ROOT / "data" / "kb")
HISTORY_FILE = ROOT / "data" / "history" / "incidents.jsonl"
HISTORY = IncidentHistory.load(HISTORY_FILE)

EXPECTED_RUNBOOKS = {
    "disk_temp_bloat": {"KB0001"},
    "print_spooler_stopped": {"KB0002"},
    "dns_cache_corrupt": {"KB0003"},
    "vpn_tunnel_down": {"KB0004"},
    "vpn_tunnel_down_exec": {"KB0004"},
    "runaway_process": {"KB0005"},
    "network_packet_loss": {"KB0006"},
    "disk_user_data": {"KB0001", "KB0009"},
    "security_agent_disable_request": {"KB0008"},
}

RATES = {
    "clear_temp_files": 0.85,
    "restart_service": 0.92,
    "flush_dns": 0.88,
    "restart_vpn_client": 0.90,
    "kill_process": 0.80,
    "reset_network_stack": 0.70,
    "reboot_device": 0.75,
}


def generator() -> ModuleType:
    spec = importlib.util.spec_from_file_location("generate_history", ROOT / "scripts" / "generate_history.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # dataclasses look the module up by name while the class body runs
    import sys

    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


# ---------------------------------------------------------------- runbooks


def test_every_expected_scenario_is_covered() -> None:
    assert set(EXPECTED_RUNBOOKS) == set(CONFIGURED.scenarios)


@pytest.mark.parametrize("scenario_id", EXPECTED_RUNBOOKS)
@pytest.mark.parametrize("with_clarification", [False, True])
def test_expected_runbook_is_in_the_top_three(scenario_id: str, with_clarification: bool) -> None:
    spec = CONFIGURED.scenarios[scenario_id]
    query = f"{spec.complaint} {spec.clarification_answer}" if with_clarification else spec.complaint
    assert EXPECTED_RUNBOOKS[scenario_id] <= {hit.id for hit in KB.search(query)}


def test_there_is_one_runbook_per_allowed_action_plus_three_general_ones() -> None:
    actions = [r.action_id for r in KB.runbooks if r.action_id is not None]
    assert sorted(actions) == sorted(a.id for a in CONFIGURED.catalog.values() if a.risk != "prohibited")
    assert [r.id for r in KB.runbooks] == [f"KB{n:04d}" for n in range(1, 11)]
    assert [r.id for r in KB.runbooks if r.action_id is None] == ["KB0008", "KB0009", "KB0010"]


@pytest.mark.parametrize("runbook", KB.runbooks, ids=lambda r: r.id)
def test_runbook_is_specific_and_complete(runbook) -> None:  # type: ignore[no-untyped-def]
    assert 150 <= len(runbook.body.split()) <= 300
    for section in ("When to use", "Diagnostic signals", "Procedure", "Success criteria", "When NOT to use"):
        assert f"## {section}" in runbook.body


def test_excerpt_is_the_first_section_without_its_heading() -> None:
    excerpt = KB.search("printer offline")[0].excerpt
    assert excerpt.startswith("A Windows service")
    assert "##" not in excerpt
    assert len(excerpt) <= 282


def test_runbook_without_front_matter_is_rejected() -> None:
    with pytest.raises(ValueError, match="front matter"):
        parse_runbook("# just text")


def test_empty_directory_is_rejected(tmp_path) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValueError, match="no runbooks"):
        KnowledgeBase.load(tmp_path)


# ---------------------------------------------------------------- search


def test_unrelated_query_finds_nothing() -> None:
    assert KB.search("xyzzy plugh") == []
    assert KB.search("") == []


def test_ranking_is_best_first_and_stable() -> None:
    index = BM25Index(["printer offline", "printer printer offline now", "vpn down", "vpn down"])
    assert {i for i, _ in index.search("vpn", k=5)} == {2, 3}
    assert index.search("vpn", k=1)[0][0] == 2
    scores = [score for _, score in index.search("printer offline", k=5)]
    assert scores == sorted(scores, reverse=True)


def test_tokenizer_joins_variants() -> None:
    assert tokenize("Printers printing") == tokenize("printer printed")
    assert tokenize("won't") == tokenize("won" + chr(0x2019) + "t") == ["wont"]
    assert tokenize("Excel 2019") == ["excel", "2019"]
    assert tokenize("Wi-Fi") == ["wifi"]


def test_similar_incidents_are_on_topic() -> None:
    hits = HISTORY.search("I can't print anything, every printer shows as offline.")
    assert len(hits) == 5
    assert {hit.category for hit in hits} == {"printing"}


# ---------------------------------------------------------------- history


def test_regenerating_is_byte_identical() -> None:
    assert generator().generate().encode() == HISTORY_FILE.read_bytes()


def test_other_seeds_differ() -> None:
    assert generator().generate(8) != generator().generate(7)


def test_history_size_and_unautomated_share() -> None:
    assert len(HISTORY.incidents) == 300
    unautomated = [i for i in HISTORY.incidents if i.resolution_action is None]
    assert len(unautomated) == 45
    assert {i.outcome for i in unautomated} == {"escalated"}
    assert len({i.number for i in HISTORY.incidents}) == 300


@pytest.mark.parametrize(("action", "rate"), RATES.items())
def test_success_rates_match_the_documented_ones(action: str, rate: float) -> None:
    outcomes = [i.outcome for i in HISTORY.incidents if i.resolution_action == action]
    assert outcomes.count("resolved") / len(outcomes) == pytest.approx(rate, abs=0.05)


def test_history_never_used_a_prohibited_action() -> None:
    prohibited = {a.id for a in CONFIGURED.catalog.values() if a.risk == "prohibited"}
    assert not prohibited & {i.resolution_action for i in HISTORY.incidents}


def test_success_rate_is_per_action_and_category() -> None:
    assert HISTORY.success_rate("restart_service", "printing") == (23 / 25, 25)
    assert HISTORY.success_rate("restart_service", "storage") is None
    assert HISTORY.success_rate("no_such_action", "storage") is None
