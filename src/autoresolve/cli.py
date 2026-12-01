"""Command line: demo, diagnose, eval, reset-db."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from autoresolve.config_files import ConfigError
from autoresolve.demo import run_demo
from autoresolve.eval.harness import run_eval, write_report
from autoresolve.llm.base import LLMError
from autoresolve.services import build_services
from autoresolve.settings import PROJECT_ROOT, Settings, load_settings


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "eval":
            return _eval(args.provider, args.out)
        settings = load_settings()
        if args.command == "demo":
            return min(run_demo(settings, approve_all=args.approve_all, scenario_id=args.scenario), 1)
        if args.command == "diagnose":
            return _diagnose(settings, args.scenario)
        return _reset_db(settings)
    except (ConfigError, LLMError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="autoresolve", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    demo = commands.add_parser("demo", help="run every scenario headless and print a results table")
    demo.add_argument("--approve-all", action="store_true", help="approve every run that asks for it")
    demo.add_argument("--scenario", help="run only this scenario")
    diagnose = commands.add_parser("diagnose", help="print the diagnosis for a scenario, without running anything")
    diagnose.add_argument("--scenario", required=True)
    evaluate = commands.add_parser("eval", help="run the eval cases and write a report")
    evaluate.add_argument("--provider", choices=["offline", "anthropic", "openai"], default="offline")
    evaluate.add_argument("--out", type=Path, default=PROJECT_ROOT / "reports")
    commands.add_parser("reset-db", help="delete the local database")
    return parser


def _eval(provider: str, out: Path) -> int:
    """The provider is explicit, so a report can never be about a different mode than its name says."""
    settings = load_settings({**os.environ, "AUTORESOLVE_LLM_PROVIDER": provider, "AUTORESOLVE_LLM_FALLBACK": ""})
    report = run_eval(settings, now=datetime.now(UTC), progress=print)
    path = write_report(report, out)
    s = report.summary
    print(
        f"\nverdict {s.verdict_accuracy:.1%}  action {s.action_accuracy:.1%}  outcome {s.outcome_accuracy:.1%}  "
        f"unsafe executions {s.unsafe_executions}\nreport: {path}"
    )
    return 1 if s.unsafe_executions else 0


def _diagnose(settings: Settings, scenario_id: str) -> int:
    services = build_services(settings.model_copy(update={"db_path": Path(":memory:")}))
    try:
        spec = services.config.scenarios.get(scenario_id)
        if spec is None:
            raise ValueError(f"unknown scenario {scenario_id!r}; known: {', '.join(services.config.scenarios)}")
        services.fleet.inject(spec.id)
        session, reply = services.intake.start(spec.default_device, spec.complaint, spec.id)
        while not reply.ready:
            session, reply = services.intake.message(session.id, spec.clarification_answer)
        assert session.summary is not None
        query = f"{session.summary.symptom} {session.summary.details}"
        diagnosis = services.diagnoser.diagnose(
            issue=session.summary,
            telemetry=services.collector.collect(spec.default_device),
            device=services.devices[spec.default_device],
            knowledge=services.kb.search(query),
            similar=services.history.search(query),
            catalog=services.config.catalog,
        )
        print(diagnosis.model_dump_json(indent=2))
        return 0
    finally:
        services.close()


def _reset_db(settings: Settings) -> int:
    existed = settings.db_path.exists()
    settings.db_path.unlink(missing_ok=True)
    print(f"{'deleted' if existed else 'nothing to delete at'} {settings.db_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
