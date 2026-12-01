"""Phase 0: the scaffold is importable, documented commands exist, and tests really are offline."""

from __future__ import annotations

import re
import socket
from importlib.metadata import version

import pytest
from helpers import fenced_blocks, read

import autoresolve


def test_installed_version_matches_package() -> None:
    assert version("autoresolve") == autoresolve.__version__


def test_makefile_defines_every_documented_command() -> None:
    documented = set(re.findall(r"^make (\w+)", fenced_blocks("CLAUDE.md", "bash")[0], re.MULTILINE))
    makefile = read("Makefile")
    defined = set(re.findall(r"^([\w-]+):", makefile, re.MULTILINE))
    assert documented
    assert documented <= defined


def test_env_example_matches_integrations_doc() -> None:
    example = read(".env.example")
    assert example.strip() == fenced_blocks("docs/INTEGRATIONS.md", "dotenv")[0].strip()


@pytest.mark.parametrize("host", ["example.com", "93.184.215.14"])
def test_network_is_blocked(host: str) -> None:
    with pytest.raises(RuntimeError, match="must not use the network"):
        socket.create_connection((host, 443), timeout=1)


def test_raw_socket_connect_is_blocked() -> None:
    with socket.socket() as sock, pytest.raises(RuntimeError, match="must not use the network"):
        sock.connect(("93.184.215.14", 443))
