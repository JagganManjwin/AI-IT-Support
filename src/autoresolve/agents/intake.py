"""Intake: turn a conversation into an IssueSummary. It gathers facts and decides nothing."""

from __future__ import annotations

from typing import Protocol

from autoresolve.agents.prompts import INTAKE_SYSTEM
from autoresolve.llm.base import LLMProvider
from autoresolve.models import ChatTurn, Device, IntakeReply, IssueSummary
from autoresolve.store.sessions_repo import IntakeSession

MAX_QUESTIONS = 2
CHECKING_REPLY = "Thanks, that helps. I'm checking your device now."


class IntakeAgent(Protocol):
    def respond(self, session: IntakeSession, message: str) -> IntakeReply: ...


def employee_texts(session: IntakeSession, message: str) -> list[str]:
    return [turn.text for turn in session.turns if turn.role == "employee"] + [message]


def plain_summary(session: IntakeSession, message: str, device: Device) -> IssueSummary:
    """The employee's words without interpretation, for when no agent could summarise them."""
    texts = employee_texts(session, message)
    return IssueSummary(
        device_id=device.id,
        caller=device.user,
        symptom=" ".join(texts[0].split()),
        category="other",
        urgency="medium",
        details="\n".join(texts),
    )


class LLMIntake:
    """The model writes the words; the question cap and the identity fields are enforced here."""

    def __init__(self, provider: LLMProvider, devices: dict[str, Device]) -> None:
        self._provider = provider
        self._devices = devices

    def respond(self, session: IntakeSession, message: str) -> IntakeReply:
        device = self._devices[session.device_id]
        reply = self._provider.structured(
            system=INTAKE_SYSTEM.format(device_json=device.model_dump_json(), questions_asked=session.questions_asked),
            user=_transcript([*session.turns, ChatTurn(role="employee", text=message)]),
            schema=IntakeReply,
        )
        if not reply.ready and session.questions_asked < MAX_QUESTIONS:
            return IntakeReply(ready=False, reply=reply.reply)
        summary = reply.summary or plain_summary(session, message, device)
        # The session says who this is about. A model must not be able to point a run at another device.
        summary = summary.model_copy(update={"device_id": device.id, "caller": device.user})
        return IntakeReply(ready=True, reply=reply.reply if reply.ready else CHECKING_REPLY, summary=summary)


def _transcript(turns: list[ChatTurn]) -> str:
    return "\n".join(f"{turn.role}: {turn.text}" for turn in turns)
