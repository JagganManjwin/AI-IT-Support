"""Any OpenAI-compatible endpoint, including Ollama: JSON mode with the schema in the system prompt."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel

from autoresolve.llm.base import TIMEOUT_S, BaseProvider, LLMError, OutputError, RawReply


class OpenAIProvider(BaseProvider):
    name = "openai"

    def __init__(
        self, *, model: str, api_key: str | None = None, base_url: str | None = None, client: Any = None
    ) -> None:
        super().__init__(model)
        self._client = client if client is not None else _default_client(api_key, base_url)

    def _complete(self, system: str, user: str, schema: type[BaseModel], max_tokens: int) -> RawReply:
        contract = json.dumps(schema.model_json_schema())
        response = self._client.chat.completions.create(
            model=self.model,
            max_tokens=max_tokens,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": f"{system}\n\nReply with one JSON object that matches this schema:\n{contract}",
                },
                {"role": "user", "content": user},
            ],
        )
        choice = response.choices[0]
        if choice.finish_reason == "length":
            raise OutputError("the answer was cut off at the token limit; be more concise")
        if not choice.message.content:
            raise OutputError("the answer was empty")
        usage = response.usage
        return RawReply(
            choice.message.content,
            usage.prompt_tokens if usage is not None else None,
            usage.completion_tokens if usage is not None else None,
        )


def _default_client(api_key: str | None, base_url: str | None) -> Any:
    """Imported here so that offline mode needs no SDK installed."""
    try:
        import openai
    except ImportError as exc:
        raise LLMError("the openai package is not installed; run: uv sync --extra dev --extra openai") from exc
    # Self-hosted servers ignore the key, but the SDK insists on one.
    return openai.OpenAI(api_key=api_key or "not-needed", base_url=base_url, timeout=TIMEOUT_S, max_retries=1)
