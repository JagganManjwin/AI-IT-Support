"""The action catalog: the closed world of things automation may ever do.

Parsing is pure so governance stays free of I/O; `config_files` reads the YAML.
"""

from __future__ import annotations

import math
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_PLACEHOLDER = re.compile(r"\{(\w+)\}")
_ORDERING_OPS = {"<", "<=", ">", ">="}


class StrictConfig(BaseModel):
    """Config models reject unknown keys: a typo in a safety setting must fail, not be ignored."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class Check(StrictConfig):
    metric: str = Field(description="May contain {param} placeholders, e.g. service:{service}")
    op: Literal["<", "<=", ">", ">=", "==", "!="]
    value: float | bool | str

    @property
    def placeholders(self) -> set[str]:
        return set(_PLACEHOLDER.findall(self.metric))

    @field_validator("metric")
    @classmethod
    def _placeholders_are_well_formed(cls, metric: str) -> str:
        leftover = _PLACEHOLDER.sub("", metric)
        if "{" in leftover or "}" in leftover:
            raise ValueError(f"malformed placeholder in metric {metric!r}")
        return metric

    @model_validator(mode="after")
    def _ordering_needs_a_finite_number(self) -> Check:
        """`true < 5` and `x < nan` are legal Python, but they would make a safety check meaningless."""
        if self.op in _ORDERING_OPS and not (isinstance(self.value, float) and math.isfinite(self.value)):
            raise ValueError(f"op {self.op!r} needs a finite number, got {self.value!r}")
        return self


class ParamSpec(StrictConfig):
    required: bool = True
    allowed: list[str] | None = Field(default=None, description="If set, the value must be one of these (G-04)")
    protected: list[str] | None = Field(default=None, description="If the value is one of these -> BLOCKED (G-03)")


class ActionSpec(StrictConfig):
    id: str
    title: str
    description: str
    risk: Literal["low", "medium", "high", "prohibited"]
    user_impact: str
    params: dict[str, ParamSpec] = Field(default_factory=dict)
    preconditions: list[Check] = Field(default_factory=list)
    success_checks: list[Check] = Field(default_factory=list)

    def param_problems(self, params: dict[str, str]) -> list[str]:
        """Why these params may not be used (G-04). Also applied by the executor and the endpoint agent."""
        problems = [f"unknown parameter {name!r}" for name in params if name not in self.params]
        for name, spec in self.params.items():
            value = params.get(name)
            if value is None or not value.strip():
                if spec.required or value is not None:
                    problems.append(f"parameter {name!r} is missing or empty")
            elif spec.allowed is not None and value not in spec.allowed:
                problems.append(f"{name}={value!r} is not one of {', '.join(spec.allowed)}")
        return problems

    def protected_targets(self, params: dict[str, str]) -> list[str]:
        """Params that name a protected target (G-03)."""
        return [
            f"{name}={params[name]!r} is protected"
            for name, spec in self.params.items()
            if spec.protected is not None and name in params and _is_protected(params[name], spec.protected)
        ]

    @model_validator(mode="after")
    def _checks_use_required_params(self) -> ActionSpec:
        """A check on an absent param could never resolve, so catch it at load time."""
        required = {name for name, spec in self.params.items() if spec.required}
        for check in (*self.preconditions, *self.success_checks):
            if unknown := check.placeholders - required:
                raise ValueError(f"{self.id}: metric {check.metric!r} uses undeclared params {sorted(unknown)}")
        return self


def _is_protected(value: str, protected: list[str]) -> bool:
    """Compare ignoring case, surrounding space, directory and a missing .exe, so a respelling is still caught."""
    name = re.split(r"[\\/]", value.strip())[-1].casefold().removesuffix(".exe")
    return name in {item.casefold().removesuffix(".exe") for item in protected}


class _CatalogFile(StrictConfig):
    actions: dict[str, dict[str, object]] = Field(min_length=1)


def parse_catalog(raw: object) -> dict[str, ActionSpec]:
    """Turn the parsed actions.yaml into specs keyed by action id."""
    catalog: dict[str, ActionSpec] = {}
    for action_id, body in _CatalogFile.model_validate(raw).actions.items():
        if "id" in body:
            raise ValueError(f"{action_id}: the id is the mapping key and must not be repeated in the body")
        try:
            catalog[action_id] = ActionSpec.model_validate({"id": action_id, **body})
        except ValueError as exc:
            raise ValueError(f"action {action_id!r}: {exc}") from exc
    return catalog
