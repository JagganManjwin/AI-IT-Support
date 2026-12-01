"""Metric resolution and comparison: exact about names, kinds and tolerances."""

from __future__ import annotations

from typing import Any

import pytest
from helpers import build_telemetry

from autoresolve.governance.catalog import Check
from autoresolve.governance.checks import compare, evaluate, matches, render, resolve
from autoresolve.models import ProcessInfo

TELEMETRY = build_telemetry(services={"Spooler": "stopped"})


@pytest.mark.parametrize(
    ("metric", "value"),
    [
        ("cpu_pct", 14.0),
        ("dns_ok", True),
        ("uptime_hours", 52.0),
        ("service:Spooler", "stopped"),
        ("service:SPOOLER", "stopped"),
        ("process_cpu:chrome.exe", 5.0),
        ("process_cpu:CHROME.EXE", 5.0),
        ("process_cpu:ghost.exe", 0.0),
        ("process_running:chrome.exe", True),
        ("process_running:ghost.exe", False),
        ("app_crashes:excel.exe", 2),
        ("app_crashes:word.exe", 0),
    ],
)
def test_metrics_resolve(metric: str, value: Any) -> None:
    resolved = resolve(metric, TELEMETRY)
    assert resolved == value
    assert isinstance(resolved, bool) is isinstance(value, bool)


@pytest.mark.parametrize(
    "metric",
    [
        "nope",
        "",
        "service:Nope",
        "service:",
        "temperature:cpu",
        "compact",
        "model_fields",
        "__class__",
        "services",
        "top_processes",
        "device_id",
        "collected_at",
        "app_crashes_24h",
        "process_running:",
    ],
)
def test_everything_else_is_unresolvable(metric: str) -> None:
    assert resolve(metric, TELEMETRY) is None


def test_processes_with_the_same_name_add_up() -> None:
    twins = [ProcessInfo(name="a.exe", cpu_pct=30, mem_mb=1), ProcessInfo(name="A.exe", cpu_pct=25, mem_mb=1)]
    assert resolve("process_cpu:a.exe", build_telemetry(top_processes=twins)) == 55


def test_render_fills_placeholders_once() -> None:
    assert render("service:{service}", {"service": "Spooler"}) == "service:Spooler"
    assert render("service:{service}", {}) is None
    assert render("service:{a}", {"a": "{b}", "b": "Spooler"}) == "service:{b}"


@pytest.mark.parametrize(
    ("observed", "op", "expected", "result"),
    [
        (5, "<", 15.0, True),
        (15.0, "<", 15.0, False),
        (15.0, "<=", 15.0, True),
        (15.0, ">=", 15.0, True),
        (16, ">", 15.0, True),
        ("stopped", "==", "stopped", True),
        ("running", "!=", "stopped", True),
        (True, "==", True, True),
        (False, "!=", True, True),
        # a type mismatch proves nothing, so no operator passes
        (True, "==", 1.0, False),
        (True, "!=", 0.0, False),
        (0, "==", False, False),
        ("5", "<", 15.0, False),
        ("5", "!=", 15.0, False),
    ],
)
def test_compare(observed: Any, op: str, expected: Any, result: bool) -> None:
    assert compare(observed, op, expected) is result


def test_evaluate_reports_what_it_saw() -> None:
    check = Check(metric="service:{service}", op="==", value="running")
    result = evaluate(check, TELEMETRY, {"service": "Spooler"})
    assert (result.metric, result.observed, result.expected, result.passed) == (
        "service:Spooler",
        "stopped",
        "running",
        False,
    )


def test_unresolvable_checks_fail_even_for_not_equal() -> None:
    check = Check(metric="service:{service}", op="!=", value="running")
    assert not evaluate(check, TELEMETRY, {"service": "Nope"}).passed
    unresolved = evaluate(check, TELEMETRY, {})
    assert (unresolved.passed, unresolved.observed, unresolved.metric) == (False, None, "service:{service}")


@pytest.mark.parametrize(
    ("cited", "live", "agrees"),
    [
        (100.0, 100.0, True),
        (105.0, 100.0, True),
        (105.1, 100.0, False),
        (95.0, 100.0, True),
        (94.9, 100.0, False),
        (6.0, 5.0, True),
        (6.1, 5.0, False),
        (0.0, 1.0, True),
        (-1.0, 0.0, True),
        ("Stopped ", "stopped", True),
        ("running", "stopped", False),
        (True, True, True),
        (True, False, False),
        (1, True, False),
        ("True", True, False),
        (None, 1.0, False),
        ({}, 1.0, False),
        (float("nan"), 1.0, False),
        (float("inf"), 1.0, False),
    ],
)
def test_evidence_tolerance(cited: Any, live: Any, agrees: bool) -> None:
    assert matches(cited, live) is agrees
