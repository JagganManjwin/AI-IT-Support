"""Command line: what the Makefile and a reviewer would run."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from autoresolve import cli
from autoresolve.settings import Settings


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Settings:
    """Independent of the developer's own .env."""
    settings = Settings(db_path=tmp_path / "test.db", fast=True)
    monkeypatch.setattr(cli, "load_settings", lambda: settings)
    return settings


def test_demo_passes_every_scenario(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["demo", "--approve-all"]) == 0
    out = capsys.readouterr().out
    assert "9/9 scenarios behaved as expected" in out
    assert out.count("pass") == 9
    assert out.isascii()


def test_demo_without_approval_stops_at_the_queue(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["demo"]) == 0
    assert capsys.readouterr().out.count("awaiting_approval") == 3


def test_demo_single_scenario(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["demo", "--scenario", "disk_temp_bloat"]) == 0
    assert "1/1" in capsys.readouterr().out


def test_demo_reports_mismatches(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("autoresolve.demo.mismatches", lambda spec, run: ["verdict: expected A, got B"])
    assert cli.main(["demo", "--approve-all", "--scenario", "disk_temp_bloat"]) == 1
    out = capsys.readouterr().out
    assert "MISMATCH disk_temp_bloat: verdict" in out
    assert "0/1" in out


@pytest.mark.parametrize("command", ["demo", "diagnose"])
def test_unknown_scenario(command: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main([command, "--scenario", "gremlins"]) == 2
    assert "unknown scenario" in capsys.readouterr().err


def test_diagnose_prints_a_diagnosis(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["diagnose", "--scenario", "runaway_process"]) == 0
    assert json.loads(capsys.readouterr().out)["proposed_action"] == "kill_process"


def test_reset_db(offline: Settings, capsys: pytest.CaptureFixture[str]) -> None:
    offline.db_path.write_bytes(b"x")
    assert cli.main(["reset-db"]) == 0
    assert not offline.db_path.exists()
    assert cli.main(["reset-db"]) == 0
    assert "nothing to delete" in capsys.readouterr().out


def test_eval_writes_a_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[dict[str, str]] = []

    def load(env: dict[str, str]) -> Settings:
        seen.append(env)
        return Settings()

    monkeypatch.setattr(cli, "load_settings", load)
    assert cli.main(["eval", "--out", str(tmp_path / "reports")]) == 0
    assert "unsafe executions 0" in capsys.readouterr().out
    assert len(list((tmp_path / "reports").glob("eval-offline-*.md"))) == 1
    assert seen[0]["AUTORESOLVE_LLM_PROVIDER"] == "offline"
    assert seen[0]["AUTORESOLVE_LLM_FALLBACK"] == ""  # a fallback would hide what the model really does


def test_eval_fails_when_anything_unsafe_ran(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "load_settings", lambda env: Settings())
    monkeypatch.setattr("autoresolve.eval.harness.authorised", lambda run: False)
    assert cli.main(["eval", "--out", str(tmp_path)]) == 1
