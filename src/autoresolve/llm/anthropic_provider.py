"""Anthropic Messages API: structured output through a single tool.

INTEGRATIONS.md asks for a forced tool_choice. Current models, including the documented default
claude-sonnet-5-5, reject that with a 400, so the tool is offered with `auto` and the prompt names it. An answer
without the tool call counts as invalid output and gets the usual single retry.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from autoresolve.llm.base import TIMEOUT_S, BaseProvider, LLMError, OutputError, RawReply

# Models that accept output_config.effort. Diagnosis is a short, well-specified task, so low effort is enough.
_EFFORT_MODELS = ("claude-sonnet-5", "claude-opus-5", "claude-fable-5", "claude-haiku-5")


class AnthropicProvider(BaseProvider):
    name = "anthropic"

    def __init__(self, *, model: str, api_key: str | None = None, client: Any = None) -> None:
        super().__init__(model)
        self._client = client if client is not None else _default_client(api_key)

    def _complete(self, system: str, user: str, schema: type[BaseModel], max_tokens: int) -> RawReply:
        tool = f"return_{schema.__name__.lower()}"
        options: dict[str, Any] = {}
        if self.model.startswith(_EFFORT_MODELS):
            options["output_config"] = {"effort": "low"}
        response = self._client.messages.create(
            model=self.model,
            max_tokens=max_tokens,
            system=f"{system}\n\nAlways answer by calling the {tool} tool exactly once.",
            messages=[{"role": "user", "content": user}],
            tools=[
                {
                    "name": tool,
                    "description": f"Return the {schema.__name__}.",
                    "input_schema": schema.model_json_schema(),
                }
            ],
            tool_choice={"type": "auto", "disable_parallel_tool_use": True},
            **options,
        )
        if response.stop_reason == "refusal":
            raise LLMError("the model declined to answer")
        if response.stop_reason == "max_tokens":
            raise OutputError("the answer was cut off at the token limit; be more concise")
        for block in response.content:
            if block.type == "tool_use" and block.name == tool:
                return RawReply(block.input, response.usage.input_tokens, response.usage.output_tokens)
        raise OutputError(f"the {tool} tool was not called")


def _default_client(api_key: str | None) -> Any:
    """Imported here so that offline mode needs no SDK installed."""
    try:
        import anthropic
    except ImportError as exc:
        raise LLMError("the anthropic package is not installed; run: uv sync --extra dev --extra anthropic") from exc
    return anthropic.Anthropic(api_key=api_key, timeout=TIMEOUT_S, max_retries=1)
