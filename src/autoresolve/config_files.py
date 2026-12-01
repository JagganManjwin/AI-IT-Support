"""Reads config/*.yaml. All config file access lives here so that governance/ performs no I/O."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

import yaml

from autoresolve.endpoint.scenarios import ScenarioSpec, parse_scenarios
from autoresolve.endpoint.simulator import parse_fleet
from autoresolve.governance.catalog import ActionSpec, parse_catalog
from autoresolve.governance.policy import Policy, parse_policy
from autoresolve.models import Device

T = TypeVar("T")


class ConfigError(ValueError):
    """Configuration is missing or invalid. The message names the file or setting at fault."""


class _UniqueKeyLoader(yaml.SafeLoader):
    """YAML keeps the last duplicate key silently; a second `kill_process` could quietly lower its risk."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        seen: set[str] = set()
        for key_node, _ in node.value:
            # Compare the written form: config keys are all plain strings.
            key = str(key_node.value)
            if key in seen:
                raise yaml.constructor.ConstructorError(None, None, f"duplicate key {key!r}", key_node.start_mark)
            seen.add(key)
        return super().construct_mapping(node, deep)


def _load(path: Path, parse: Callable[[object], T]) -> T:
    try:
        raw = yaml.load(path.read_text(encoding="utf-8"), Loader=_UniqueKeyLoader)
        return parse(raw)
    except (OSError, yaml.YAMLError, ValueError) as exc:
        raise ConfigError(f"{path}: {exc}") from exc


def load_catalog(path: Path) -> dict[str, ActionSpec]:
    return _load(path, parse_catalog)


def load_policy(path: Path) -> Policy:
    return _load(path, parse_policy)


def load_fleet(path: Path) -> list[Device]:
    return _load(path, parse_fleet)


def load_scenarios(path: Path, *, catalog: dict[str, ActionSpec], device_ids: set[str]) -> dict[str, ScenarioSpec]:
    return _load(path, lambda raw: parse_scenarios(raw, catalog=catalog, device_ids=device_ids))


@dataclass(frozen=True)
class AppConfig:
    catalog: dict[str, ActionSpec]
    policy: Policy
    fleet: list[Device]
    scenarios: dict[str, ScenarioSpec]


def load_config(config_dir: Path) -> AppConfig:
    """Load everything together, because scenarios are only valid against the catalog and fleet."""
    catalog = load_catalog(config_dir / "actions.yaml")
    fleet = load_fleet(config_dir / "fleet.yaml")
    return AppConfig(
        catalog=catalog,
        policy=load_policy(config_dir / "policies.yaml"),
        fleet=fleet,
        scenarios=load_scenarios(config_dir / "scenarios.yaml", catalog=catalog, device_ids={d.id for d in fleet}),
    )
