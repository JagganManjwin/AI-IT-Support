"""Runtime settings from the environment and .env. Secrets come only from here, never from config/*.yaml."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, SecretStr, model_validator

from autoresolve.config_files import ConfigError

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ANTHROPIC_MODEL = "claude-sonnet-5-5"

_FIELD_BY_ENV = {
    "AUTORESOLVE_LLM_PROVIDER": "llm_provider",
    "AUTORESOLVE_LLM_MODEL": "llm_model",
    "AUTORESOLVE_LLM_API_KEY": "llm_api_key",
    "AUTORESOLVE_LLM_BASE_URL": "llm_base_url",
    "AUTORESOLVE_LLM_FALLBACK": "llm_fallback",
    "AUTORESOLVE_ITSM": "itsm",
    "SERVICENOW_INSTANCE": "servicenow_instance",
    "SERVICENOW_USER": "servicenow_user",
    "SERVICENOW_PASSWORD": "servicenow_password",
    "SERVICENOW_ASSIGNMENT_GROUP": "servicenow_assignment_group",
    "SERVICENOW_CLOSE_CODE": "servicenow_close_code",
    "AUTORESOLVE_SEED": "seed",
    "AUTORESOLVE_DB": "db_path",
    "AUTORESOLVE_FAST": "fast",
}


class Settings(BaseModel):
    """Incomplete credentials fail at startup rather than in the middle of an incident."""

    # hide_input_in_errors: validation errors must never echo an API key or password.
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    llm_provider: Literal["offline", "anthropic", "openai"] = "offline"
    llm_model: str | None = None
    llm_api_key: SecretStr | None = None
    llm_base_url: str | None = None
    llm_fallback: Literal["offline"] | None = None

    itsm: Literal["local", "servicenow"] = "local"
    servicenow_instance: str | None = None
    servicenow_user: str | None = None
    servicenow_password: SecretStr | None = None
    servicenow_assignment_group: str = "Service Desk"
    servicenow_close_code: str = "Solution provided"

    seed: int = 7
    db_path: Path = Path("var/autoresolve.db")
    fast: bool = False
    config_dir: Path = PROJECT_ROOT / "config"
    data_dir: Path = PROJECT_ROOT / "data"

    @model_validator(mode="after")
    def _llm_is_complete(self) -> Settings:
        if self.llm_provider == "anthropic" and self.llm_api_key is None:
            raise ValueError("AUTORESOLVE_LLM_API_KEY is required for the anthropic provider")
        if self.llm_provider == "openai":
            if self.llm_model is None:
                raise ValueError("AUTORESOLVE_LLM_MODEL is required for the openai provider")
            # Self-hosted endpoints such as Ollama need no key.
            if self.llm_api_key is None and self.llm_base_url is None:
                raise ValueError("the openai provider needs AUTORESOLVE_LLM_API_KEY or AUTORESOLVE_LLM_BASE_URL")
        return self

    @model_validator(mode="after")
    def _servicenow_is_complete(self) -> Settings:
        if self.itsm != "servicenow":
            return self
        if not (self.servicenow_instance and self.servicenow_user and self.servicenow_password):
            raise ValueError("servicenow needs SERVICENOW_INSTANCE, SERVICENOW_USER and SERVICENOW_PASSWORD")
        if not self.servicenow_instance.startswith("https://"):
            raise ValueError("SERVICENOW_INSTANCE must be https, because it receives basic-auth credentials")
        return self


def _read_dotenv(path: Path) -> dict[str, str]:
    """KEY=VALUE lines only. utf-8-sig because Windows editors often add a byte-order mark."""
    values: dict[str, str] = {}
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), start=1):
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        key, separator, value = text.partition("=")
        if not separator:
            # The line itself may hold a secret, so only its number is reported.
            raise ConfigError(f"{path}: line {number} is not KEY=VALUE")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def load_settings(env: Mapping[str, str] | None = None, dotenv: Path | None = PROJECT_ROOT / ".env") -> Settings:
    """Real environment variables win over .env; an empty value means unset."""
    merged = _read_dotenv(dotenv) if dotenv is not None and dotenv.exists() else {}
    merged.update(os.environ if env is None else env)
    ours = {key: value for key, value in merged.items() if key.startswith("AUTORESOLVE_") or key in _FIELD_BY_ENV}
    if unknown := sorted(set(ours) - set(_FIELD_BY_ENV)):
        raise ConfigError(f"unknown settings {unknown}")
    values = {_FIELD_BY_ENV[key]: value for key, value in ours.items() if value != ""}
    if values.get("llm_provider") == "anthropic":
        values.setdefault("llm_model", DEFAULT_ANTHROPIC_MODEL)
    try:
        return Settings.model_validate(values)
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc
