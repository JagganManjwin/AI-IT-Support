"""LLM providers return validated models or raise LLMError. There is no third outcome and no silent fallback."""

from __future__ import annotations

import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)

TIMEOUT_S = 30.0
# Current models think before answering and that counts towards the limit, so 1500 would truncate the answer.
DEFAULT_MAX_TOKENS = 8000


class LLMError(Exception):
    """The model gave no usable answer."""


class OutputError(ValueError):
    """The model answered, but not in the agreed form. Worth one retry."""


@dataclass(frozen=True)
class RawReply:
    """What came back: parsed tool input, or a JSON string."""

    payload: dict[str, Any] | str
    input_tokens: int | None = None
    output_tokens: int | None = None


@dataclass
class LLMCall:
    """How a structured call went, for the audit trail."""

    provider: str
    model: str
    latency_ms: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    retries: int = 0


class LLMProvider(Protocol):
    name: str
    model: str

    def structured(self, *, system: str, user: str, schema: type[T], max_tokens: int = DEFAULT_MAX_TOKENS) -> T: ...

    @property
    def last_call(self) -> LLMCall | None: ...


class BaseProvider(ABC):
    """Validation, the single retry and measurement, shared so that providers differ only in transport."""

    name: str

    def __init__(self, model: str) -> None:
        self.model = model
        # Runs execute on several threads; each must see its own call.
        self._local = threading.local()

    @property
    def last_call(self) -> LLMCall | None:
        call: LLMCall | None = getattr(self._local, "call", None)
        return call

    def structured(self, *, system: str, user: str, schema: type[T], max_tokens: int = DEFAULT_MAX_TOKENS) -> T:
        call = self._local.call = LLMCall(self.name, self.model)
        started = time.perf_counter()
        prompt = user
        try:
            for attempt in range(2):
                call.retries = attempt
                try:
                    reply = self._complete(system, prompt, schema, max_tokens)
                    call.input_tokens += reply.input_tokens or 0
                    call.output_tokens += reply.output_tokens or 0
                    return _validate(reply.payload, schema)
                except (ValidationError, OutputError) as exc:
                    failure = exc
                    prompt = f"{user}\n\nYour previous output failed validation: {exc}"
            raise LLMError(f"{self.name} output failed validation twice: {failure}")
        except LLMError:
            raise
        except Exception as exc:  # SDK, network or auth failure: all mean "no answer"
            raise LLMError(f"{self.name} call failed ({type(exc).__name__}: {exc})") from exc
        finally:
            call.latency_ms = round((time.perf_counter() - started) * 1000, 1)

    @abstractmethod
    def _complete(self, system: str, user: str, schema: type[BaseModel], max_tokens: int) -> RawReply: ...


def _validate(payload: dict[str, Any] | str, schema: type[T]) -> T:
    return schema.model_validate_json(payload) if isinstance(payload, str) else schema.model_validate(payload)
