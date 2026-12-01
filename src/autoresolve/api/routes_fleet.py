"""Fleet and scenario lab."""

from __future__ import annotations

from fastapi import APIRouter

from autoresolve.api.deps import Limit, ServicesDep
from autoresolve.api.schemas import FleetItem, InjectRequest, InjectResponse, ResetResponse, device_health
from autoresolve.endpoint.scenarios import ScenarioSpec
from autoresolve.models import TelemetrySnapshot

router = APIRouter()


@router.get("/fleet")
def list_fleet(services: ServicesDep) -> list[FleetItem]:
    items = []
    for device in services.fleet.devices:
        telemetry = services.collector.collect(device.id)
        items.append(
            FleetItem(
                device=device,
                telemetry=telemetry,
                health=device_health(telemetry),
                active_scenario=services.fleet.get(device.id).active_scenario,
            )
        )
    return items


@router.get("/fleet/{device_id}/telemetry")
def telemetry_history(device_id: str, services: ServicesDep, limit: Limit = 50) -> list[TelemetrySnapshot]:
    services.fleet.get(device_id)
    return services.telemetry.history(device_id, limit)


@router.post("/fleet/{device_id}/reset")
def reset_device(device_id: str, services: ServicesDep) -> ResetResponse:
    state = services.fleet.reset(device_id)
    return ResetResponse(device_id=device_id, active_scenario=state.active_scenario)


@router.get("/scenarios")
def list_scenarios(services: ServicesDep) -> list[ScenarioSpec]:
    return list(services.config.scenarios.values())


@router.post("/scenarios/{scenario_id}/inject")
def inject_scenario(scenario_id: str, services: ServicesDep, body: InjectRequest | None = None) -> InjectResponse:
    state = services.fleet.inject(scenario_id, body.device_id if body is not None else None)
    spec = services.config.scenarios[scenario_id]
    return InjectResponse(
        device_id=state.device.id,
        scenario_id=scenario_id,
        complaint=spec.complaint,
        clarification_answer=spec.clarification_answer,
    )
