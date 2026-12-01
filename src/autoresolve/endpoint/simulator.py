"""Simulated endpoints: hidden device state, fault injection and seeded noise. No VMs, no real commands."""

from __future__ import annotations

import copy
import random
import threading
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from autoresolve.models import Device, ProcessInfo

if TYPE_CHECKING:
    from autoresolve.endpoint.scenarios import ScenarioSpec

ServiceStatus = Literal["running", "stopped"]

BASELINE_SERVICES: tuple[str, ...] = ("Spooler", "Dnscache", "wuauserv", "BITS", "WSearch", "VpnClient")

_BASELINE_PROCESSES: tuple[tuple[str, float, float], ...] = (
    ("explorer.exe", 1.5, 180),
    ("Teams.exe", 4.0, 820),
    ("chrome.exe", 5.0, 1400),
    ("OUTLOOK.EXE", 2.0, 450),
    ("MsMpEng.exe", 1.5, 260),
    ("svchost.exe", 2.0, 120),
)


def baseline_processes() -> list[ProcessInfo]:
    return [ProcessInfo(name=name, cpu_pct=cpu, mem_mb=mem) for name, cpu, mem in _BASELINE_PROCESSES]


def baseline_services() -> dict[str, ServiceStatus]:
    return dict.fromkeys(BASELINE_SERVICES, "running")


@dataclass
class DeviceState:
    """Ground truth for one device. Agents never see it; they only see telemetry derived from it."""

    device: Device
    # storage (GB)
    disk_total_gb: float = 256.0
    os_gb: float = 64.0
    apps_gb: float = 70.0
    user_data_gb: float = 62.0
    temp_cache_gb: float = 6.0
    # compute
    cpu_base: float = 14.0
    mem_base: float = 48.0
    processes: list[ProcessInfo] = field(default_factory=baseline_processes)
    extra_processes: list[ProcessInfo] = field(default_factory=list)
    # services
    services: dict[str, ServiceStatus] = field(default_factory=baseline_services)
    # network
    dns_cache_corrupt: bool = False
    vpn_tunnel_down: bool = False
    packet_loss_pct: float = 0.2
    network_latency_ms: float = 25.0
    uptime_hours: float = 52.0
    app_crashes_24h: dict[str, int] = field(default_factory=dict)
    active_scenario: str | None = None  # shown only in the scenario lab, never given to agents


@dataclass(frozen=True)
class Jitter:
    """One sample of measurement noise, small enough never to push a healthy device over a threshold."""

    cpu_pct: float
    mem_pct: float
    dns_latency_ms: float
    network_latency_ms: float


class UnknownDevice(KeyError):
    """No such device in the fleet."""


class UnknownScenario(KeyError):
    """No such scenario in the catalog."""


class Fleet:
    """All simulated devices. Callers that read and then change state hold `lock` across both."""

    def __init__(self, devices: list[Device], scenarios: dict[str, ScenarioSpec], seed: int) -> None:
        self.lock = threading.RLock()
        self._scenarios = scenarios
        self._states = {device.id: DeviceState(device) for device in devices}
        # One stream per device: how often one device is sampled must not change another's readings.
        self._rngs = {device.id: random.Random(seed + index) for index, device in enumerate(devices)}

    @property
    def devices(self) -> list[Device]:
        return [state.device for state in self._states.values()]

    def get(self, device_id: str) -> DeviceState:
        try:
            return self._states[device_id]
        except KeyError:
            raise UnknownDevice(device_id) from None

    def snapshot(self, device_id: str) -> DeviceState:
        """A detached copy, for proving that a blocked or rejected action changed nothing."""
        with self.lock:
            return copy.deepcopy(self.get(device_id))

    def tick(self, device_id: str) -> Jitter:
        """The next noise sample. Always draws the same number of values, whatever faults are active."""
        rng = self._rngs[device_id]
        return Jitter(
            cpu_pct=rng.uniform(-4, 4),
            mem_pct=rng.uniform(-3, 3),
            dns_latency_ms=rng.uniform(-3, 3),
            network_latency_ms=rng.uniform(-5, 5),
        )

    def reset(self, device_id: str) -> DeviceState:
        """Back to baseline. The noise stream carries on, as a real device's would."""
        with self.lock:
            self._states[device_id] = DeviceState(self.get(device_id).device)
            return self._states[device_id]

    def inject(self, scenario_id: str, device_id: str | None = None) -> DeviceState:
        """Reset, then apply the faults, so scenarios never stack."""
        spec = self._scenarios.get(scenario_id)
        if spec is None:
            raise UnknownScenario(scenario_id)
        with self.lock:
            state = self.reset(device_id or spec.default_device)
            # Deep copy: the running device must not be able to edit the scenario definition.
            _apply_faults(state, copy.deepcopy(spec.faults))
            state.active_scenario = scenario_id
            return state


def _apply_faults(state: DeviceState, faults: dict[str, Any]) -> None:
    for key, value in faults.items():
        if key == "stopped_services":
            state.services.update(dict.fromkeys(value, "stopped"))
        elif key == "extra_processes":
            replaced = {process.name.casefold() for process in value}
            state.processes = [p for p in state.processes if p.name.casefold() not in replaced]
            state.extra_processes.extend(value)
        else:
            setattr(state, key, value)


class _FleetEntry(Device):
    """Device as written in config. Criticality is mandatory: G-10 must not rest on a forgotten default."""

    model_config = ConfigDict(extra="forbid")

    criticality: Literal["standard", "executive", "critical"]


class _FleetFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    devices: list[_FleetEntry] = Field(min_length=1)


def parse_fleet(raw: object) -> list[Device]:
    """Devices in file order, which fixes each device's jitter seed."""
    devices = [Device(**entry.model_dump()) for entry in _FleetFile.model_validate(raw).devices]
    ids = [device.id for device in devices]
    if duplicates := sorted({i for i in ids if ids.count(i) > 1}):
        raise ValueError(f"duplicate device ids {duplicates}")
    return devices
