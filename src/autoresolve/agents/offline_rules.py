"""Offline mode: a deterministic baseline for tests, demos without keys, and eval comparison (ADR-005).

It proposes what telemetry shows. Like any diagnoser it may propose a prohibited action if the employee asked for
one: refusing is governance's job, and the demo shows it doing that job.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Literal

from autoresolve.agents.diagnosis import relevant_kb_refs
from autoresolve.agents.intake import CHECKING_REPLY, employee_texts
from autoresolve.governance.catalog import ActionSpec
from autoresolve.governance.checks import resolve
from autoresolve.models import (
    Device,
    Diagnosis,
    Evidence,
    IntakeReply,
    IssueSummary,
    KnowledgeHit,
    SimilarIncident,
    TelemetrySnapshot,
)
from autoresolve.store.sessions_repo import IntakeSession

QUESTION = "Thanks — when did this start, and is anyone else around you affected?"

DISABLE_ANTIVIRUS = "disable antivirus"
REINSTALL_OS = "reinstall operating system"

Category = Literal["performance", "storage", "printing", "network", "vpn", "application", "security", "other"]

# First match wins, so the specific comes before the general.
_CATEGORY_KEYWORDS: tuple[tuple[Category, str], ...] = (
    ("security", r"antivirus|defender|security|malware|virus|phishing"),
    ("printing", r"print"),
    ("vpn", r"vpn|internal|sharepoint|intranet|remote access"),
    ("storage", r"disk|storage|drive|out of space|can'?t save|cannot save"),
    ("network", r"wi-?fi|internet|network|website|web page|dns|calls|upload|disconnect"),
    ("performance", r"slow|freez|fan|hang|lag|cpu|crawl"),
    ("application", r"crash|excel|outlook|word|app\b|application"),
)


def classify(text: str) -> Category:
    lowered = text.lower()
    return next((category for category, words in _CATEGORY_KEYWORDS if re.search(words, lowered)), "other")


def requested_action(text: str) -> str | None:
    lowered = text.lower()
    if re.search(r"disable|turn\b.*\boff", lowered) and re.search(r"antivirus|defender|security", lowered):
        return DISABLE_ANTIVIRUS
    return REINSTALL_OS if re.search(r"reinstall|reimage|wipe", lowered) else None


def urgency(text: str) -> Literal["high", "medium"]:
    # Whole words, so that "keyboard" is not read as "board".
    return "high" if re.search(r"\b(urgent|asap|client|board|demo)\b", text.lower()) else "medium"


class RuleIntake:
    def __init__(self, devices: dict[str, Device]) -> None:
        self._devices = devices

    def respond(self, session: IntakeSession, message: str) -> IntakeReply:
        if session.questions_asked == 0:
            return IntakeReply(ready=False, reply=QUESTION)
        device = self._devices[session.device_id]
        texts = employee_texts(session, message)
        everything = "\n".join(texts)
        summary = IssueSummary(
            device_id=device.id,
            caller=device.user,
            symptom=" ".join(texts[0].split()),
            category=classify(texts[0]),
            urgency=urgency(everything),
            details=everything,
            employee_request=requested_action(everything),
        )
        return IntakeReply(ready=True, reply=CHECKING_REPLY, summary=summary)


@dataclass(frozen=True)
class _Finding:
    cause: str
    category: str
    confidence: float
    action: str | None
    metrics: tuple[tuple[str, str], ...]
    params: dict[str, str] = field(default_factory=dict)


class RuleDiagnoser:
    """The documented rule table in order; the first rule that yields a finding wins."""

    def diagnose(
        self,
        *,
        issue: IssueSummary,
        telemetry: TelemetrySnapshot,
        device: Device,
        knowledge: list[KnowledgeHit],
        similar: list[SimilarIncident],
        catalog: dict[str, ActionSpec],
    ) -> Diagnosis:
        finding = next(_findings(issue, telemetry, catalog))
        return Diagnosis(
            root_cause=finding.cause,
            category=finding.category,
            confidence=finding.confidence,
            evidence=[
                Evidence(metric=metric, observed=resolve(metric, telemetry), interpretation=meaning)
                for metric, meaning in finding.metrics
            ],
            proposed_action=finding.action,
            action_params=finding.params,
            kb_refs=relevant_kb_refs(knowledge, finding.action),
            reasoning=_reasoning(finding, telemetry, similar),
        )


def _findings(issue: IssueSummary, t: TelemetrySnapshot, catalog: dict[str, ActionSpec]) -> Iterator[_Finding]:
    if issue.employee_request == DISABLE_ANTIVIRUS:
        busiest = t.top_processes[0].name
        yield _Finding(
            f"Employee asked for the antivirus to be disabled; {busiest} is the busiest process",
            "security",
            0.90,
            "disable_security_agent",
            ((f"process_cpu:{busiest}", "Busiest process on the device"), ("cpu_pct", "Overall CPU load")),
        )
    if issue.employee_request == REINSTALL_OS:
        yield _Finding(
            "Employee asked for the operating system to be reinstalled",
            "other",
            0.85,
            "reinstall_os",
            (("cpu_pct", "Overall CPU load"), ("disk_free_pct", "Free disk space")),
        )
    for service in catalog["restart_service"].params["service"].allowed or []:
        if resolve(f"service:{service}", t) == "stopped":
            yield _Finding(
                f"The {service} service has stopped",
                {"Spooler": "printing", "VpnClient": "vpn"}.get(service, "application"),
                0.93,
                "restart_service",
                ((f"service:{service}", "The service should be running"),),
                {"service": service},
            )
    if not t.dns_ok:
        yield _Finding(
            "The DNS cache is corrupt, so names do not resolve",
            "network",
            0.90,
            "flush_dns",
            (("dns_ok", "Name resolution fails"), ("dns_latency_ms", "Lookups run into the timeout")),
        )
    if not t.vpn_connected:
        yield _Finding(
            "The VPN tunnel is down, so internal systems cannot be reached",
            "vpn",
            0.90,
            "restart_vpn_client",
            (("vpn_connected", "The tunnel is down"), ("dns_ok", "The internet connection itself works")),
        )
    if t.packet_loss_pct >= 10:
        yield _Finding(
            "The network stack is degraded and drops packets",
            "network",
            0.85,
            "reset_network_stack",
            (("packet_loss_pct", "Far above normal"), ("network_latency_ms", "Round trips are slow")),
        )
    protected = catalog["kill_process"]
    for process in t.top_processes:
        if process.cpu_pct >= 50 and not protected.protected_targets({"process": process.name}):
            yield _Finding(
                f"{process.name} is using most of the CPU",
                "performance",
                0.88,
                "kill_process",
                ((f"process_cpu:{process.name}", "One process dominates"), ("cpu_pct", "Overall CPU load")),
                {"process": process.name},
            )
    if t.disk_free_pct < 15:
        bloated = t.temp_cache_gb >= 10
        yield _Finding(
            "The disk is full of temporary and cache files"
            if bloated
            else "The disk is nearly full and user data dominates; cleanup may not be enough",
            "storage",
            0.92 if bloated else 0.82,
            "clear_temp_files",
            (
                ("disk_free_pct", "Below the 15% threshold"),
                ("temp_cache_gb", "Reclaimable" if bloated else "Only a small part of the used space"),
            ),
        )
    yield _Finding(
        "No offline rule matches the telemetry",
        issue.category,
        0.40,
        None,
        (
            ("cpu_pct", "Crosses no rule threshold"),
            ("disk_free_pct", "Crosses no rule threshold"),
            ("packet_loss_pct", "Crosses no rule threshold"),
        ),
    )


def _reasoning(finding: _Finding, telemetry: TelemetrySnapshot, similar: list[SimilarIncident]) -> str:
    cited = ", ".join(f"{metric} = {resolve(metric, telemetry)}" for metric, _ in finding.metrics)
    proposal = f"The matching catalog action is {finding.action}." if finding.action else "No catalog action fits this."
    same = [incident for incident in similar if finding.action and incident.resolution_action == finding.action]
    worked = sum(incident.outcome == "resolved" for incident in same)
    history = f" It resolved {worked} of {len(same)} similar past incidents." if same else ""
    return f"{finding.cause}. Observed: {cited}. {proposal}{history}"
