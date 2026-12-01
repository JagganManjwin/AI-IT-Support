"""Derives what monitoring would see from a device's hidden state (SCENARIOS.md section 1)."""

from __future__ import annotations

from typing import Protocol

from autoresolve.endpoint.simulator import DeviceState, Fleet, Jitter
from autoresolve.models import TelemetrySnapshot

_CORRUPT_DNS_LATENCY_MS = 2000.0
_MB_PER_MEM_PCT = 160  # a 16 GB device


class TelemetrySink(Protocol):
    def save(self, snapshot: TelemetrySnapshot) -> None: ...


def derive(state: DeviceState, jitter: Jitter) -> TelemetrySnapshot:
    free_gb = state.disk_total_gb - state.os_gb - state.apps_gb - state.user_data_gb - state.temp_cache_gb
    extra_cpu = sum(p.cpu_pct for p in state.extra_processes)
    extra_mem_pct = sum(p.mem_mb for p in state.extra_processes) / _MB_PER_MEM_PCT
    dns_latency = _CORRUPT_DNS_LATENCY_MS if state.dns_cache_corrupt else 18 + jitter.dns_latency_ms
    processes = sorted([*state.processes, *state.extra_processes], key=lambda p: p.cpu_pct, reverse=True)
    return TelemetrySnapshot(
        device_id=state.device.id,
        cpu_pct=round(min(99.0, state.cpu_base + jitter.cpu_pct + extra_cpu), 1),
        mem_pct=round(min(97.0, state.mem_base + jitter.mem_pct + extra_mem_pct), 1),
        disk_total_gb=state.disk_total_gb,
        disk_free_gb=round(free_gb, 1),
        disk_free_pct=round(free_gb / state.disk_total_gb * 100, 1),
        temp_cache_gb=round(state.temp_cache_gb, 1),
        top_processes=[p.model_copy() for p in processes],
        services=dict(state.services),
        dns_ok=not state.dns_cache_corrupt,
        dns_latency_ms=round(dns_latency, 1),
        network_latency_ms=round(state.network_latency_ms + jitter.network_latency_ms, 1),
        packet_loss_pct=state.packet_loss_pct,
        vpn_connected=not state.vpn_tunnel_down,
        uptime_hours=state.uptime_hours,
        app_crashes_24h=dict(state.app_crashes_24h),
    )


class TelemetryCollector:
    """The only path from a device to the rest of the system."""

    def __init__(self, fleet: Fleet, sink: TelemetrySink | None = None) -> None:
        self._fleet = fleet
        self._sink = sink

    def collect(self, device_id: str) -> TelemetrySnapshot:
        with self._fleet.lock:
            snapshot = derive(self._fleet.get(device_id), self._fleet.tick(device_id))
        if self._sink is not None:
            self._sink.save(snapshot)
        return snapshot
