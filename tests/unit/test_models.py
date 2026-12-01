"""The typed contracts match docs/DATA_MODEL.md: fields may be added, never renamed or removed."""

from __future__ import annotations

import ast
from enum import Enum

import pytest
from helpers import fenced_blocks
from pydantic import ValidationError

from autoresolve import models
from autoresolve.endpoint import scenarios
from autoresolve.governance import catalog, engine, policy
from autoresolve.models import (
    VERDICT_SEVERITY,
    Approval,
    Diagnosis,
    Evidence,
    GovernanceDecision,
    IssueSummary,
    ProcessInfo,
    RuleResult,
    Run,
    TelemetrySnapshot,
    Verdict,
)
from autoresolve.store import sessions_repo

MODULES = (models, catalog, policy, engine, scenarios, sessions_repo)


def documented_classes() -> dict[str, set[str]]:
    """Class name -> field or enum member names, parsed from every python block in the doc."""
    found: dict[str, set[str]] = {}
    for block in fenced_blocks("docs/DATA_MODEL.md", "python"):
        for node in ast.parse(block).body:
            if not isinstance(node, ast.ClassDef):
                continue
            names = {n.target.id for n in node.body if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name)}
            names |= {
                t.id for n in node.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)
            }
            found[node.name] = names
    return found


def make_run(**overrides: object) -> Run:
    issue = IssueSummary(
        device_id="LT-0142",
        caller="Priya Nair",
        symptom="slow laptop",
        category="performance",
        urgency="medium",
        details="since yesterday",
    )
    return Run.model_validate({"id": "run-1", "device_id": "LT-0142", "issue": issue, **overrides})


def make_telemetry() -> TelemetrySnapshot:
    return TelemetrySnapshot(
        device_id="LT-0142",
        cpu_pct=14,
        mem_pct=48,
        disk_total_gb=256,
        disk_free_gb=54,
        disk_free_pct=21.1,
        temp_cache_gb=6,
        top_processes=[ProcessInfo(name=f"p{n}.exe", cpu_pct=n, mem_mb=1) for n in range(6)],
        services={"Spooler": "running"},
        dns_ok=True,
        dns_latency_ms=18,
        network_latency_ms=25,
        packet_loss_pct=0.2,
        vpn_connected=True,
        uptime_hours=52,
    )


def test_documented_contract_is_not_empty() -> None:
    assert {"Run", "Diagnosis", "GovernanceContext", "IntakeSession", "ScenarioSpec"} <= set(documented_classes())


@pytest.mark.parametrize(("name", "fields"), documented_classes().items())
def test_class_has_every_documented_field(name: str, fields: set[str]) -> None:
    cls = next((getattr(m, name) for m in MODULES if hasattr(m, name)), None)
    assert cls is not None, f"{name} is documented but not implemented"
    actual = set(cls.__members__) if issubclass(cls, Enum) else set(cls.model_fields)
    assert fields <= actual


def test_verdict_severity_orders_blocked_above_approval_above_safe() -> None:
    assert set(VERDICT_SEVERITY) == set(Verdict)
    assert VERDICT_SEVERITY[Verdict.BLOCKED] > VERDICT_SEVERITY[Verdict.APPROVAL] > VERDICT_SEVERITY[Verdict.SAFE]


def test_run_survives_a_json_round_trip() -> None:
    """Runs are stored as JSON and resumed from it, so nothing may be lost or change type."""
    run = make_run(
        diagnosis=Diagnosis(
            root_cause="temp files",
            category="storage",
            confidence=0.92,
            evidence=[Evidence(metric="dns_ok", observed=False, interpretation="dns is down")],
            proposed_action="clear_temp_files",
            reasoning="disk is full",
        ),
        decision=GovernanceDecision(verdict=Verdict.SAFE, risk="low", rules_fired=[], rules_evaluated=16),
        approval=Approval(approver="Sam", decision="approved"),
    )
    assert Run.model_validate_json(run.model_dump_json()) == run


@pytest.mark.parametrize("confidence", [-0.01, 1.01])
def test_confidence_must_be_a_probability(confidence: float) -> None:
    with pytest.raises(ValidationError):
        Diagnosis(root_cause="x", category="x", confidence=confidence, evidence=[], proposed_action=None, reasoning="x")


def test_compact_telemetry_keeps_five_processes_and_omits_identity() -> None:
    compact = make_telemetry().compact()
    assert len(compact["top_processes"]) == 5
    assert "device_id" not in compact


def test_decision_summary_names_every_fired_rule() -> None:
    passed = GovernanceDecision(verdict=Verdict.SAFE, risk="low", rules_fired=[], rules_evaluated=16)
    assert passed.summary == "All policy checks passed."
    fired = [RuleResult(rule_id=i, name=i, effect=Verdict.APPROVAL, reason=f"because {i}") for i in ("G-08", "G-10")]
    decision = GovernanceDecision(verdict=Verdict.APPROVAL, risk="medium", rules_fired=fired, rules_evaluated=16)
    assert decision.summary == "G-08 because G-08; G-10 because G-10"


def test_intake_session_caps_questions_at_two() -> None:
    with pytest.raises(ValidationError):
        sessions_repo.IntakeSession(id="s", device_id="LT-0142", status="gathering", turns=[], questions_asked=3)
