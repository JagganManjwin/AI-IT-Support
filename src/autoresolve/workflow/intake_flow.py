"""The intake conversation. Chat, headless runs, demo and eval all go through here, so they cannot diverge."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from autoresolve.agents.intake import CHECKING_REPLY, plain_summary
from autoresolve.llm.base import LLMError
from autoresolve.models import ChatTurn, IntakeReply, Run
from autoresolve.store.sessions_repo import IntakeSession, SessionConflict

if TYPE_CHECKING:
    from autoresolve.services import Services

NO_MORE_DETAILS = "I don't have any more details than that."


class IntakeFlow:
    def __init__(self, services: Services) -> None:
        self._s = services

    def start(self, device_id: str, message: str, scenario_id: str | None = None) -> tuple[IntakeSession, IntakeReply]:
        self._s.fleet.get(device_id)  # unknown devices fail here, before anything is stored
        session = IntakeSession(
            id=f"chat-{uuid.uuid4().hex[:10]}",
            device_id=device_id,
            status="gathering",
            turns=[],
            scenario_id=scenario_id,
        )
        return session, self._advance(session, message)

    def message(self, session_id: str, message: str) -> tuple[IntakeSession, IntakeReply]:
        session = self._s.sessions.get(session_id)
        if session.status != "gathering":
            raise SessionConflict(f"session {session_id} is {session.status} and takes no more messages")
        return session, self._advance(session, message)

    def submit(self, session_id: str) -> Run:
        session = self._s.sessions.claim_for_submission(session_id)
        assert session.summary is not None
        run = self._s.runner.start(
            session.summary,
            scenario_id=session.scenario_id,
            session_id=session.id,
            turns=[turn.model_dump(mode="json") for turn in session.turns],
            agent_calls=session.agent_calls,
        )
        session.run_id = run.id
        self._s.sessions.save(session)
        return run

    def run_headless(
        self, device_id: str, complaint: str, clarification: str | None = None, scenario_id: str | None = None
    ) -> Run:
        """Drive the conversation without a person: the complaint, then the clarification as the answer."""
        session, reply = self.start(device_id, complaint, scenario_id)
        answers = iter([clarification or NO_MORE_DETAILS])
        while not reply.ready:
            session, reply = self.message(session.id, next(answers, NO_MORE_DETAILS))
        return self.submit(session.id)

    def _advance(self, session: IntakeSession, message: str) -> IntakeReply:
        reply = self._respond(session, message)
        session.turns.append(ChatTurn(role="employee", text=message))
        session.turns.append(ChatTurn(role="agent", text=reply.reply))
        if reply.ready:
            session.status, session.summary = "ready", reply.summary
        else:
            session.questions_asked += 1
        self._s.sessions.save(session)
        return reply

    def _respond(self, session: IntakeSession, message: str) -> IntakeReply:
        s = self._s
        try:
            reply = s.intake_agent.respond(session, message)
            if details := s.llm_details():
                session.agent_calls.append(details)
            return reply
        except LLMError as exc:
            session.agent_calls.append({**s.llm_details(), "llm_error": str(exc)})
            if s.fallback_intake is not None:
                session.agent_calls.append({"fallback": "offline"})
                return s.fallback_intake.respond(session, message)
            # The report still has to reach someone: pass on the employee's own words.
            summary = plain_summary(session, message, s.devices[session.device_id])
            return IntakeReply(ready=True, reply=CHECKING_REPLY, summary=summary)
