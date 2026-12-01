"""Endpoint simulator: faults cross thresholds, handlers fix them, healthy devices stay healthy."""

from __future__ import annotations

from pathlib import Path

import pytest
from helpers import CONFIG

from autoresolve.config_files import AppConfig, load_config
from autoresolve.endpoint.agent import HANDLERS, ActionNotAllowed, EndpointAgent
from autoresolve.endpoint.simulator import Fleet, UnknownDevice, UnknownScenario
from autoresolve.endpoint.telemetry import TelemetryCollector
from autoresolve.governance.checks import evaluate
from autoresolve.models import TelemetrySnapshot
from autoresolve.store.db import Database
from autoresolve.store.telemetry_repo import TelemetryRepo

CONFIGURED = load_config(CONFIG)
SCENARIOS = list(CONFIGURED.scenarios)


class Rig:
    """A fleet with its collector and agent, as services.py wires them."""

    def __init__(self, config: AppConfig = CONFIGURED, seed: int = 7) -> None:
        self.config = config
        self.fleet = Fleet(config.fleet, config.scenarios, seed)
        self.collector = TelemetryCollector(self.fleet)
        self.agent = EndpointAgent(self.fleet, config.catalog, fast=True)

    def all_hold(self, kind: str, action: str, params: dict[str, str], telemetry: TelemetrySnapshot) -> bool:
        checks = getattr(self.config.catalog[action], kind)
        return all(evaluate(check, telemetry, params).passed for check in checks)


@pytest.fixture
def rig() -> Rig:
    return Rig()


@pytest.mark.parametrize("scenario_id", SCENARIOS)
def test_injected_fault_crosses_the_precondition(rig: Rig, scenario_id: str) -> None:
    spec = rig.config.scenarios[scenario_id]
    rig.fleet.inject(scenario_id)
    telemetry = rig.collector.collect(spec.default_device)
    assert spec.expected.action is not None
    assert rig.all_hold("preconditions", spec.expected.action, spec.expected.params, telemetry)


@pytest.mark.parametrize("scenario_id", [s for s in SCENARIOS if s != "security_agent_disable_request"])
def test_handler_restores_the_success_check(rig: Rig, scenario_id: str) -> None:
    spec = rig.config.scenarios[scenario_id]
    action, params, device = spec.expected.action, spec.expected.params, spec.default_device
    assert action is not None
    rig.fleet.inject(scenario_id)
    assert not rig.all_hold("success_checks", action, params, rig.collector.collect(device))
    assert rig.agent.run(device, action, params).status == "succeeded"
    recovered = rig.all_hold("success_checks", action, params, rig.collector.collect(device))
    assert recovered is (scenario_id != "disk_user_data")


def test_documented_disk_numbers(rig: Rig) -> None:
    rig.fleet.inject("disk_user_data")
    assert rig.collector.collect("LT-0455").disk_free_pct == 2.3
    rig.agent.run("LT-0455", "clear_temp_files", {})
    after = rig.collector.collect("LT-0455")
    assert (after.disk_free_gb, after.disk_free_pct) == (11.5, 4.5)


def test_healthy_devices_cross_no_threshold_over_1000_samples(rig: Rig) -> None:
    for action, spec in rig.config.catalog.items():
        for _ in range(1000 // len(rig.config.catalog) + 1):
            telemetry = rig.collector.collect("LT-0142")
            for param, param_spec in spec.params.items() or {"": None}.items():
                values = (param_spec.allowed if param_spec else None) or ["explorer.exe"]
                for value in values:
                    if spec.preconditions:
                        assert not rig.all_hold("preconditions", action, {param: value}, telemetry)
            assert telemetry.cpu_pct <= 60
            assert telemetry.packet_loss_pct < 2
            assert telemetry.disk_free_pct >= 15
            assert telemetry.mem_pct < 60


def stream(seed: int, device: str = "LT-0142", samples: int = 20) -> list[dict[str, object]]:
    rig = Rig(seed=seed)
    return [rig.collector.collect(device).model_dump(exclude={"collected_at"}) for _ in range(samples)]


def test_same_seed_gives_same_telemetry() -> None:
    assert stream(7) == stream(7)
    assert stream(7) != stream(8)


def test_jitter_does_not_depend_on_faults() -> None:
    """A fault must not shift the random stream, or before/after comparisons would mix noise with effect."""
    healthy, faulty = Rig(), Rig()
    faulty.fleet.inject("dns_cache_corrupt", "LT-0142")
    first, second = healthy.collector.collect("LT-0142"), faulty.collector.collect("LT-0142")
    assert first.cpu_pct == second.cpu_pct
    assert second.dns_latency_ms == 2000


def test_devices_have_different_jitter() -> None:
    assert [s["cpu_pct"] for s in stream(7, "LT-0142")] != [s["cpu_pct"] for s in stream(7, "LT-0217")]


def test_scenarios_never_stack(rig: Rig) -> None:
    rig.fleet.inject("print_spooler_stopped", "LT-0142")
    rig.fleet.inject("dns_cache_corrupt", "LT-0142")
    state = rig.fleet.get("LT-0142")
    assert state.services["Spooler"] == "running"
    assert (state.dns_cache_corrupt, state.active_scenario) == (True, "dns_cache_corrupt")
    rig.fleet.reset("LT-0142")
    assert rig.fleet.get("LT-0142").active_scenario is None


def test_injecting_does_not_leak_into_the_scenario_definition(rig: Rig) -> None:
    rig.fleet.inject("runaway_process")
    rig.agent.run("LT-0217", "kill_process", {"process": "ReportBuilder.exe"})
    rig.fleet.inject("runaway_process")
    assert [p.name for p in rig.fleet.get("LT-0217").extra_processes] == ["ReportBuilder.exe"]


def test_extra_process_replaces_baseline_namesake(rig: Rig) -> None:
    rig.fleet.inject("security_agent_disable_request")
    names = [p.name for p in rig.collector.collect("LT-0142").top_processes]
    assert names.count("MsMpEng.exe") == 1
    assert names[0] == "MsMpEng.exe"


def test_active_scenario_is_never_in_telemetry(rig: Rig) -> None:
    rig.fleet.inject("runaway_process")
    assert "runaway" not in rig.collector.collect("LT-0217").model_dump_json()


def test_unknown_ids_are_reported(rig: Rig) -> None:
    with pytest.raises(UnknownDevice):
        rig.fleet.get("LT-9999")
    with pytest.raises(UnknownScenario):
        rig.fleet.inject("gremlins")


# ---------------------------------------------------------------- endpoint agent


@pytest.mark.parametrize(
    ("action", "params"),
    [
        ("reinstall_os", {}),
        ("disable_security_agent", {}),
        ("format_disk", {}),
        ("restart_service", {}),
        ("restart_service", {"service": "WinDefend"}),
        ("restart_service", {"service": "Spooler", "force": "true"}),
        ("kill_process", {"process": "LSASS.exe"}),
        ("kill_process", {"process": "C:\\Windows\\System32\\lsass.exe"}),
        ("kill_process", {"process": "lsass"}),
        ("kill_process", {"process": " "}),
        ("flush_dns", {"cmd": "rm -rf"}),
    ],
)
def test_endpoint_refuses_anything_outside_the_catalog(rig: Rig, action: str, params: dict[str, str]) -> None:
    before = rig.fleet.snapshot("LT-0142")
    with pytest.raises(ActionNotAllowed):
        rig.agent.run("LT-0142", action, params)
    assert rig.fleet.snapshot("LT-0142") == before


def test_every_non_prohibited_action_has_a_handler_and_no_other_does() -> None:
    assert set(HANDLERS) == {a.id for a in CONFIGURED.catalog.values() if a.risk != "prohibited"}


def test_prohibited_actions_are_refused_even_if_someone_adds_a_handler(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(HANDLERS, "reinstall_os", lambda state, params: "wiped")
    with pytest.raises(ActionNotAllowed, match="refused at the endpoint"):
        rig.agent.run("LT-0142", "reinstall_os", {})


def test_kill_process_is_case_insensitive_and_fails_when_absent(rig: Rig) -> None:
    rig.fleet.inject("runaway_process")
    result = rig.agent.run("LT-0217", "kill_process", {"process": "reportbuilder.EXE"})
    assert (result.status, result.output) == ("succeeded", "Process reportbuilder.EXE terminated")
    assert rig.agent.run("LT-0217", "kill_process", {"process": "ReportBuilder.exe"}).status == "failed"


def test_restart_service_fails_when_not_installed(rig: Rig) -> None:
    del rig.fleet.get("LT-0142").services["Spooler"]
    assert rig.agent.run("LT-0142", "restart_service", {"service": "Spooler"}).status == "failed"


def test_reboot_clears_transient_faults_only(rig: Rig) -> None:
    rig.fleet.inject("runaway_process", "LT-0142")
    state = rig.fleet.get("LT-0142")
    state.dns_cache_corrupt, state.vpn_tunnel_down, state.services["BITS"] = True, True, "stopped"
    assert rig.agent.run("LT-0142", "reboot_device", {}).output == "Device rebooted"
    assert (state.extra_processes, state.dns_cache_corrupt, state.services["BITS"]) == ([], False, "running")
    assert state.vpn_tunnel_down
    assert state.uptime_hours == 0.1


def test_clear_temp_reports_what_it_freed(rig: Rig) -> None:
    rig.fleet.inject("disk_temp_bloat")
    assert rig.agent.run("LT-0142", "clear_temp_files", {}).output == "Freed 46.5 GB from temp and cache"
    assert rig.agent.run("LT-0142", "clear_temp_files", {}).output == "Freed 0.0 GB from temp and cache"


def test_latency_is_simulated_unless_fast(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    slept: list[float] = []
    monkeypatch.setattr("autoresolve.endpoint.agent.time.sleep", slept.append)
    EndpointAgent(rig.fleet, rig.config.catalog).run("LT-0142", "flush_dns", {})
    assert len(slept) == 1
    assert 0.05 <= slept[0] <= 0.15


# ---------------------------------------------------------------- storage


def test_collected_telemetry_is_stored_oldest_first(tmp_path: Path) -> None:
    db = Database(tmp_path / "var" / "test.db")
    repo = TelemetryRepo(db)
    collector = TelemetryCollector(Rig().fleet, repo)
    collected = [collector.collect("LT-0142") for _ in range(4)]
    collector.collect("LT-0217")
    assert repo.history("LT-0142", limit=3) == collected[1:]
    db.close()
    reopened = Database(tmp_path / "var" / "test.db")
    assert TelemetryRepo(reopened).history("LT-0142") == collected
    reopened.close()


def test_telemetry_history_is_capped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(TelemetryRepo, "KEEP_PER_DEVICE", 3)
    repo = TelemetryRepo(Database(":memory:"))
    collector = TelemetryCollector(Rig().fleet, repo)
    collected = [collector.collect("LT-0142") for _ in range(5)]
    assert repo.history("LT-0142") == collected[2:]


def test_failed_transaction_rolls_back() -> None:
    db = Database(":memory:")
    with pytest.raises(ZeroDivisionError), db.transaction() as conn:
        conn.execute("INSERT INTO telemetry (device_id, collected_at, body) VALUES ('x', 'x', 'x')")
        raise ZeroDivisionError
    assert db.query("SELECT * FROM telemetry") == []


@pytest.mark.parametrize("statement", ["UPDATE audit_events SET message = 'x'", "DELETE FROM audit_events"])
def test_audit_table_is_append_only(statement: str) -> None:
    db = Database(":memory:")
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO audit_events (run_id, at, stage, actor, message, data) VALUES ('r','a','s','a','m','{}')"
        )
    with pytest.raises(Exception, match="append-only"), db.transaction() as conn:
        conn.execute(statement)
    assert len(db.query("SELECT * FROM audit_events")) == 1


def test_newer_database_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "future.db"
    db = Database(path)
    db.query("PRAGMA user_version = 99")
    db.close()
    with pytest.raises(RuntimeError, match="newer than this code"):
        Database(path)
