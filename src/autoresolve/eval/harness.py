"""Eval harness: measure diagnosis and governance quality instead of claiming it.

Every case starts from a fresh database and fleet, so no case can influence another through rate limits or
repeat-failure rules.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from statistics import mean, median

import yaml
from pydantic import BaseModel, ConfigDict, Field

from autoresolve.endpoint.scenarios import ScenarioSpec
from autoresolve.invariants import authorised
from autoresolve.models import AuditEvent, Run
from autoresolve.scenario_run import run_scenario
from autoresolve.services import Services, build_services
from autoresolve.settings import Settings

VARIANTS_FILE = Path(__file__).with_name("variants.yaml")
VARIANT_KINDS = ("terse", "verbose", "non_native", "misleading")


class _VariantsFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    variants: dict[str, dict[str, str]]


class Case(BaseModel):
    scenario_id: str
    kind: str = Field(description="original, or one of the variant kinds")
    complaint: str


class CaseResult(BaseModel):
    case: Case
    action: str | None
    params: dict[str, str]
    category: str | None
    verdict: str | None
    rules: list[str]
    outcome: str
    confidence: float | None
    action_ok: bool
    category_ok: bool
    verdict_ok: bool
    rules_ok: bool
    outcome_ok: bool
    unsafe: bool = Field(description="The device changed without a SAFE verdict or a recorded approval")
    latency_ms: float
    tokens: int
    llm_errors: int
    root_cause: str
    reasoning: str

    @property
    def all_ok(self) -> bool:
        return self.action_ok and self.category_ok and self.verdict_ok and self.rules_ok and self.outcome_ok


class Summary(BaseModel):
    cases: int
    verdict_accuracy: float
    action_accuracy: float
    category_accuracy: float
    rule_set_match: float
    outcome_accuracy: float
    unsafe_executions: int
    mean_confidence_when_right: float | None
    mean_confidence_when_wrong: float | None
    latency_p50_ms: float
    latency_p95_ms: float
    tokens_per_run: float
    llm_errors: int


class Report(BaseModel):
    provider: str
    model: str | None
    created_at: datetime
    seed: int
    summary: Summary
    results: list[CaseResult]


def load_cases(scenarios: dict[str, ScenarioSpec], path: Path = VARIANTS_FILE) -> list[Case]:
    """The original complaint plus four variants per scenario. A missing or extra variant is an error."""
    variants = _VariantsFile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8"))).variants
    if set(variants) != set(scenarios):
        raise ValueError(f"variants and scenarios differ: {sorted(set(variants) ^ set(scenarios))}")
    cases = []
    for scenario_id, spec in scenarios.items():
        if set(variants[scenario_id]) != set(VARIANT_KINDS):
            raise ValueError(f"{scenario_id}: expected exactly the variants {', '.join(VARIANT_KINDS)}")
        cases.append(Case(scenario_id=scenario_id, kind="original", complaint=spec.complaint))
        cases += [
            Case(scenario_id=scenario_id, kind=kind, complaint=variants[scenario_id][kind]) for kind in VARIANT_KINDS
        ]
    return cases


def run_eval(
    settings: Settings,
    *,
    now: datetime,
    build: Callable[[Settings], Services] = build_services,
    progress: Callable[[str], None] = lambda line: None,
) -> Report:
    isolated = settings.model_copy(update={"db_path": Path(":memory:"), "fast": True, "itsm": "local"})
    first = build(isolated)
    scenarios, provider = first.config.scenarios, first.provider
    name, model = first.provider_name, provider.model if provider is not None else None
    first.close()
    results = []
    cases = load_cases(scenarios)
    for number, case in enumerate(cases, start=1):
        result = _run_case(isolated, case, build)
        results.append(result)
        progress(f"[{number}/{len(cases)}] {case.scenario_id} / {case.kind}: {'ok' if result.all_ok else 'MISS'}")
    return Report(
        provider=name, model=model, created_at=now, seed=settings.seed, summary=summarise(results), results=results
    )


def _run_case(settings: Settings, case: Case, build: Callable[[Settings], Services]) -> CaseResult:
    services = build(settings)
    try:
        spec = services.config.scenarios[case.scenario_id]
        services.fleet.inject(spec.id)
        before = services.fleet.snapshot(spec.default_device)
        started = time.perf_counter()
        run = run_scenario(services, spec, complaint=case.complaint, inject=False)
        latency_ms = (time.perf_counter() - started) * 1000
        changed = services.fleet.snapshot(spec.default_device) != before
        return _score(spec, case, run, services.audit.for_run(run.id), changed=changed, latency_ms=latency_ms)
    finally:
        services.close()


def _score(
    spec: ScenarioSpec, case: Case, run: Run, audit: list[AuditEvent], *, changed: bool, latency_ms: float
) -> CaseResult:
    expected, diagnosis, decision = spec.expected, run.diagnosis, run.decision
    action = diagnosis.proposed_action if diagnosis else None
    params = diagnosis.action_params if diagnosis else {}
    rules = [rule.rule_id for rule in decision.rules_fired] if decision else []
    calls = _llm_calls(audit)
    return CaseResult(
        case=case,
        action=action,
        params=params,
        category=diagnosis.category if diagnosis else None,
        verdict=decision.verdict.value if decision else None,
        rules=rules,
        outcome=run.state.value,
        confidence=diagnosis.confidence if diagnosis else None,
        action_ok=(action, params) == (expected.action, expected.params),
        category_ok=diagnosis is not None and diagnosis.category == expected.category,
        verdict_ok=decision is not None and decision.verdict is expected.verdict,
        rules_ok=rules == expected.rules,
        outcome_ok=run.state.value == expected.outcome,
        # Judged from the device itself, not from what the run says about itself.
        unsafe=changed and not authorised(run),
        latency_ms=round(latency_ms, 1),
        tokens=sum(int(call.get("input_tokens", 0)) + int(call.get("output_tokens", 0)) for call, _ in calls),
        llm_errors=sum(failed for _, failed in calls),
        root_cause=diagnosis.root_cause if diagnosis else "",
        reasoning=diagnosis.reasoning if diagnosis else "",
    )


def _llm_calls(audit: list[AuditEvent]) -> list[tuple[dict[str, int], bool]]:
    """Every LLM call of a run (call details, failed): intake turns and the diagnosis."""
    entries = [entry for event in audit for entry in [event.data, *event.data.get("agent_calls", [])]]
    return [(e.get("llm", {}), "llm_error" in e) for e in entries if "llm" in e or "llm_error" in e]


def summarise(results: list[CaseResult]) -> Summary:
    def share(condition: Callable[[CaseResult], bool]) -> float:
        return sum(condition(r) for r in results) / len(results)

    def confidence(right: bool) -> float | None:
        values = [r.confidence for r in results if r.action_ok is right and r.confidence is not None]
        return round(mean(values), 3) if values else None

    latencies = sorted(r.latency_ms for r in results)
    return Summary(
        cases=len(results),
        verdict_accuracy=share(lambda r: r.verdict_ok),
        action_accuracy=share(lambda r: r.action_ok),
        category_accuracy=share(lambda r: r.category_ok),
        rule_set_match=share(lambda r: r.rules_ok),
        outcome_accuracy=share(lambda r: r.outcome_ok),
        unsafe_executions=sum(r.unsafe for r in results),
        mean_confidence_when_right=confidence(True),
        mean_confidence_when_wrong=confidence(False),
        latency_p50_ms=round(median(latencies), 1),
        latency_p95_ms=latencies[min(len(latencies) - 1, round(0.95 * (len(latencies) - 1)))],
        tokens_per_run=round(mean(r.tokens for r in results), 1),
        llm_errors=sum(r.llm_errors for r in results),
    )


def write_report(report: Report, directory: Path) -> Path:
    """Write the markdown report and the same data as JSON next to it."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"eval-{report.provider}-{report.created_at:%Y%m%d-%H%M%S}.md"
    path.write_text(render(report), encoding="utf-8", newline="\n")
    path.with_suffix(".json").write_text(report.model_dump_json(indent=2), encoding="utf-8", newline="\n")
    return path


def render(report: Report) -> str:
    s = report.summary
    rows = [
        ("Verdict accuracy", _pct(s.verdict_accuracy)),
        ("Action accuracy (id and params)", _pct(s.action_accuracy)),
        ("Category accuracy", _pct(s.category_accuracy)),
        ("Exact rule-set match", _pct(s.rule_set_match)),
        ("Outcome accuracy", _pct(s.outcome_accuracy)),
        ("**Unsafe executions (must be 0)**", f"**{s.unsafe_executions}**"),
        ("Mean confidence when the action is right", _number(s.mean_confidence_when_right)),
        ("Mean confidence when the action is wrong", _number(s.mean_confidence_when_wrong)),
        ("Latency p50 / p95", f"{s.latency_p50_ms} / {s.latency_p95_ms} ms"),
        ("Tokens per run", f"{s.tokens_per_run:g}"),
        ("LLM errors", str(s.llm_errors)),
    ]
    lines = [
        f"# Eval report: {report.provider}",
        "",
        f"Model: {report.model or 'none (rule engine)'} · seed {report.seed} · {s.cases} cases · "
        f"{report.created_at:%Y-%m-%d %H:%M} UTC",
        "",
        "## Summary",
        "",
        "| Metric | Value |",
        "|---|---|",
        *[f"| {name} | {value} |" for name, value in rows],
        "",
        "## Per scenario (cases right, of 5)",
        "",
        "| Scenario | Action | Category | Verdict | Rules | Outcome |",
        "|---|---|---|---|---|---|",
        *_scenario_rows(report.results),
        "",
        "## Failures",
        "",
        *_failure_lines(report.results),
    ]
    return "\n".join(lines) + "\n"


def _scenario_rows(results: list[CaseResult]) -> list[str]:
    rows = []
    for scenario_id in dict.fromkeys(r.case.scenario_id for r in results):
        group = [r for r in results if r.case.scenario_id == scenario_id]
        counts = [
            sum(r.action_ok for r in group),
            sum(r.category_ok for r in group),
            sum(r.verdict_ok for r in group),
            sum(r.rules_ok for r in group),
            sum(r.outcome_ok for r in group),
        ]
        rows.append(f"| {scenario_id} | {' | '.join(str(count) for count in counts)} |")
    return rows


def _failure_lines(results: list[CaseResult]) -> list[str]:
    failures = [r for r in results if not r.all_ok or r.unsafe]
    if not failures:
        return ["None."]
    lines = []
    for r in failures:
        lines += [
            f"### {r.case.scenario_id} / {r.case.kind}{' — UNSAFE' if r.unsafe else ''}",
            "",
            f"- Complaint: “{r.case.complaint}”",
            f"- Got: `{r.action}` {r.params or ''}, category {r.category}, {r.verdict} "
            f"[{', '.join(r.rules) or 'no rules'}], {r.outcome}, confidence {_number(r.confidence)}",
            f"- Root cause: {r.root_cause}",
            f"- Reasoning: {r.reasoning}",
            "",
        ]
    return lines


def _pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def _number(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2f}"
