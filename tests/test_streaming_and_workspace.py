"""Tests for long COBOL fixtures, SSE live streaming pipeline, and whole-workspace scanner."""

from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path

from fastapi.testclient import TestClient

from backend.cobol_runner import run_cobol_suite
from backend.config import get_settings
from backend.main import app
from backend.workspace_scanner import scan_workspace_directory


def _override_temp_dirs(tmp_path: Path):
    base = get_settings()
    return replace(
        base,
        passports_dir=tmp_path / "passports",
        eval_reports_dir=tmp_path / "eval_reports",
    )


def test_long_cobol_fixtures_compile_and_run_oracle() -> None:
    cfg = get_settings()
    for folder, name in [("loan_amort", "LOAN-AMORT"), ("payroll_calc", "PAYROLL-CALC")]:
        cbl_path = cfg.fixtures_dir / folder / f"{name}.cbl"
        base_path = cfg.fixtures_dir / folder / "inputs_baseline.json"
        inv_path = cfg.fixtures_dir / folder / "inputs_invalid.json"

        src = cbl_path.read_text(encoding="utf-8")
        assert len(src.splitlines()) >= 400

        base_in = json.loads(base_path.read_text(encoding="utf-8"))
        inv_in = json.loads(inv_path.read_text(encoding="utf-8"))
        comp, res = run_cobol_suite(src, base_in + inv_in, program_name=name, settings=cfg)
        assert comp.success, f"{name} failed cobc compilation: {comp.stderr}"
        assert all(r.exit_code == 0 and r.stdout.startswith("OK|") for r in res[: len(base_in)])
        assert all(r.exit_code == 1 and r.stdout == "ERR|INVALID_INPUT" for r in res[len(base_in) :])


def test_sse_stream_pipeline_emits_live_stage_by_stage_events(monkeypatch, tmp_path: Path) -> None:
    cfg = _override_temp_dirs(tmp_path)
    monkeypatch.setattr("backend.main.get_settings", lambda: cfg)

    inv_cbl = (get_settings().fixtures_dir / "inv_fee" / "INV-FEE.cbl").read_text(encoding="utf-8")
    client = TestClient(app)

    events: list[dict] = []
    with client.stream(
        "POST",
        "/api/run/stream",
        json={
            "module_name": "INV-FEE",
            "cobol_source": inv_cbl,
            "custom_inputs": [],
            "run_fuzz": False,
            "mock_llm": True,
        },
    ) as resp:
        assert resp.status_code == 200
        for line in resp.iter_lines():
            if line and line.startswith("data: "):
                events.append(json.loads(line[6:]))

    event_types = [e["type"] for e in events]
    assert "stage" in event_types
    assert "rule_ledger" in event_types
    assert "java_code" in event_types
    assert "test_progress" in event_types
    assert "repair_started" in event_types
    assert "repair_done" in event_types
    assert event_types[-1] == "complete"

    # Rule Ledger and initial Java arrive BEFORE dual parity completion
    assert event_types.index("rule_ledger") < event_types.index("java_code")
    assert event_types.index("java_code") < event_types.index("test_progress")
    final_pp = events[-1]["passport"]
    assert final_pp["status"] == "PARITY_VERIFIED_OVER_TESTED_INPUTS"


def test_whole_workspace_scanner_and_batch_stream(monkeypatch, tmp_path: Path) -> None:
    base_cfg = get_settings()
    cfg = _override_temp_dirs(tmp_path)
    monkeypatch.setattr("backend.main.get_settings", lambda: cfg)

    report = scan_workspace_directory(base_cfg.fixtures_dir)
    assert report.program_count >= 5  # INV-FEE, TIER-DISC, LOAN-AMORT, PAYROLL-CALC, LEDGER-CICS
    assert report.copybook_count >= 1  # AUDIT-HEADER.cpy
    assert report.guarded_count >= 1  # LEDGER-CICS guarded by EXEC CICS / EXEC SQL / CALL / COPY
    assert any(e.kind == "COPY" and "AUDIT-HEADER" in e.target for e in report.edges)

    client = TestClient(app)
    brief_resp = client.post("/api/workspace/brief", json={"report": report.model_dump(), "mock_llm": True})
    assert brief_resp.status_code == 200
    assert "mock-offline-ci" in brief_resp.json()["model"]

    # Stream batch verification over 1 runnable module + 1 guarded CICS module
    inv_item = next(f for f in report.files if f.module_name == "INV-FEE")
    cics_item = next(f for f in report.files if f.module_name == "LEDGER-CICS")
    batch_events: list[dict] = []
    with client.stream(
        "POST",
        "/api/workspace/run/stream",
        json={
            "workspace_name": "Test Batch",
            "modules": [
                {
                    "module_name": inv_item.module_name,
                    "relative_path": inv_item.relative_path,
                    "cobol_source": inv_item.content,
                    "baseline_inputs": inv_item.baseline_inputs,
                    "invalid_inputs": inv_item.invalid_inputs,
                },
                {
                    "module_name": cics_item.module_name,
                    "relative_path": cics_item.relative_path,
                    "cobol_source": cics_item.content,
                    "baseline_inputs": [],
                    "invalid_inputs": [],
                },
            ],
            "run_fuzz": False,
            "mock_llm": True,
        },
    ) as resp:
        assert resp.status_code == 200
        for line in resp.iter_lines():
            if line and line.startswith("data: "):
                batch_events.append(json.loads(line[6:]))

    types = [e["type"] for e in batch_events]
    assert "workspace_start" in types
    assert "module_done" in types
    assert "module_guarded" in types
    assert types[-1] == "workspace_complete"
    summary = batch_events[-1]
    assert summary["verified_count"] == 1
    assert summary["guarded_count"] == 1
