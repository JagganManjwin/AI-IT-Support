"""Inputs to a governance decision.

Everything a rule may look at is gathered here first, so evaluation is a pure function. These types are exported
from `engine`, as DATA_MODEL.md documents; they live apart only so that rules and engine do not import each other.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from autoresolve.governance.catalog import ActionSpec
from autoresolve.governance.policy import Policy
from autoresolve.models import Device, Diagnosis, TelemetrySnapshot


class DeviceHistory(BaseModel):
    auto_actions_24h: int = Field(description="SAFE-verdict executions on this device in the last 24 h")
    failed_actions_24h: list[str] = Field(
        description="Action ids whose validation failed on this device in the last 24 h"
    )


class GovernanceContext(BaseModel):
    diagnosis: Diagnosis
    device: Device
    telemetry: TelemetrySnapshot
    catalog: dict[str, ActionSpec]
    policy: Policy
    historical_success: tuple[float, int] | None = Field(
        description="(rate, sample size) for the proposed action and category"
    )
    device_history: DeviceHistory
    now: datetime = Field(description="Decision time, passed in so the engine never reads a clock")
