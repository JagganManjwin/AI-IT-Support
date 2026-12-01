"""LLM provider contracts against faked SDK clients: request shape, parsing, one retry, then LLMError."""

from __future__ import annotations

import builtins
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import BaseModel, Field

from autoresolve.llm.anthropic_provider import AnthropicProvider
from autoresolve.llm.base import BaseProvider, LLMError
from autoresolve.llm.openai_provider import OpenAIProvider


class Answer(BaseModel):
    text: str
    score: float = Field(ge=0, le=1)


GOOD = {"text": "hi", "score": 0.5}
BAD = {"text": "hi", "score": 7}


class FakeEndpoint:
    """Stands in for client.messages or client.chat.completions."""

    def __init__(self, *replies: Any) -> None:
        self.calls: list[dict[str, Any]] = []
        self._replies = list(replies)

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        reply = self._replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def claude(payload: Any, *, stop: str = "tool_use", tool: str = "return_answer") -> SimpleNamespace:
    blocks = [SimpleNamespace(type="thinking", thinking="")]
    if payload is not None:
        blocks.append(SimpleNamespace(type="tool_use", name=tool, input=payload))
    return SimpleNamespace(stop_reason=stop, content=blocks, usage=SimpleNamespace(input_tokens=100, output_tokens=20))


def gpt(content: str | None, *, finish: str = "stop", usage: bool = True) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[SimpleNamespace(finish_reason=finish, message=SimpleNamespace(content=content))],
        usage=SimpleNamespace(prompt_tokens=100, completion_tokens=20) if usage else None,
    )


def anthropic(*replies: Any, model: str = "claude-sonnet-5-5") -> tuple[AnthropicProvider, FakeEndpoint]:
    endpoint = FakeEndpoint(*replies)
    return AnthropicProvider(model=model, client=SimpleNamespace(messages=endpoint)), endpoint


def openai(*replies: Any) -> tuple[OpenAIProvider, FakeEndpoint]:
    endpoint = FakeEndpoint(*replies)
    client = SimpleNamespace(chat=SimpleNamespace(completions=endpoint))
    return OpenAIProvider(model="local-model", client=client), endpoint


def ask(provider: BaseProvider) -> Answer:
    return provider.structured(system="SYSTEM", user="USER", schema=Answer)


# ---------------------------------------------------------------- anthropic


def test_anthropic_request_shape() -> None:
    provider, endpoint = anthropic(claude(GOOD))
    assert ask(provider) == Answer(text="hi", score=0.5)
    call = endpoint.calls[0]
    assert call["model"] == "claude-sonnet-5-5"
    assert call["messages"] == [{"role": "user", "content": "USER"}]
    assert call["system"].startswith("SYSTEM\n")
    assert "return_answer" in call["system"]
    assert [tool["name"] for tool in call["tools"]] == ["return_answer"]
    assert call["tools"][0]["input_schema"] == Answer.model_json_schema()
    assert call["max_tokens"] >= 4000


def test_anthropic_never_forces_tool_choice() -> None:
    """The default model answers forced tool use with a 400."""
    provider, endpoint = anthropic(claude(GOOD))
    ask(provider)
    assert endpoint.calls[0]["tool_choice"]["type"] == "auto"


def test_anthropic_sends_no_sampling_parameters() -> None:
    provider, endpoint = anthropic(claude(GOOD))
    ask(provider)
    assert not {"temperature", "top_p", "top_k"} & set(endpoint.calls[0])


@pytest.mark.parametrize(("model", "sent"), [("claude-sonnet-5-5", True), ("claude-haiku-4-5", False)])
def test_effort_is_sent_only_where_supported(model: str, sent: bool) -> None:
    provider, endpoint = anthropic(claude(GOOD), model=model)
    ask(provider)
    assert ("output_config" in endpoint.calls[0]) is sent


@pytest.mark.parametrize(
    "first",
    [claude(BAD), claude(None, stop="end_turn"), claude(GOOD, tool="other_tool"), claude(GOOD, stop="max_tokens")],
)
def test_anthropic_retries_once_with_the_error(first: Any) -> None:
    provider, endpoint = anthropic(first, claude(GOOD))
    assert ask(provider).text == "hi"
    retry = endpoint.calls[1]["messages"][0]["content"]
    assert retry.startswith("USER\n\nYour previous output failed validation: ")
    assert provider.last_call is not None
    assert provider.last_call.retries == 1


def test_anthropic_gives_up_after_the_retry() -> None:
    provider, endpoint = anthropic(claude(BAD), claude(BAD))
    with pytest.raises(LLMError, match="failed validation twice"):
        ask(provider)
    assert len(endpoint.calls) == 2


def test_a_refusal_is_an_error_without_retry() -> None:
    provider, endpoint = anthropic(claude(None, stop="refusal"))
    with pytest.raises(LLMError, match="declined"):
        ask(provider)
    assert len(endpoint.calls) == 1


# ---------------------------------------------------------------- openai-compatible


def test_openai_request_shape() -> None:
    provider, endpoint = openai(gpt('{"text": "hi", "score": 0.5}'))
    assert ask(provider) == Answer(text="hi", score=0.5)
    call = endpoint.calls[0]
    assert call["model"] == "local-model"
    assert call["response_format"] == {"type": "json_object"}
    system, user = call["messages"]
    assert system["content"].startswith("SYSTEM\n")
    assert '"score"' in system["content"]
    assert user == {"role": "user", "content": "USER"}


@pytest.mark.parametrize(
    "first",
    [gpt('{"text": "hi", "score": 7}'), gpt("not json"), gpt(None), gpt(""), gpt("{}", finish="length")],
)
def test_openai_retries_once_with_the_error(first: Any) -> None:
    provider, endpoint = openai(first, gpt('{"text": "hi", "score": 0.5}'))
    assert ask(provider).text == "hi"
    assert "failed validation" in endpoint.calls[1]["messages"][1]["content"]


def test_openai_gives_up_after_the_retry() -> None:
    provider, _ = openai(gpt("no"), gpt("still no"))
    with pytest.raises(LLMError, match="failed validation twice"):
        ask(provider)


def test_openai_without_usage_counts_zero_tokens() -> None:
    provider, _ = openai(gpt('{"text": "hi", "score": 0.5}', usage=False))
    ask(provider)
    assert provider.last_call is not None
    assert provider.last_call.input_tokens == 0


# ---------------------------------------------------------------- both


@pytest.mark.parametrize("make", [anthropic, openai])
def test_sdk_failures_become_llm_errors_without_our_retry(make: Any) -> None:
    provider, endpoint = make(ConnectionError("no route"))
    with pytest.raises(LLMError, match="ConnectionError: no route"):
        ask(provider)
    assert len(endpoint.calls) == 1


def test_call_record_adds_up_tokens_across_the_retry() -> None:
    provider, _ = anthropic(claude(BAD), claude(GOOD))
    ask(provider)
    call = provider.last_call
    assert call is not None
    assert (call.provider, call.model, call.input_tokens, call.output_tokens) == (
        "anthropic",
        "claude-sonnet-5-5",
        200,
        40,
    )
    assert call.latency_ms >= 0


def test_call_record_exists_even_after_failure() -> None:
    provider, _ = anthropic(ConnectionError("x"))
    assert provider.last_call is None
    with pytest.raises(LLMError):
        ask(provider)
    assert provider.last_call is not None


@pytest.mark.parametrize(
    ("package", "build"),
    [
        ("anthropic", lambda: AnthropicProvider(model="m", api_key="k")),
        ("openai", lambda: OpenAIProvider(model="m", api_key="k")),
    ],
)
def test_missing_sdk_gives_install_instructions(package: str, build: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    real_import = builtins.__import__

    def without(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == package:
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without)
    with pytest.raises(LLMError, match=f"--extra {package}"):
        build()
