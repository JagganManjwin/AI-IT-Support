"""Settings: defaults, precedence, completeness and secrecy."""

from __future__ import annotations

import re
import traceback
from pathlib import Path

import pytest
from helpers import ROOT, read

from autoresolve.config_files import ConfigError
from autoresolve.settings import _FIELD_BY_ENV, DEFAULT_ANTHROPIC_MODEL, load_settings

SERVICENOW = {
    "AUTORESOLVE_ITSM": "servicenow",
    "SERVICENOW_INSTANCE": "https://dev00000.service-now.com",
    "SERVICENOW_USER": "integration",
    "SERVICENOW_PASSWORD": "not-a-real-password",
}


def load(env: dict[str, str] | None = None, dotenv: Path | None = None):  # type: ignore[no-untyped-def]
    return load_settings(env=env or {}, dotenv=dotenv)


def test_defaults_are_offline_and_local() -> None:
    settings = load()
    assert (settings.llm_provider, settings.itsm, settings.seed, settings.fast) == ("offline", "local", 7, False)
    assert settings.config_dir == ROOT / "config"


def test_env_example_gives_the_defaults() -> None:
    """Copying .env.example to .env must change nothing."""
    assert load(dotenv=ROOT / ".env.example") == load()


def test_every_documented_variable_is_supported() -> None:
    documented = set(re.findall(r"^([A-Z_]+)=", read(".env.example"), re.MULTILINE))
    assert documented == set(_FIELD_BY_ENV)


def test_environment_wins_over_dotenv(tmp_path: Path) -> None:
    dotenv = tmp_path / ".env"
    dotenv.write_text("AUTORESOLVE_SEED=1\nAUTORESOLVE_FAST=1\n", encoding="utf-8")
    settings = load({"AUTORESOLVE_SEED": "2"}, dotenv)
    assert (settings.seed, settings.fast) == (2, True)


def test_dotenv_handles_bom_comments_quotes_and_equals(tmp_path: Path) -> None:
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "# comment\n\nAUTORESOLVE_LLM_PROVIDER=openai\nAUTORESOLVE_LLM_MODEL='m'\nAUTORESOLVE_LLM_API_KEY=a=b==\n",
        encoding="utf-8-sig",
    )
    settings = load(dotenv=dotenv)
    assert settings.llm_model == "m"
    assert settings.llm_api_key.get_secret_value() == "a=b=="


def test_missing_dotenv_is_fine(tmp_path: Path) -> None:
    assert load(dotenv=tmp_path / "absent") == load()


def test_malformed_dotenv_line_is_reported_by_number_only(tmp_path: Path) -> None:
    dotenv = tmp_path / ".env"
    dotenv.write_text("AUTORESOLVE_SEED=1\nleaked-secret\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="line 2") as caught:
        load(dotenv=dotenv)
    assert "leaked-secret" not in str(caught.value)


def test_unknown_variable_is_rejected() -> None:
    with pytest.raises(ConfigError, match="AUTORESOLVE_LLM_FALBACK"):
        load({"AUTORESOLVE_LLM_FALBACK": "offline"})


def test_unrelated_environment_is_ignored() -> None:
    assert load({"PATH": "/bin", "SERVICENOW_OTHER": "x"}) == load()


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({"AUTORESOLVE_LLM_PROVIDER": "magic"}, "llm_provider"),
        ({"AUTORESOLVE_SEED": "seven"}, "seed"),
        ({"AUTORESOLVE_LLM_FALLBACK": "anthropic"}, "llm_fallback"),
        ({"AUTORESOLVE_LLM_PROVIDER": "anthropic"}, "AUTORESOLVE_LLM_API_KEY"),
        ({"AUTORESOLVE_LLM_PROVIDER": "openai", "AUTORESOLVE_LLM_API_KEY": "k"}, "AUTORESOLVE_LLM_MODEL"),
        ({"AUTORESOLVE_LLM_PROVIDER": "openai", "AUTORESOLVE_LLM_MODEL": "m"}, "AUTORESOLVE_LLM_BASE_URL"),
        ({"AUTORESOLVE_ITSM": "servicenow"}, "SERVICENOW_PASSWORD"),
        ({**SERVICENOW, "SERVICENOW_PASSWORD": ""}, "SERVICENOW_PASSWORD"),
        ({**SERVICENOW, "SERVICENOW_INSTANCE": "http://dev00000.service-now.com"}, "https"),
    ],
)
def test_incomplete_or_invalid_settings_fail_at_startup(env: dict[str, str], message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        load(env)


def test_complete_providers_load() -> None:
    anthropic = {"AUTORESOLVE_LLM_PROVIDER": "anthropic", "AUTORESOLVE_LLM_API_KEY": "k"}
    assert load(anthropic).llm_model == DEFAULT_ANTHROPIC_MODEL
    assert load({**anthropic, "AUTORESOLVE_LLM_MODEL": "m"}).llm_model == "m"
    ollama = {
        "AUTORESOLVE_LLM_PROVIDER": "openai",
        "AUTORESOLVE_LLM_MODEL": "m",
        "AUTORESOLVE_LLM_BASE_URL": "http://localhost:11434/v1",
    }
    assert load(ollama).llm_api_key is None
    assert load(SERVICENOW).itsm == "servicenow"


@pytest.mark.parametrize("mistake", [{"AUTORESOLVE_SEED": "x"}, {"SERVICENOW_INSTANCE": "http://insecure"}])
def test_secrets_never_appear_in_repr_or_errors(mistake: dict[str, str]) -> None:
    """One mistake per validation stage: field parsing, then the cross-field checks."""
    secret = "sk-very-secret"
    env = {**SERVICENOW, "SERVICENOW_PASSWORD": secret, "AUTORESOLVE_LLM_API_KEY": secret}
    assert secret not in repr(load(env))
    with pytest.raises(ConfigError) as caught:
        load({**env, **mistake})
    assert secret not in "".join(traceback.format_exception(caught.value))
