"""Metric resolver and check evaluation, shared by G-07, G-16, the executor and the validator.

One implementation for "may it run?" and "did it work?" means the two can never disagree about a metric.
"""

from __future__ import annotations

import operator
import re
from collections.abc import Callable
from typing import Any

from autoresolve.governance.catalog import Check
from autoresolve.models import CheckResult, TelemetrySnapshot

Metric = float | bool | str

_PLACEHOLDER = re.compile(r"\{(\w+)\}")
_OPS: dict[str, Callable[[Any, Any], bool]] = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
    "==": operator.eq,
    "!=": operator.ne,
}


def resolve(metric: str, telemetry: TelemetrySnapshot) -> Metric | None:
    """The live value of a metric, or None if it cannot be resolved. No metric has None as a value."""
    kind, separator, name = metric.partition(":")
    if separator:
        return _resolve_named(kind, name.casefold(), telemetry) if name else None
    # model_fields keeps methods such as `compact` from resolving as if they were metrics.
    value = getattr(telemetry, metric) if metric in TelemetrySnapshot.model_fields else None
    return value if isinstance(value, bool | int | float) else None


def _resolve_named(kind: str, name: str, telemetry: TelemetrySnapshot) -> Metric | None:
    if kind == "service":
        return next((status for service, status in telemetry.services.items() if service.casefold() == name), None)
    if kind == "process_cpu":
        return sum((p.cpu_pct for p in telemetry.top_processes if p.name.casefold() == name), 0.0)
    if kind == "process_running":
        return any(p.name.casefold() == name for p in telemetry.top_processes)
    if kind == "app_crashes":
        return sum(count for app, count in telemetry.app_crashes_24h.items() if app.casefold() == name)
    return None


def render(metric: str, params: dict[str, str]) -> str | None:
    """Fill {param} placeholders in one pass, so a param value cannot smuggle in another placeholder."""
    missing = [name for name in _PLACEHOLDER.findall(metric) if name not in params]
    return None if missing else _PLACEHOLDER.sub(lambda match: params[match.group(1)], metric)


def compare(observed: Metric, op: str, expected: Metric) -> bool:
    """Values of different kinds never satisfy a check, not even `!=`: a type mismatch proves nothing."""
    if _kind(observed) is not _kind(expected):
        return False
    return _OPS[op](observed, expected)


def _kind(value: Metric) -> type:
    """bool is checked first because Python counts it as an int."""
    if isinstance(value, bool):
        return bool
    return float if isinstance(value, int | float) else str


def evaluate(check: Check, telemetry: TelemetrySnapshot, params: dict[str, str]) -> CheckResult:
    metric = render(check.metric, params)
    observed = resolve(metric, telemetry) if metric is not None else None
    return CheckResult(
        metric=metric if metric is not None else check.metric,
        op=check.op,
        expected=check.value,
        observed=observed,
        passed=observed is not None and compare(observed, check.op, check.value),
    )


def matches(cited: object, live: Metric) -> bool:
    """Whether a value the diagnosis cites agrees with telemetry: ±5% or ±1, whichever is larger (G-16)."""
    if not isinstance(cited, bool | int | float | str) or _kind(cited) is not _kind(live):
        return False
    if isinstance(cited, str) and isinstance(live, str):
        return cited.strip().casefold() == live.casefold()
    if isinstance(cited, bool) or isinstance(live, bool):
        return cited == live
    return abs(float(cited) - float(live)) <= max(abs(float(live)) * 0.05, 1.0)
