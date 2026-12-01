"""Phase 0: the scaffold is importable, documented commands exist, and tests really are offline."""

from __future__ import annotations

import re
import socket
from importlib.metadata import version
from pathlib import Path

import pytest

import autoresolve

ROOT = Path(__file__).resolve().parents[2]


def fenced_block(doc: str, language: str) -> str:
    """The first fenced block of a language, so tests check files against the docs rather than a copy."""
    text = (ROOT / doc).read_text(encoding="utf-8")
    match = re.search(rf"```{language}\n(.*?)```", text, re.DOTALL)
    assert match, f"no {language} block in {doc}"
    return match.group(1)


def test_installed_version_matches_package() -> None:
    assert version("autoresolve") == autoresolve.__version__


def test_makefile_defines_every_documented_command() -> None:
    documented = set(re.findall(r"^make (\w+)", fenced_block("CLAUDE.md", "bash"), re.MULTILINE))
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    defined = set(re.findall(r"^([\w-]+):", makefile, re.MULTILINE))
    assert documented
    assert documented <= defined


def test_env_example_matches_integrations_doc() -> None:
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert example.strip() == fenced_block("docs/INTEGRATIONS.md", "dotenv").strip()


@pytest.mark.parametrize("host", ["example.com", "93.184.215.14"])
def test_network_is_blocked(host: str) -> None:
    with pytest.raises(RuntimeError, match="must not use the network"):
        socket.create_connection((host, 443), timeout=1)


def test_raw_socket_connect_is_blocked() -> None:
    with socket.socket() as sock, pytest.raises(RuntimeError, match="must not use the network"):
        sock.connect(("93.184.215.14", 443))
