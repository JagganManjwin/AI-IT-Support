"""The endpoint agent: runs allow-listed actions, and nothing else, against a simulated device.

It re-validates everything itself. Even if every upstream control failed, it could not be talked into an
action or parameter that is not in the catalog.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable

from autoresolve.endpoint.simulator import DeviceState, Fleet
from autoresolve.governance.catalog import ActionSpec
from autoresolve.models import ActionResult


class ActionNotAllowed(Exception):
    """The endpoint refuses: unknown or prohibited action, or parameters outside the catalog."""


class ActionFailed(Exception):
    """The action is allowed but did not work on this device."""


Params = dict[str, str]
Handler = Callable[[DeviceState, Params], str]


def _clear_temp_files(state: DeviceState, params: Params) -> str:
    freed = max(0.0, state.temp_cache_gb - 0.5)
    state.temp_cache_gb = min(state.temp_cache_gb, 0.5)
    return f"Freed {freed:.1f} GB from temp and cache"


def _restart_service(state: DeviceState, params: Params) -> str:
    service = params["service"]
    if service not in state.services:
        raise ActionFailed(f"Service {service} is not installed")
    state.services[service] = "running"
    return f"Service {service} restarted"


def _flush_dns(state: DeviceState, params: Params) -> str:
    state.dns_cache_corrupt = False
    return "DNS resolver cache flushed"


def _restart_vpn_client(state: DeviceState, params: Params) -> str:
    state.vpn_tunnel_down = False
    return "VPN client restarted, tunnel up"


def _kill_process(state: DeviceState, params: Params) -> str:
    process = params["process"]
    name = process.casefold()
    before = len(state.processes) + len(state.extra_processes)
    state.processes = [p for p in state.processes if p.name.casefold() != name]
    state.extra_processes = [p for p in state.extra_processes if p.name.casefold() != name]
    if len(state.processes) + len(state.extra_processes) == before:
        raise ActionFailed(f"Process {process} is not running")
    return f"Process {process} terminated"


def _reset_network_stack(state: DeviceState, params: Params) -> str:
    state.packet_loss_pct = 0.2
    state.network_latency_ms = 25.0
    return "Network stack reset"


def _reboot_device(state: DeviceState, params: Params) -> str:
    state.uptime_hours = 0.1
    state.extra_processes = []
    state.dns_cache_corrupt = False
    state.services = dict.fromkeys(state.services, "running")
    return "Device rebooted"


# Prohibited actions have no handler at all, so there is no code that could run them.
HANDLERS: dict[str, Handler] = {
    "clear_temp_files": _clear_temp_files,
    "restart_service": _restart_service,
    "flush_dns": _flush_dns,
    "restart_vpn_client": _restart_vpn_client,
    "kill_process": _kill_process,
    "reset_network_stack": _reset_network_stack,
    "reboot_device": _reboot_device,
}


class EndpointAgent:
    def __init__(self, fleet: Fleet, catalog: dict[str, ActionSpec], *, seed: int = 0, fast: bool = False) -> None:
        self._fleet = fleet
        self._catalog = catalog
        self._fast = fast
        self._rng = random.Random(seed)

    def run(self, device_id: str, action_id: str, params: Params) -> ActionResult:
        handler = self._authorise(action_id, params)
        if not self._fast:
            time.sleep(self._rng.uniform(0.05, 0.15))
        with self._fleet.lock:
            try:
                output, succeeded = handler(self._fleet.get(device_id), params), True
            except ActionFailed as exc:
                output, succeeded = str(exc), False
        return ActionResult(
            action_id=action_id, params=params, status="succeeded" if succeeded else "failed", output=output
        )

    def _authorise(self, action_id: str, params: Params) -> Handler:
        spec = self._catalog.get(action_id)
        handler = HANDLERS.get(action_id)
        if spec is None:
            raise ActionNotAllowed(f"{action_id!r} is not in the action catalog")
        if spec.risk == "prohibited" or handler is None:
            raise ActionNotAllowed(f"{action_id!r} is refused at the endpoint")
        if problems := [*spec.protected_targets(params), *spec.param_problems(params)]:
            raise ActionNotAllowed(f"{action_id!r}: {'; '.join(problems)}")
        return handler
