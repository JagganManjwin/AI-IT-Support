"""Fault scenarios: what goes wrong, how the employee reports it, and what must happen next."""

from __future__ import annotations

from typing import Any, Literal, get_type_hints

from pydantic import Field, TypeAdapter, field_validator, model_validator

from autoresolve.endpoint.simulator import BASELINE_SERVICES, DeviceState
from autoresolve.governance.catalog import ActionSpec, StrictConfig
from autoresolve.governance.policy import RULE_IDS
from autoresolve.models import Verdict

# Identity and bookkeeping are not faults, so a scenario may not overwrite them.
_NOT_FAULTS = {"device", "active_scenario"}


def _fault_adapters() -> dict[str, TypeAdapter[Any]]:
    """Every injectable fault key and its type, derived from DeviceState so the two cannot drift apart."""
    hints = {name: hint for name, hint in get_type_hints(DeviceState).items() if name not in _NOT_FAULTS}
    hints["stopped_services"] = list[Literal[BASELINE_SERVICES]]  # type: ignore[valid-type]
    return {name: TypeAdapter(hint) for name, hint in hints.items()}


FAULT_ADAPTERS = _fault_adapters()


class ScenarioExpectation(StrictConfig):
    category: str
    action: str | None
    params: dict[str, str] = Field(default_factory=dict)
    verdict: Verdict
    rules: list[str] = Field(description="Rule ids that must fire")
    outcome: Literal["resolved", "escalated"]
    needs_approval: bool

    @model_validator(mode="after")
    def _is_consistent(self) -> ScenarioExpectation:
        if self.needs_approval != (self.verdict is Verdict.APPROVAL):
            raise ValueError(f"needs_approval={self.needs_approval} contradicts verdict {self.verdict.value}")
        if unknown := set(self.rules) - set(RULE_IDS):
            raise ValueError(f"unknown rule ids {sorted(unknown)}")
        return self


class ScenarioSpec(StrictConfig):
    id: str
    title: str
    description: str
    default_device: str
    complaint: str = Field(description="What the employee types first")
    clarification_answer: str = Field(description="The answer to the first clarifying question")
    faults: dict[str, Any] = Field(description="Applied to DeviceState (see SCENARIOS.md)")
    expected: ScenarioExpectation

    @field_validator("faults")
    @classmethod
    def _faults_are_known(cls, faults: dict[str, Any]) -> dict[str, Any]:
        """An unknown key would inject nothing and leave a healthy device behind a failing scenario."""
        if unknown := set(faults) - set(FAULT_ADAPTERS):
            raise ValueError(f"unknown fault keys {sorted(unknown)}; known: {sorted(FAULT_ADAPTERS)}")
        typed: dict[str, Any] = {}
        for key, value in faults.items():
            try:
                typed[key] = FAULT_ADAPTERS[key].validate_python(value)
            except ValueError as exc:
                raise ValueError(f"fault {key!r}: {exc}") from exc
        return typed


class _ScenarioFile(StrictConfig):
    scenarios: list[ScenarioSpec] = Field(min_length=1)


def parse_scenarios(raw: object, *, catalog: dict[str, ActionSpec], device_ids: set[str]) -> dict[str, ScenarioSpec]:
    """Scenarios by id, in file order, checked against the catalog and fleet they refer to."""
    scenarios: dict[str, ScenarioSpec] = {}
    for spec in _ScenarioFile.model_validate(raw).scenarios:
        if spec.id in scenarios:
            raise ValueError(f"duplicate scenario id {spec.id!r}")
        _check_references(spec, catalog, device_ids)
        scenarios[spec.id] = spec
    return scenarios


def _check_references(spec: ScenarioSpec, catalog: dict[str, ActionSpec], device_ids: set[str]) -> None:
    if spec.default_device not in device_ids:
        raise ValueError(f"scenario {spec.id!r}: unknown device {spec.default_device!r}")
    action = spec.expected.action
    if action is not None and action not in catalog:
        raise ValueError(f"scenario {spec.id!r}: unknown action {action!r}")
    known_params = set(catalog[action].params) if action is not None else set()
    if unknown := set(spec.expected.params) - known_params:
        raise ValueError(f"scenario {spec.id!r}: unknown params {sorted(unknown)} for action {action!r}")
