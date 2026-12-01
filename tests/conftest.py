"""Shared fixtures.

The network guard turns CLAUDE.md rule 5 (tests never touch the network) from a convention into a failure.
"""

from __future__ import annotations

import socket
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from helpers import CONFIG, build_ctx

from autoresolve.config_files import load_config
from autoresolve.governance.engine import GovernanceContext
from autoresolve.services import Services, build_services
from autoresolve.settings import Settings

_CONFIG = load_config(CONFIG)


@pytest.fixture
def make_ctx() -> Callable[..., GovernanceContext]:
    """A context that passes every rule; each test changes one thing."""

    def factory(**overrides: Any) -> GovernanceContext:
        return build_ctx(_CONFIG, **overrides)

    return factory


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """Offline, seeded, fast, on a throwaway database. Built directly, so a developer's .env cannot leak in."""
    return Settings(db_path=tmp_path / "test.db", seed=7, fast=True)


@pytest.fixture
def build(settings: Settings) -> Iterator[Callable[..., Services]]:
    """Build services with parts replaced by name; everything built is closed afterwards."""
    built: list[Services] = []

    def factory(custom: Settings = settings, **overrides: Any) -> Services:
        built.append(build_services(custom, **overrides))
        return built[-1]

    yield factory
    for services in built:
        services.close()


@pytest.fixture
def services(build: Callable[..., Services]) -> Services:
    return build()


LOOPBACK = {"127.0.0.1", "::1", "localhost"}


class NetworkBlockedError(RuntimeError):
    """A test tried to leave the machine."""


def _require_loopback(host: object) -> None:
    name = host.decode() if isinstance(host, bytes) else host
    if name is not None and name not in LOOPBACK:
        raise NetworkBlockedError(f"tests must not use the network (tried to reach {name!r})")


@pytest.fixture(autouse=True)
def block_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail DNS lookups and connections to anything but loopback, which asyncio needs for its self-pipe."""
    real_getaddrinfo = socket.getaddrinfo
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex

    def getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
        _require_loopback(host)
        return real_getaddrinfo(host, *args, **kwargs)

    def connect(self: socket.socket, address: Any) -> None:
        if isinstance(address, tuple):
            _require_loopback(address[0])
        real_connect(self, address)

    def connect_ex(self: socket.socket, address: Any) -> int:
        if isinstance(address, tuple):
            _require_loopback(address[0])
        return real_connect_ex(self, address)

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
