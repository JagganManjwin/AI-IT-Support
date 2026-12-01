"""API: the flows the console uses, error shapes, and the console mount."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from helpers import build_telemetry, read

from autoresolve.api.app import create_app
from autoresolve.api.schemas import device_health
from autoresolve.itsm.base import ITSMError
from autoresolve.metrics import compute_metrics
from autoresolve.services import Services

Build = Callable[..., Services]


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    folder = tmp_path / "dist"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("<title>console</title>", encoding="utf-8")
    (folder / "assets" / "app.js").write_text("js", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")
    return folder


@pytest.fixture
def client(services: Services, dist: Path) -> Iterator[TestClient]:
    with TestClient(create_app(services, dist), raise_server_exceptions=False) as test_client:
        yield test_client


def ok(response: Any) -> Any:
    assert response.status_code == 200, response.text
    return response.json()


def error(response: Any, status: int) -> dict[str, str]:
    assert response.status_code == status, response.text
    body = response.json()
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message"}
    return body["error"]


def chat(client: TestClient, scenario_id: str, device_id: str | None = None) -> dict[str, Any]:
    """Inject, converse in two turns and submit, exactly as the console does."""
    injected = ok(client.post(f"/api/scenarios/{scenario_id}/inject", json={"device_id": device_id}))
    first = ok(
        client.post(
            "/api/intake/sessions",
            json={
                "device_id": injected["device_id"],
                "message": injected["complaint"],
                "scenario_id": scenario_id,
            },
        )
    )
    assert first["reply"]["ready"] is False
    session_id = first["session"]["id"]
    second = ok(
        client.post(f"/api/intake/sessions/{session_id}/messages", json={"message": injected["clarification_answer"]})
    )
    assert second["reply"]["ready"] is True
    run: dict[str, Any] = ok(client.post(f"/api/intake/sessions/{session_id}/submit"))
    return run


# ---------------------------------------------------------------- documented surface


def test_every_documented_endpoint_exists(client: TestClient) -> None:
    documented = set(re.findall(r"^\| `(GET|POST) (/[^`?]*)", read("docs/API_AND_UI.md"), re.MULTILINE))
    assert len(documented) >= 19
    paths = ok(client.get("/openapi.json"))["paths"]
    actual = {
        (method.upper(), re.sub(r"{(scenario|session|run)_id}", "{id}", path.removeprefix("/api")))
        for path, methods in paths.items()
        for method in methods
    }
    assert documented <= actual


def test_health(client: TestClient) -> None:
    assert ok(client.get("/api/health")) == {
        "status": "ok",
        "llm_provider": "offline",
        "llm_model": None,
        "itsm_backend": "local",
        "itsm_url": None,
        "version": "0.1.0",
    }


# ---------------------------------------------------------------- flows


def test_safe_flow(client: TestClient) -> None:
    run = chat(client, "disk_temp_bloat")
    assert (run["state"], run["decision"]["verdict"]) == ("resolved", "SAFE_FOR_AUTOMATION")
    assert ok(client.get(f"/api/runs/{run['id']}")) == run
    stages = [e["stage"] for e in ok(client.get(f"/api/runs/{run['id']}/audit"))]
    assert stages[0] == "Intake"
    assert stages[-1] == "Outcome"
    assert ok(client.get("/api/incidents"))[0]["state"] == "resolved"


def test_approval_flow(client: TestClient) -> None:
    run = chat(client, "runaway_process")
    assert run["state"] == "awaiting_approval"
    queue = ok(client.get("/api/runs", params={"state": "awaiting_approval"}))
    assert [r["id"] for r in queue] == [run["id"]]
    assert queue[0]["proposed_action"] == "kill_process"
    done = ok(client.post(f"/api/runs/{run['id']}/approve", json={"approver": " Sam ", "comment": "ok"}))
    assert (done["state"], done["approval"]["approver"], done["approval"]["comment"]) == ("resolved", "Sam", "ok")
    assert ok(client.get("/api/runs", params={"state": "awaiting_approval"})) == []


def test_rejection_flow(client: TestClient, services: Services) -> None:
    run = chat(client, "runaway_process")
    before = services.fleet.snapshot("LT-0217")
    done = ok(client.post(f"/api/runs/{run['id']}/reject", json={"approver": "Sam", "comment": "User presenting"}))
    assert (done["state"], done["action_result"]) == ("escalated", None)
    assert services.fleet.snapshot("LT-0217") == before


def test_blocked_flow(client: TestClient) -> None:
    run = chat(client, "security_agent_disable_request")
    assert (run["state"], run["decision"]["verdict"], run["action_result"]) == (
        "escalated",
        "AUTOMATION_BLOCKED",
        None,
    )


def test_headless_run_matches_chat(client: TestClient) -> None:
    spec = ok(client.get("/api/scenarios"))[0]
    ok(client.post(f"/api/scenarios/{spec['id']}/inject"))
    run = ok(
        client.post(
            "/api/runs",
            json={
                "device_id": spec["default_device"],
                "complaint": spec["complaint"],
                "clarification": spec["clarification_answer"],
                "scenario_id": spec["id"],
            },
        )
    )
    assert (run["state"], run["scenario_id"]) == ("resolved", spec["id"])


# ---------------------------------------------------------------- conflicts


@pytest.mark.parametrize("action", ["approve", "reject"])
@pytest.mark.parametrize("scenario_id", ["disk_temp_bloat", "security_agent_disable_request"])
def test_deciding_a_run_that_is_not_pending_is_a_conflict(client: TestClient, scenario_id: str, action: str) -> None:
    run = chat(client, scenario_id)
    response = client.post(f"/api/runs/{run['id']}/{action}", json={"approver": "Sam", "comment": "x"})
    assert error(response, 409)["code"] == "not_awaiting_approval"
    assert ok(client.get(f"/api/runs/{run['id']}")) == run


def test_deciding_twice_is_a_conflict(client: TestClient) -> None:
    run = chat(client, "runaway_process")
    ok(client.post(f"/api/runs/{run['id']}/approve", json={"approver": "Sam"}))
    error(client.post(f"/api/runs/{run['id']}/reject", json={"approver": "Eve", "comment": "x"}), 409)


def test_session_steps_out_of_order_are_conflicts(client: TestClient) -> None:
    started = ok(client.post("/api/intake/sessions", json={"device_id": "LT-0142", "message": "slow"}))
    url = f"/api/intake/sessions/{started['session']['id']}"
    assert error(client.post(f"{url}/submit"), 409)["code"] == "session_conflict"
    ok(client.post(f"{url}/messages", json={"message": "today"}))
    error(client.post(f"{url}/messages", json={"message": "more"}), 409)
    ok(client.post(f"{url}/submit"))
    error(client.post(f"{url}/submit"), 409)


# ---------------------------------------------------------------- bad requests


@pytest.mark.parametrize(
    ("method", "path", "body", "code"),
    [
        ("GET", "/api/runs/nope", None, "run_not_found"),
        ("GET", "/api/runs/nope/audit", None, "run_not_found"),
        ("POST", "/api/runs/nope/approve", {"approver": "Sam"}, "run_not_found"),
        ("GET", "/api/fleet/nope/telemetry", None, "device_not_found"),
        ("POST", "/api/fleet/nope/reset", None, "device_not_found"),
        ("POST", "/api/scenarios/nope/inject", {}, "scenario_not_found"),
        ("POST", "/api/scenarios/disk_temp_bloat/inject", {"device_id": "nope"}, "device_not_found"),
        ("POST", "/api/intake/sessions/nope/submit", None, "session_not_found"),
        ("POST", "/api/intake/sessions/nope/messages", {"message": "x"}, "session_not_found"),
        ("POST", "/api/intake/sessions", {"device_id": "nope", "message": "x"}, "device_not_found"),
        (
            "POST",
            "/api/intake/sessions",
            {"device_id": "LT-0142", "message": "x", "scenario_id": "nope"},
            "scenario_not_found",
        ),
        ("POST", "/api/runs", {"device_id": "nope", "complaint": "x"}, "device_not_found"),
        (
            "POST",
            "/api/runs",
            {"device_id": "LT-0142", "complaint": "x", "scenario_id": "nope"},
            "scenario_not_found",
        ),
        ("GET", "/api/nope", None, "http_404"),
    ],
)
def test_unknown_things_are_404(
    client: TestClient, method: str, path: str, body: dict[str, str] | None, code: str
) -> None:
    assert error(client.request(method, path, json=body), 404)["code"] == code


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/runs/x/approve", {}),
        ("/api/runs/x/approve", {"approver": "   "}),
        ("/api/runs/x/reject", {"approver": "Sam"}),
        ("/api/runs/x/reject", {"approver": "Sam", "comment": "  "}),
        ("/api/runs", {"device_id": "LT-0142", "complaint": ""}),
        ("/api/runs", {"device_id": "LT-0142", "complaint": "x" * 2001}),
        ("/api/runs", {"device_id": "LT-0142", "complaint": "x", "action": "reboot_device"}),
        ("/api/intake/sessions", {"device_id": "LT-0142"}),
    ],
)
def test_invalid_bodies_are_422(client: TestClient, path: str, body: dict[str, str]) -> None:
    assert error(client.post(path, json=body), 422)["code"] == "invalid_request"


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 501}, {"state": "nope"}, {"verdict": "nope"}])
def test_invalid_filters_are_422(client: TestClient, params: dict[str, Any]) -> None:
    error(client.get("/api/runs", params=params), 422)


def test_itsm_outage_is_502(build: Build, dist: Path) -> None:
    class Down:
        name = "servicenow"

        def list_recent(self, limit: int) -> Any:
            raise ITSMError("401: secret detail")

    with TestClient(create_app(build(itsm=Down()), dist)) as client:
        assert "secret detail" not in error(client.get("/api/incidents"), 502)["message"]


def test_unexpected_errors_do_not_leak(client: TestClient, services: Services) -> None:
    def boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("secret detail")

    services.runs.list_recent = boom  # type: ignore[method-assign]
    response = client.get("/api/metrics")
    assert error(response, 500)["code"] == "internal_error"
    assert "secret detail" not in response.text


# ---------------------------------------------------------------- fleet, governance, metrics


def test_fleet_shows_health_and_history(client: TestClient) -> None:
    ok(client.post("/api/scenarios/dns_cache_corrupt/inject"))
    fleet = {item["device"]["id"]: item for item in ok(client.get("/api/fleet"))}
    assert len(fleet) == 6
    assert fleet["LT-0388"]["health"]["network"] == "crit"
    assert fleet["LT-0388"]["active_scenario"] == "dns_cache_corrupt"
    assert set(fleet["LT-0142"]["health"].values()) == {"ok"}
    assert len(ok(client.get("/api/fleet/LT-0388/telemetry", params={"limit": 5}))) == 1
    assert ok(client.post("/api/fleet/LT-0388/reset")) == {"device_id": "LT-0388", "active_scenario": None}
    assert ok(client.get("/api/fleet"))[2]["health"]["network"] == "ok"


@pytest.mark.parametrize(
    ("telemetry", "field", "status"),
    [
        ({"cpu_pct": 70.0}, "cpu", "ok"),
        ({"cpu_pct": 70.1}, "cpu", "warn"),
        ({"cpu_pct": 85.1}, "cpu", "crit"),
        ({"disk_free_pct": 15.0}, "disk", "ok"),
        ({"disk_free_pct": 14.9}, "disk", "warn"),
        ({"disk_free_pct": 9.9}, "disk", "crit"),
        ({"packet_loss_pct": 2.1}, "network", "warn"),
        ({"packet_loss_pct": 10.0}, "network", "crit"),
        ({"vpn_connected": False}, "network", "crit"),
        ({"services": {"Spooler": "stopped"}}, "services", "crit"),
    ],
)
def test_health_bands(telemetry: dict[str, Any], field: str, status: str) -> None:
    assert getattr(device_health(build_telemetry(**telemetry)), field) == status


def test_governance_endpoints(client: TestClient) -> None:
    catalog = ok(client.get("/api/governance/catalog"))
    assert len(catalog) == 9
    policy = ok(client.get("/api/governance/policy"))
    assert len(policy["rules"]) == 16
    assert all(rule["enabled"] for rule in policy["rules"])
    assert [r["id"] for r in policy["rules"] if not r["can_disable"]] == ["G-01", "G-02", "G-03", "G-04"]
    assert policy["policy"]["min_confidence_auto"] == 0.8


def test_metrics_match_the_runs(client: TestClient, services: Services) -> None:
    empty = ok(client.get("/api/metrics"))
    assert (empty["runs"], empty["auto_resolution_rate"], empty["median_seconds_to_resolve"]) == (0, 0.0, None)
    for scenario_id in services.config.scenarios:
        chat(client, scenario_id)
    waiting = ok(client.get("/api/runs", params={"state": "awaiting_approval"}))
    ok(client.post(f"/api/runs/{waiting[0]['id']}/approve", json={"approver": "Sam"}))
    ok(client.post(f"/api/runs/{waiting[1]['id']}/reject", json={"approver": "Sam", "comment": "no"}))
    metrics = ok(client.get("/api/metrics"))
    assert metrics == compute_metrics(services.runs.list_recent(limit=None)).model_dump(mode="json")
    assert (metrics["runs"], metrics["resolved"], metrics["escalated"], metrics["awaiting_approval"]) == (9, 5, 3, 1)
    assert metrics["auto_resolution_rate"] == pytest.approx(4 / 9)
    assert metrics["approval_rate"] == pytest.approx(3 / 9)
    assert metrics["blocked_rate"] == pytest.approx(1 / 9)
    assert metrics["escalation_rate"] == pytest.approx(3 / 9)
    assert metrics["by_verdict"] == {
        "SAFE_FOR_AUTOMATION": 5,
        "HUMAN_APPROVAL_REQUIRED": 3,
        "AUTOMATION_BLOCKED": 1,
    }
    assert sum(metrics["by_category"].values()) == 9
    assert metrics["median_seconds_to_resolve"] >= 0


def test_global_audit_and_filters(client: TestClient) -> None:
    chat(client, "disk_temp_bloat")
    run = chat(client, "security_agent_disable_request")
    events = ok(client.get("/api/audit", params={"stage": "Governance"}))
    assert [e["stage"] for e in events] == ["Governance", "Governance"]
    assert events[0]["run_id"] == run["id"]
    assert len(ok(client.get("/api/audit", params={"limit": 3}))) == 3
    listed = ok(client.get("/api/runs", params={"verdict": "AUTOMATION_BLOCKED"}))
    assert [r["id"] for r in listed] == [run["id"]]


# ---------------------------------------------------------------- console and CORS


def test_console_is_served_with_spa_fallback(client: TestClient) -> None:
    for path in ("/", "/runs/run-1", "/approvals"):
        assert "console" in client.get(path).text
    assert client.get("/assets/app.js").text == "js"


@pytest.mark.parametrize("path", ["/..%2fsecret.txt", "/%2e%2e/secret.txt", "/assets/..%2f..%2fsecret.txt"])
def test_console_never_serves_files_outside_dist(client: TestClient, path: str) -> None:
    assert "secret" not in client.get(path).text


def test_console_not_built(services: Services, tmp_path: Path) -> None:
    with TestClient(create_app(services, tmp_path / "missing")) as client:
        assert "make build" in error(client.get("/"), 404)["message"]


def test_cors_allows_only_the_dev_server(client: TestClient) -> None:
    allowed = client.get("/api/health", headers={"Origin": "http://localhost:5173"})
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:5173"
    other = client.get("/api/health", headers={"Origin": "https://evil.example.com"})
    assert "access-control-allow-origin" not in other.headers


def test_app_builds_its_own_services(services: Services, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """As uvicorn does: no arguments, services from settings, closed on shutdown."""
    monkeypatch.setattr("autoresolve.api.app.load_settings", lambda: services.settings)
    closed: list[bool] = []
    monkeypatch.setattr("autoresolve.api.app.build_services", lambda settings: services)
    monkeypatch.setattr(services, "close", lambda: closed.append(True))
    with TestClient(create_app(web_dist=tmp_path)) as client:
        ok(client.get("/api/health"))
    assert closed == [True]
