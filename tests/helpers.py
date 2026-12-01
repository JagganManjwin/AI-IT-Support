"""Test helpers: read the docs as the spec, and build domain objects with one thing changed."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from autoresolve.config_files import AppConfig
from autoresolve.governance.engine import DeviceHistory, GovernanceContext
from autoresolve.models import Diagnosis, Evidence, IssueSummary, ProcessInfo, TelemetrySnapshot

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config"
NOW = datetime(2026, 1, 15, 9, 30, tzinfo=UTC)


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def fenced_blocks(doc: str, language: str) -> list[str]:
    """Every fenced block of one language in a doc, in order."""
    blocks = re.findall(rf"```{language}\n(.*?)```", read(doc), re.DOTALL)
    assert blocks, f"no {language} block in {doc}"
    return blocks


def build_telemetry(**overrides: Any) -> TelemetrySnapshot:
    """A healthy device."""
    values: dict[str, Any] = {
        "device_id": "LT-0142",
        "cpu_pct": 14.0,
        "mem_pct": 48.0,
        "disk_total_gb": 256.0,
        "disk_free_gb": 54.0,
        "disk_free_pct": 21.1,
        "temp_cache_gb": 6.0,
        "top_processes": [
            ProcessInfo(name="chrome.exe", cpu_pct=5.0, mem_mb=1400),
            ProcessInfo(name="MsMpEng.exe", cpu_pct=1.5, mem_mb=260),
        ],
        "services": {"Spooler": "running", "VpnClient": "running"},
        "dns_ok": True,
        "dns_latency_ms": 18.0,
        "network_latency_ms": 25.0,
        "packet_loss_pct": 0.2,
        "vpn_connected": True,
        "uptime_hours": 52.0,
        "app_crashes_24h": {"EXCEL.EXE": 2},
        "collected_at": NOW,
    }
    return TelemetrySnapshot.model_validate({**values, **overrides})


def build_diagnosis(**overrides: Any) -> Diagnosis:
    """A confident, grounded proposal to flush DNS."""
    values: dict[str, Any] = {
        "root_cause": "DNS cache is corrupt",
        "category": "network",
        "confidence": 0.9,
        "evidence": [Evidence(metric="dns_ok", observed=False, interpretation="names do not resolve")],
        "proposed_action": "flush_dns",
        "action_params": {},
        "kb_refs": ["KB0003"],
        "reasoning": "dns_ok is false",
    }
    return Diagnosis.model_validate({**values, **overrides})


def build_issue(**overrides: Any) -> IssueSummary:
    values: dict[str, Any] = {
        "device_id": "LT-0142",
        "caller": "Priya Nair",
        "symptom": "Websites will not load",
        "category": "network",
        "urgency": "medium",
        "details": "Websites will not load. Started an hour ago.",
    }
    return IssueSummary.model_validate({**values, **overrides})


def build_ctx(config: AppConfig, **overrides: Any) -> GovernanceContext:
    """A context that passes every rule. Diagnosis, telemetry, device and policy take dict overrides."""
    device = config.fleet[0].model_dump()
    policy = config.policy.model_dump()
    values: dict[str, Any] = {
        "diagnosis": build_diagnosis(**overrides.pop("diagnosis", {})),
        "telemetry": build_telemetry(**{"dns_ok": False, **overrides.pop("telemetry", {})}),
        "device": {**device, **overrides.pop("device", {})},
        "policy": {**policy, **overrides.pop("policy", {})},
        "catalog": config.catalog,
        "historical_success": (0.88, 36),
        "device_history": DeviceHistory(auto_actions_24h=0, failed_actions_24h=[]),
        "now": NOW,
    }
    return GovernanceContext.model_validate({**values, **overrides})
