"""One place that wires the system together. The API, the CLI and the tests all build through it."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from autoresolve.agents.diagnosis import Diagnoser, LLMDiagnoser
from autoresolve.agents.intake import IntakeAgent, LLMIntake
from autoresolve.agents.offline_rules import RuleDiagnoser, RuleIntake
from autoresolve.config_files import AppConfig, load_config
from autoresolve.endpoint.agent import EndpointAgent
from autoresolve.endpoint.simulator import Fleet
from autoresolve.endpoint.telemetry import TelemetryCollector
from autoresolve.execution.executor import Executor
from autoresolve.execution.validator import Validator
from autoresolve.governance.engine import GovernanceEngine
from autoresolve.itsm.base import ITSMAdapter
from autoresolve.itsm.local import FALLBACK_PREFIX, LocalITSM
from autoresolve.itsm.servicenow import ServiceNowITSM
from autoresolve.knowledge.history import IncidentHistory
from autoresolve.knowledge.kb import KnowledgeBase
from autoresolve.llm.anthropic_provider import AnthropicProvider
from autoresolve.llm.base import LLMProvider
from autoresolve.llm.openai_provider import OpenAIProvider
from autoresolve.models import Device, utcnow
from autoresolve.settings import Settings
from autoresolve.store.audit_repo import AuditRepo
from autoresolve.store.db import Database
from autoresolve.store.incidents_repo import IncidentsRepo
from autoresolve.store.runs_repo import RunsRepo
from autoresolve.store.sessions_repo import SessionsRepo
from autoresolve.store.telemetry_repo import TelemetryRepo
from autoresolve.workflow.intake_flow import IntakeFlow
from autoresolve.workflow.runner import WorkflowRunner


@dataclass
class Services:
    settings: Settings
    config: AppConfig
    db: Database
    clock: Callable[[], datetime]
    fleet: Fleet
    collector: TelemetryCollector
    agent: EndpointAgent
    kb: KnowledgeBase
    history: IncidentHistory
    provider: LLMProvider | None
    intake_agent: IntakeAgent
    diagnoser: Diagnoser
    fallback_intake: IntakeAgent | None
    fallback_diagnoser: Diagnoser | None
    engine: GovernanceEngine
    executor: Executor
    validator: Validator
    itsm: ITSMAdapter
    itsm_fallback: ITSMAdapter
    runs: RunsRepo
    audit: AuditRepo
    telemetry: TelemetryRepo
    sessions: SessionsRepo
    devices: dict[str, Device]
    runner: WorkflowRunner = field(init=False)
    intake: IntakeFlow = field(init=False)

    def __post_init__(self) -> None:
        self.runner = WorkflowRunner(self)
        self.intake = IntakeFlow(self)

    @property
    def provider_name(self) -> str:
        return self.provider.name if self.provider is not None else "offline"

    def llm_details(self) -> dict[str, Any]:
        """The current thread's latest LLM call, for audit data. Empty in offline mode."""
        call = self.provider.last_call if self.provider is not None else None
        return {"llm": asdict(call)} if call is not None else {}

    def close(self) -> None:
        self.db.close()


def build_services(settings: Settings, **overrides: Any) -> Services:
    """Wire everything from settings. Tests replace single parts by field name."""

    def part(name: str, make: Callable[[], Any]) -> Any:
        return overrides.pop(name) if name in overrides else make()

    config: AppConfig = part("config", lambda: load_config(settings.config_dir))
    devices = {device.id: device for device in config.fleet}
    db: Database = part("db", lambda: Database(settings.db_path))
    clock: Callable[[], datetime] = part("clock", lambda: utcnow)
    telemetry = TelemetryRepo(db)
    incidents = IncidentsRepo(db)
    fleet: Fleet = part("fleet", lambda: Fleet(config.fleet, config.scenarios, settings.seed))
    collector: TelemetryCollector = part("collector", lambda: TelemetryCollector(fleet, telemetry))
    agent: EndpointAgent = part(
        "agent", lambda: EndpointAgent(fleet, config.catalog, seed=settings.seed, fast=settings.fast)
    )
    provider: LLMProvider | None = part("provider", lambda: _provider(settings))
    use_fallback = provider is not None and settings.llm_fallback == "offline"
    group = settings.servicenow_assignment_group
    services = Services(
        settings=settings,
        config=config,
        db=db,
        clock=clock,
        fleet=fleet,
        collector=collector,
        agent=agent,
        kb=part("kb", lambda: KnowledgeBase.load(settings.data_dir / "kb")),
        history=part("history", lambda: IncidentHistory.load(settings.data_dir / "history" / "incidents.jsonl")),
        provider=provider,
        intake_agent=part(
            "intake_agent", lambda: RuleIntake(devices) if provider is None else LLMIntake(provider, devices)
        ),
        diagnoser=part("diagnoser", lambda: RuleDiagnoser() if provider is None else LLMDiagnoser(provider)),
        fallback_intake=part("fallback_intake", lambda: RuleIntake(devices) if use_fallback else None),
        fallback_diagnoser=part("fallback_diagnoser", lambda: RuleDiagnoser() if use_fallback else None),
        engine=GovernanceEngine(config.catalog, config.policy),
        executor=Executor(agent, collector, config.catalog, config.policy),
        validator=Validator(collector),
        itsm=part("itsm", lambda: _itsm(settings, incidents)),
        itsm_fallback=LocalITSM(incidents, assignment_group=group, prefix=FALLBACK_PREFIX),
        runs=RunsRepo(db, clock),
        audit=AuditRepo(db),
        telemetry=telemetry,
        sessions=SessionsRepo(db),
        devices=devices,
    )
    if overrides:
        raise TypeError(f"unknown overrides {sorted(overrides)}")
    return services


def _provider(settings: Settings) -> LLMProvider | None:
    key = settings.llm_api_key.get_secret_value() if settings.llm_api_key is not None else None
    if settings.llm_provider == "anthropic":
        return AnthropicProvider(model=settings.llm_model or "", api_key=key)
    if settings.llm_provider == "openai":
        return OpenAIProvider(model=settings.llm_model or "", api_key=key, base_url=settings.llm_base_url)
    return None


def _itsm(settings: Settings, incidents: IncidentsRepo) -> ITSMAdapter:
    if settings.itsm == "local":
        return LocalITSM(incidents, assignment_group=settings.servicenow_assignment_group)
    assert settings.servicenow_password is not None  # Settings validated that the credentials are complete
    return ServiceNowITSM(
        instance=settings.servicenow_instance or "",
        user=settings.servicenow_user or "",
        password=settings.servicenow_password.get_secret_value(),
        assignment_group=settings.servicenow_assignment_group,
        close_code=settings.servicenow_close_code,
    )
