"""Simulated endpoint state. Inject, reset and jitter arrive in Phase 2."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from autoresolve.models import Device, ProcessInfo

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
