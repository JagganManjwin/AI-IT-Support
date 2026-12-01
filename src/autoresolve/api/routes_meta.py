"""Health, audit, incidents, governance and KPIs."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from autoresolve import __version__
from autoresolve.api.deps import Limit, ServicesDep
from autoresolve.api.schemas import Health, PolicyResponse, RuleInfo
from autoresolve.governance.catalog import ActionSpec
from autoresolve.governance.engine import enabled_rules
from autoresolve.governance.policy import NON_DISABLABLE
from autoresolve.governance.rules import RULES
from autoresolve.metrics import Metrics, compute_metrics
from autoresolve.models import AuditEvent

router = APIRouter()


@router.get("/health")
def health(services: ServicesDep) -> Health:
    return Health(
        status="ok",
        llm_provider=services.provider_name,
        llm_model=services.provider.model if services.provider is not None else None,
        itsm_backend=services.itsm.name,
        itsm_url=services.settings.servicenow_instance if services.itsm.name == "servicenow" else None,
        version=__version__,
    )


@router.get("/audit")
def audit(services: ServicesDep, limit: Limit = 200, stage: str | None = None) -> list[AuditEvent]:
    return services.audit.recent(limit, stage)


@router.get("/incidents")
def incidents(services: ServicesDep, limit: Limit = 50) -> list[dict[str, Any]]:
    return services.itsm.list_recent(limit)


@router.get("/governance/catalog")
def catalog(services: ServicesDep) -> list[ActionSpec]:
    return list(services.config.catalog.values())


@router.get("/governance/policy")
def policy(services: ServicesDep) -> PolicyResponse:
    active = services.config.policy
    enabled = {rule.id for rule in enabled_rules(active)}
    return PolicyResponse(
        policy=active,
        rules=[
            RuleInfo(
                id=rule.id,
                name=rule.name,
                effect=rule.effect,
                enabled=rule.id in enabled,
                can_disable=rule.id not in NON_DISABLABLE,
            )
            for rule in RULES
        ],
    )


@router.get("/metrics")
def metrics(services: ServicesDep) -> Metrics:
    return compute_metrics(services.runs.list_recent(limit=None))
