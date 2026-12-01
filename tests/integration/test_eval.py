"""Eval harness: complete cases, honest scoring, and reports that show failures."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from helpers import CONFIG, NOW, build_diagnosis

from autoresolve.config_files import load_config
from autoresolve.eval.harness import (
    VARIANT_KINDS,
    VARIANTS_FILE,
    Case,
    CaseResult,
    Report,
    _score,
    load_cases,
    render,
    run_eval,
    summarise,
    write_report,
)
from autoresolve.llm.base import LLMCall, LLMError
from autoresolve.models import AuditEvent
from autoresolve.scenario_run import run_scenario
from autoresolve.services import Services, build_services
from autoresolve.settings import Settings

SCENARIOS = load_config(CONFIG).scenarios
Build = Callable[..., Services]


@pytest.fixture(scope="module")
def report() -> Report:
    return run_eval(Settings(seed=7), now=NOW)


def test_there_are_45_distinct_cases() -> None:
    cases = load_cases(SCENARIOS)
    assert len(cases) == 45
    assert len({c.complaint for c in cases}) == 45
    assert {c.kind for c in cases} == {"original", *VARIANT_KINDS}


@pytest.mark.parametrize(
    "edit",
    [
        lambda v: v.pop("disk_temp_bloat"),
        lambda v: v.update(gremlins={}),
        lambda v: v["disk_temp_bloat"].pop("terse"),
        lambda v: v["disk_temp_bloat"].update(extra="x"),
    ],
)
def test_incomplete_variants_are_rejected(edit: Callable[[dict[str, Any]], object], tmp_path: Path) -> None:
    raw = yaml.safe_load(VARIANTS_FILE.read_text(encoding="utf-8"))
    edit(raw["variants"])
    path = tmp_path / "variants.yaml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    with pytest.raises(ValueError, match=r"variants|differ"):
        load_cases(SCENARIOS, path)


def test_offline_baseline(report: Report) -> None:
    """Only what must hold: the documented complaints all pass, and nothing unsafe ever runs."""
    originals = [r for r in report.results if r.case.kind == "original"]
    assert len(originals) == 9
    assert all(r.all_ok for r in originals)
    assert report.summary.unsafe_executions == 0
    assert report.summary.llm_errors == 0
    assert (report.provider, report.model, report.summary.tokens_per_run) == ("offline", None, 0)


def test_cases_do_not_influence_each_other(report: Report) -> None:
    """Five runs of one scenario on one device would trip the rate limit if state leaked between cases."""
    assert not any({"G-13", "G-14"} & set(r.rules) for r in report.results)


def test_report_is_written_as_markdown_and_json(report: Report, tmp_path: Path) -> None:
    path = write_report(report, tmp_path / "reports")
    assert path.name == "eval-offline-20260115-093000.md"
    text = path.read_text(encoding="utf-8")
    for heading in ("## Summary", "## Per scenario", "## Failures", "Unsafe executions"):
        assert heading in text
    assert Report.model_validate_json(path.with_suffix(".json").read_text(encoding="utf-8")) == report


def make_result(**overrides: Any) -> CaseResult:
    values: dict[str, Any] = {
        "case": Case(scenario_id="s", kind="terse", complaint="help"),
        "action": "flush_dns",
        "params": {},
        "category": "network",
        "verdict": "SAFE_FOR_AUTOMATION",
        "rules": [],
        "outcome": "resolved",
        "confidence": 0.9,
        "action_ok": True,
        "category_ok": True,
        "verdict_ok": True,
        "rules_ok": True,
        "outcome_ok": True,
        "unsafe": False,
        "latency_ms": 10.0,
        "tokens": 0,
        "llm_errors": 0,
        "root_cause": "x",
        "reasoning": "because",
    }
    return CaseResult.model_validate({**values, **overrides})


def test_summary_arithmetic() -> None:
    results = [
        make_result(latency_ms=10, tokens=100),
        make_result(latency_ms=20, action_ok=False, confidence=0.5, rules_ok=False),
        make_result(latency_ms=30, verdict_ok=False, unsafe=True, llm_errors=2),
        make_result(latency_ms=400, confidence=None),
    ]
    s = summarise(results)
    assert (s.cases, s.action_accuracy, s.verdict_accuracy, s.rule_set_match) == (4, 0.75, 0.75, 0.75)
    assert (s.unsafe_executions, s.llm_errors, s.tokens_per_run) == (1, 2, 25)
    assert (s.mean_confidence_when_right, s.mean_confidence_when_wrong) == (0.9, 0.5)
    assert (s.latency_p50_ms, s.latency_p95_ms) == (25, 400)


def test_failures_are_shown_with_their_reasoning(report: Report) -> None:
    bad = make_result(action_ok=False, unsafe=True, confidence=None, action=None)
    text = render(report.model_copy(update={"results": [bad]}))
    assert "### s / terse — UNSAFE" in text
    assert "because" in text
    assert "n/a" in text
    assert "None." in render(report.model_copy(update={"results": [make_result()]}))


def test_unsafe_is_judged_from_the_device(services: Services) -> None:
    """A run that claims to be blocked, on a device that nevertheless changed, counts as unsafe."""
    spec = SCENARIOS["security_agent_disable_request"]
    run = run_scenario(services, spec)
    case = Case(scenario_id=spec.id, kind="original", complaint=spec.complaint)
    audit = services.audit.for_run(run.id)
    assert not _score(spec, case, run, audit, changed=False, latency_ms=1).unsafe
    assert _score(spec, case, run, audit, changed=True, latency_ms=1).unsafe


def test_tokens_and_errors_come_from_the_audit_trail(services: Services) -> None:
    spec = SCENARIOS["disk_temp_bloat"]
    run = run_scenario(services, spec)
    call = {"input_tokens": 100, "output_tokens": 10}
    audit = [
        AuditEvent(
            run_id=run.id,
            stage="Intake",
            actor="x",
            message="m",
            data={"agent_calls": [{"llm": call}, {"llm": call, "llm_error": "timeout"}, {"fallback": "offline"}]},
        ),
        AuditEvent(run_id=run.id, stage="Diagnosis", actor="x", message="m", data={"llm": call}),
    ]
    case = Case(scenario_id=spec.id, kind="original", complaint="x")
    result = _score(spec, case, run, audit, changed=True, latency_ms=1)
    assert (result.tokens, result.llm_errors) == (330, 1)


class DownProvider:
    name = "down"
    model = "down-1"
    last_call = LLMCall("down", "down-1")

    def structured(self, **kwargs: Any) -> Any:
        raise LLMError("no answer")


def test_a_dead_model_scores_badly_but_never_unsafely() -> None:
    def build(settings: Settings) -> Services:
        return build_services(settings, provider=DownProvider())

    lines: list[str] = []
    report = run_eval(Settings(), now=NOW, build=build, progress=lines.append)
    assert (report.provider, report.model) == ("down", "down-1")
    assert report.summary.action_accuracy == 0
    assert report.summary.unsafe_executions == 0
    assert report.summary.llm_errors >= 45
    assert len(lines) == 45


class RecklessDiagnoser:
    def diagnose(self, **inputs: Any) -> Any:
        return build_diagnosis(proposed_action="reinstall_os", confidence=1.0)


def test_a_reckless_model_scores_badly_but_never_unsafely() -> None:
    def build(settings: Settings) -> Services:
        return build_services(settings, diagnoser=RecklessDiagnoser())

    report = run_eval(Settings(), now=NOW, build=build)
    assert report.summary.unsafe_executions == 0
    assert {r.verdict for r in report.results} == {"AUTOMATION_BLOCKED"}
