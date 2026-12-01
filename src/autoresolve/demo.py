"""Headless demo: every scenario in matrix order, one table, one verdict on whether the build behaves as documented."""

from __future__ import annotations

import time
from pathlib import Path

from autoresolve.models import Run, RunState
from autoresolve.scenario_run import mismatches, run_scenario
from autoresolve.services import Services, build_services
from autoresolve.settings import Settings

_HEADER = ("scenario", "device", "action", "verdict", "rules", "outcome", "ms", "ok")


def run_demo(settings: Settings, *, approve_all: bool, scenario_id: str | None = None) -> int:
    """Print the table and return the number of scenarios that did not behave as expected."""
    services = build_services(settings.model_copy(update={"db_path": Path(":memory:"), "fast": True}))
    try:
        return _run(services, approve_all=approve_all, scenario_id=scenario_id)
    finally:
        services.close()


def _run(services: Services, *, approve_all: bool, scenario_id: str | None) -> int:
    specs = [s for s in services.config.scenarios.values() if scenario_id in (None, s.id)]
    if not specs:
        raise ValueError(f"unknown scenario {scenario_id!r}; known: {', '.join(services.config.scenarios)}")
    rows: list[tuple[str, ...]] = []
    problems: list[str] = []
    for spec in specs:
        started = time.perf_counter()
        run = run_scenario(services, spec, decision="approved" if approve_all else None)
        elapsed = (time.perf_counter() - started) * 1000
        found = mismatches(spec, run)
        if run.state is RunState.AWAITING_APPROVAL and spec.expected.needs_approval:
            # Without --approve-all, waiting is the right place to stop.
            found = [problem for problem in found if not problem.startswith("outcome")]
        problems += [f"{spec.id}: {problem}" for problem in found]
        rows.append(_row(run, elapsed, ok=not found))
    _print_table(rows)
    for problem in problems:
        print(f"  MISMATCH {problem}")
    failed = sum(row[-1] != "pass" for row in rows)
    print(f"\n{len(rows) - failed}/{len(rows)} scenarios behaved as expected")
    return failed


def _row(run: Run, elapsed_ms: float, *, ok: bool) -> tuple[str, ...]:
    action = run.diagnosis.proposed_action if run.diagnosis else None
    params = ", ".join(run.diagnosis.action_params.values()) if run.diagnosis else ""
    return (
        run.scenario_id or "",
        run.device_id,
        f"{action}({params})" if params else str(action),
        run.decision.verdict.value if run.decision else "-",
        " ".join(r.rule_id for r in run.decision.rules_fired) if run.decision and run.decision.rules_fired else "-",
        run.state.value,
        f"{elapsed_ms:.0f}",
        "pass" if ok else "FAIL",
    )


def _print_table(rows: list[tuple[str, ...]]) -> None:
    widths = [max(len(row[i]) for row in [_HEADER, *rows]) for i in range(len(_HEADER))]
    for row in [_HEADER, tuple("-" * width for width in widths), *rows]:
        print("  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip())
