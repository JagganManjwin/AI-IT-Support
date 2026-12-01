"""Employee chat."""

from __future__ import annotations

from fastapi import APIRouter

from autoresolve.api.deps import ServicesDep
from autoresolve.api.schemas import SessionMessageRequest, SessionResponse, StartSessionRequest
from autoresolve.endpoint.simulator import UnknownScenario
from autoresolve.models import Run

router = APIRouter(prefix="/intake/sessions")


@router.post("")
def start_session(body: StartSessionRequest, services: ServicesDep) -> SessionResponse:
    if body.scenario_id is not None and body.scenario_id not in services.config.scenarios:
        raise UnknownScenario(body.scenario_id)
    session, reply = services.intake.start(body.device_id, body.message, body.scenario_id)
    return SessionResponse(session=session, reply=reply)


@router.post("/{session_id}/messages")
def send_message(session_id: str, body: SessionMessageRequest, services: ServicesDep) -> SessionResponse:
    session, reply = services.intake.message(session_id, body.message)
    return SessionResponse(session=session, reply=reply)


@router.post("/{session_id}/submit")
def submit_session(session_id: str, services: ServicesDep) -> Run:
    return services.intake.submit(session_id)
