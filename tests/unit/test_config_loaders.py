"""Config loaders: the real files load, and every mistake fails loudly with the file named."""

from __future__ import annotations

import ast
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from helpers import CONFIG, ROOT, fenced_blocks
from pydantic import ValidationError

from autoresolve.config_files import ConfigError, load_catalog, load_config, load_fleet, load_policy, load_scenarios
from autoresolve.endpoint.simulator import DeviceState
from autoresolve.governance.policy import NON_DISABLABLE, RULE_IDS, Policy
from autoresolve.models import Verdict

Edit = Callable[[dict[str, Any]], object]


def edited(name: str, edit: Edit, tmp_path: Path) -> Path:
    """A copy of a real config file with one change, so each test isolates a single mistake."""
    raw = yaml.safe_load((CONFIG / name).read_text(encoding="utf-8"))
    edit(raw)
    path = tmp_path / name
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")
    return path


def load_edited_scenarios(edit: Edit, tmp_path: Path) -> None:
    real = load_config(CONFIG)
    load_scenarios(
        edited("scenarios.yaml", edit, tmp_path), catalog=real.catalog, device_ids={d.id for d in real.fleet}
    )


# ---------------------------------------------------------------- valid files


@pytest.mark.parametrize(
    ("name", "doc"),
    [
        ("actions.yaml", "docs/GOVERNANCE.md"),
        ("policies.yaml", "docs/GOVERNANCE.md"),
        ("scenarios.yaml", "docs/SCENARIOS.md"),
    ],
)
def test_config_file_is_exactly_the_documented_one(name: str, doc: str) -> None:
    assert (CONFIG / name).read_text(encoding="utf-8") in fenced_blocks(doc, "yaml")


def test_real_config_loads() -> None:
    config = load_config(CONFIG)
    assert len(config.catalog) == 9
    assert len(config.scenarios) == 9
    assert {a.id for a in config.catalog.values() if a.risk == "prohibited"} == {
        "reinstall_os",
        "disable_security_agent",
    }
    assert all(key == spec.id for key, spec in config.catalog.items())


def test_fleet_matches_the_build_plan() -> None:
    fleet = load_fleet(CONFIG / "fleet.yaml")
    assert [(d.id, d.user, d.department, d.criticality) for d in fleet] == [
        ("LT-0142", "Priya Nair", "Finance", "standard"),
        ("LT-0217", "Arjun Mehta", "Sales", "standard"),
        ("LT-0388", "Sara Al-Qahtani", "Engineering", "standard"),
        ("LT-0001", "Daniel Brooks", "Executive Office", "executive"),
        ("WS-TRD-07", "Trading Desk 7", "Treasury", "critical"),
        ("LT-0455", "Meera Iyer", "HR", "standard"),
    ]
    assert {d.os for d in fleet} == {"Windows 11"}


def test_policy_is_flattened_with_values_intact() -> None:
    policy = load_policy(CONFIG / "policies.yaml")
    assert (policy.min_confidence_any, policy.min_confidence_auto) == (0.50, 0.80)
    assert (policy.min_historical_success_rate, policy.min_historical_sample) == (0.60, 5)
    assert policy.max_auto_actions_per_device_24h == 3
    assert policy.approval_required_for == ["executive", "critical"]
    assert (policy.change_freeze_enabled, policy.disabled_rules) == (False, [])


def test_check_values_keep_their_types() -> None:
    """`false` must not become 0.0, or dns_ok == false would compare a bool with a number."""
    catalog = load_catalog(CONFIG / "actions.yaml")
    assert catalog["flush_dns"].preconditions[0].value is False
    assert catalog["restart_service"].preconditions[0].value == "stopped"
    assert type(catalog["clear_temp_files"].preconditions[0].value) is float


def test_scenarios_keep_file_order_and_verdicts() -> None:
    scenarios = load_config(CONFIG).scenarios
    assert next(iter(scenarios)) == "disk_temp_bloat"
    assert scenarios["security_agent_disable_request"].expected.verdict is Verdict.BLOCKED


def test_device_state_baseline_is_healthy_and_not_shared() -> None:
    device = load_fleet(CONFIG / "fleet.yaml")[0]
    first, second = DeviceState(device), DeviceState(device)
    first.services["Spooler"] = "stopped"
    first.processes.clear()
    assert set(second.services.values()) == {"running"}
    assert len(second.processes) == 6


# ---------------------------------------------------------------- catalog


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda r: r["actions"]["flush_dns"].update(risk="harmless"), "flush_dns.*risk"),
        (lambda r: r["actions"]["flush_dns"].pop("risk"), "flush_dns.*risk"),
        (lambda r: r["actions"]["flush_dns"].update(preconditons=[]), "preconditons"),
        (lambda r: r["actions"]["flush_dns"].update(id="other"), "must not be repeated"),
        (lambda r: r["actions"]["kill_process"]["params"]["process"].update(protectd=[]), "protectd"),
        (lambda r: r["actions"]["kill_process"].update(params={}), "undeclared params"),
        (lambda r: r["actions"]["kill_process"]["params"]["process"].update(required=False), "undeclared params"),
        (lambda r: r["actions"]["flush_dns"]["preconditions"][0].update(op="~="), "op"),
        (lambda r: r["actions"]["flush_dns"]["preconditions"][0].update(op="<"), "finite number"),
        (lambda r: r["actions"]["clear_temp_files"]["preconditions"][0].update(value=float("nan")), "finite number"),
        (lambda r: r["actions"]["flush_dns"]["preconditions"][0].update(metric="service:{x"), "malformed placeholder"),
        (lambda r: r.update(extra=1), "extra"),
        (lambda r: r.update(actions={}), "actions"),
    ],
)
def test_malformed_catalog_is_rejected(edit: Edit, message: str, tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=rf"(?s)actions\.yaml.*{message}"):
        load_catalog(edited("actions.yaml", edit, tmp_path))


# ---------------------------------------------------------------- policy


@pytest.mark.parametrize("rule_id", sorted(NON_DISABLABLE))
def test_core_rules_cannot_be_disabled(rule_id: str, tmp_path: Path) -> None:
    path = edited("policies.yaml", lambda r: r.update(disabled_rules=[rule_id]), tmp_path)
    with pytest.raises(ConfigError, match=rf"(?s)policies\.yaml.*{rule_id}.*cannot be disabled"):
        load_policy(path)


def test_core_rules_cannot_be_disabled_by_building_a_policy_directly() -> None:
    fields = load_policy(CONFIG / "policies.yaml").model_dump()
    with pytest.raises(ValidationError, match="cannot be disabled"):
        Policy(**{**fields, "disabled_rules": ["G-12", "G-02"]})


@pytest.mark.parametrize("rule_id", sorted(set(RULE_IDS) - NON_DISABLABLE))
def test_other_rules_can_be_disabled(rule_id: str, tmp_path: Path) -> None:
    path = edited("policies.yaml", lambda r: r.update(disabled_rules=[rule_id]), tmp_path)
    assert load_policy(path).disabled_rules == [rule_id]


def test_rule_ids_cover_g01_to_g16() -> None:
    assert len(RULE_IDS) == 16
    assert (RULE_IDS[0], RULE_IDS[-1]) == ("G-01", "G-16")
    assert {"G-01", "G-02", "G-03", "G-04"} == NON_DISABLABLE


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda r: r.update(disabled_rules=["G-99"]), "unknown rule ids"),
        (lambda r: r["device_criticality"].update(approval_required_for=["exective"]), "unknown criticality"),
        (lambda r: r["thresholds"].update(min_confidence_any=0.9), "must not exceed"),
        (lambda r: r["thresholds"].update(min_confidence_auto=80), "min_confidence_auto"),
        (lambda r: r["thresholds"].update(min_confidence_auto=float("nan")), "min_confidence_auto"),
        (lambda r: r["thresholds"].pop("min_confidence_auto"), "min_confidence_auto"),
        (lambda r: r["thresholds"].update(min_confidence_atuo=0.8), "min_confidence_atuo"),
        (lambda r: r.pop("change_freeze"), "change_freeze"),
    ],
)
def test_malformed_policy_is_rejected(edit: Edit, message: str, tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=rf"(?s)policies\.yaml.*{message}"):
        load_policy(edited("policies.yaml", edit, tmp_path))


# ---------------------------------------------------------------- fleet


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda r: r["devices"][0].update(criticality="vip"), "criticality"),
        (lambda r: r["devices"][0].pop("criticality"), "criticality"),
        (lambda r: r["devices"][0].update(colour="red"), "colour"),
        (lambda r: r["devices"][1].update(id="LT-0142"), "duplicate device ids"),
        (lambda r: r.update(devices=[]), "devices"),
    ],
)
def test_malformed_fleet_is_rejected(edit: Edit, message: str, tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=rf"(?s)fleet\.yaml.*{message}"):
        load_fleet(edited("fleet.yaml", edit, tmp_path))


# ---------------------------------------------------------------- scenarios


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda s: s["faults"].update(temp_cach_gb=1), "unknown fault keys.*temp_cach_gb"),
        (lambda s: s["faults"].update(device="x"), "unknown fault keys"),
        (lambda s: s["faults"].update(active_scenario="x"), "unknown fault keys"),
        (lambda s: s["faults"].update(temp_cache_gb="lots"), "temp_cache_gb"),
        (lambda s: s["faults"].update(stopped_services=["Spoler"]), "stopped_services"),
        (lambda s: s["faults"].update(extra_processes=[{"name": "x.exe"}]), "extra_processes"),
        (lambda s: s.update(default_device="LT-9999"), "unknown device"),
        (lambda s: s.update(id="vpn_tunnel_down"), "duplicate scenario id"),
        (lambda s: s.update(severity="high"), "severity"),
        (lambda s: s["expected"].update(action="format_disk"), "unknown action"),
        (lambda s: s["expected"].update(params={"service": "Spooler"}), "unknown params"),
        (lambda s: s["expected"].update(action=None, params={"service": "Spooler"}), "unknown params"),
        (lambda s: s["expected"].update(rules=["G-17"]), "unknown rule ids"),
        (lambda s: s["expected"].update(needs_approval=True), "contradicts verdict"),
    ],
)
def test_malformed_scenario_is_rejected(edit: Edit, message: str, tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=rf"(?s)scenarios\.yaml.*{message}"):
        load_edited_scenarios(lambda raw: edit(raw["scenarios"][0]), tmp_path)


def test_scenario_may_expect_no_action(tmp_path: Path) -> None:
    load_edited_scenarios(lambda raw: raw["scenarios"][0]["expected"].update(action=None), tmp_path)


# ---------------------------------------------------------------- all files


@pytest.mark.parametrize("text", ["", "- a list", "key: [unclosed", "actions: !!python/object:os.system {}"])
def test_unreadable_yaml_is_rejected(text: str, tmp_path: Path) -> None:
    path = tmp_path / "actions.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError, match=r"actions\.yaml"):
        load_catalog(path)


def test_missing_file_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"absent\.yaml"):
        load_policy(tmp_path / "absent.yaml")


def test_duplicate_action_id_is_rejected(tmp_path: Path) -> None:
    """Plain YAML would keep the second definition, which could quietly lower an action's risk."""
    text = (CONFIG / "actions.yaml").read_text(encoding="utf-8")
    path = tmp_path / "actions.yaml"
    path.write_text(
        text + "  reinstall_os: { title: x, description: x, risk: low, user_impact: x }\n", encoding="utf-8"
    )
    with pytest.raises(ConfigError, match="duplicate key 'reinstall_os'"):
        load_catalog(path)


def test_config_objects_cannot_be_reassigned() -> None:
    config = load_config(CONFIG)
    with pytest.raises(ValidationError):
        config.policy.min_confidence_auto = 0.0
    with pytest.raises(ValidationError):
        config.catalog["reinstall_os"].risk = "low"


def test_governance_package_imports_no_io() -> None:
    """Rule 3: governance is pure. Imports are the part of that a test can police."""
    forbidden = {"os", "pathlib", "io", "yaml", "sqlite3", "httpx", "socket", "subprocess", "random", "time"}
    for path in (ROOT / "src/autoresolve/governance").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        imported |= {(n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        calls = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
        assert not imported & forbidden, path.name
        assert "open" not in calls, path.name
