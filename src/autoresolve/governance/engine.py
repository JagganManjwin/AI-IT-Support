"""Inputs to a governance decision. The engine itself arrives in Phase 4.

Everything a rule may look at is gathered into GovernanceContext first, so evaluation is a pure function.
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
