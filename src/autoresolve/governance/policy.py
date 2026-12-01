"""Policy parameters: what an operator may tune, and what nobody may switch off."""

from __future__ import annotations

from typing import get_args

from pydantic import Field, field_validator, model_validator

from autoresolve.governance.catalog import StrictConfig
from autoresolve.models import Device

RULE_IDS: tuple[str, ...] = tuple(f"G-{n:02d}" for n in range(1, 17))
# Closed world, prohibited actions, protected targets and parameter validation are not negotiable.
NON_DISABLABLE: frozenset[str] = frozenset({"G-01", "G-02", "G-03", "G-04"})

_CRITICALITY_LEVELS = set(get_args(Device.model_fields["criticality"].annotation))


class Policy(StrictConfig):
    """Validated here rather than in the loader, so no way of building a Policy skips the checks."""

    min_confidence_any: float = Field(ge=0, le=1)
    min_confidence_auto: float = Field(ge=0, le=1)
    min_historical_success_rate: float = Field(ge=0, le=1)
    min_historical_sample: int = Field(ge=1)
    max_auto_actions_per_device_24h: int = Field(ge=0)
    approval_required_for: list[str]
    change_freeze_enabled: bool
    change_freeze_reason: str = ""
    disabled_rules: list[str] = Field(default_factory=list)

    @field_validator("approval_required_for")
    @classmethod
    def _criticality_levels_exist(cls, levels: list[str]) -> list[str]:
        """A misspelt level would silently switch G-10 off for those devices."""
        if unknown := set(levels) - _CRITICALITY_LEVELS:
            raise ValueError(f"unknown criticality levels {sorted(unknown)}; known: {sorted(_CRITICALITY_LEVELS)}")
        return levels

    @field_validator("disabled_rules")
    @classmethod
    def _rules_may_be_disabled(cls, rule_ids: list[str]) -> list[str]:
        if forbidden := set(rule_ids) & NON_DISABLABLE:
            raise ValueError(f"rules {sorted(forbidden)} cannot be disabled")
        if unknown := set(rule_ids) - set(RULE_IDS):
            raise ValueError(f"unknown rule ids {sorted(unknown)}")
        return rule_ids

    @model_validator(mode="after")
    def _confidence_bands_are_ordered(self) -> Policy:
        """G-11 covers [any, auto); an inverted band would leave low confidence uncovered."""
        if self.min_confidence_any > self.min_confidence_auto:
            raise ValueError("min_confidence_any must not exceed min_confidence_auto")
        return self


class _Thresholds(StrictConfig):
    min_confidence_any: float
    min_confidence_auto: float
    min_historical_success_rate: float
    min_historical_sample: int
    max_auto_actions_per_device_24h: int


class _DeviceCriticality(StrictConfig):
    approval_required_for: list[str]


class _ChangeFreeze(StrictConfig):
    enabled: bool
    reason: str = ""


class _PolicyFile(StrictConfig):
    """The nested operator-facing layout of policies.yaml; Policy is the flat form the rules read."""

    thresholds: _Thresholds
    device_criticality: _DeviceCriticality
    change_freeze: _ChangeFreeze
    disabled_rules: list[str] = Field(default_factory=list)


def parse_policy(raw: object) -> Policy:
    file = _PolicyFile.model_validate(raw)
    return Policy(
        **file.thresholds.model_dump(),
        approval_required_for=file.device_criticality.approval_required_for,
        change_freeze_enabled=file.change_freeze.enabled,
        change_freeze_reason=file.change_freeze.reason,
        disabled_rules=file.disabled_rules,
    )
