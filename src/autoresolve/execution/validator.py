"""Decides recovery from fresh telemetry only. What the action reported about itself does not count."""

from __future__ import annotations

from autoresolve.endpoint.telemetry import TelemetryCollector
from autoresolve.governance.catalog import ActionSpec
from autoresolve.governance.checks import evaluate
from autoresolve.models import ValidationResult


class Validator:
    def __init__(self, collector: TelemetryCollector) -> None:
        self._collector = collector

    def validate(self, device_id: str, spec: ActionSpec, params: dict[str, str]) -> ValidationResult:
        telemetry = self._collector.collect(device_id)
        checks = [evaluate(check, telemetry, params) for check in spec.success_checks]
        return ValidationResult(
            # No checks means no proof, and an unproven fix is not a recovery.
            recovered=bool(checks) and all(check.passed for check in checks),
            checks=checks,
            telemetry=telemetry.model_dump(mode="json"),
        )
