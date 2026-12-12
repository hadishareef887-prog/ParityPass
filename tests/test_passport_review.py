"""Phase 5 Gate tests: Behavior Passport persistence, Approve / Reject / Edit re-verification, and FastAPI health isolation."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import app
from backend.passport_builder import load_passport, run_full_pipeline


FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def _isolated_settings(tmp_path: Path) -> Settings:
    from backend.config import get_settings

    base = get_settings()
    return Settings(
        project_root=base.project_root,
        fixtures_dir=base.fixtures_dir,
        passports_dir=tmp_path / "passports",
        eval_reports_dir=tmp_path / "eval_reports",
        jacoco_agent_jar=base.jacoco_agent_jar,
        jacoco_cli_jar=base.jacoco_cli_jar,
        gemini_api_key="AIzaSySHOULD_NEVER_BE_EXPOSED_12345",
        gemini_model="",
        cobol_cmd=base.cobol_cmd,
        java_cmd=base.java_cmd,
        javac_cmd=base.javac_cmd,
    )


def test_health_never_exposes_api_key(monkeypatch, tmp_path) -> None:
    cfg = _isolated_settings(tmp_path)
    monkeypatch.setattr("backend.main.get_settings", lambda: cfg)

    client = TestClient(app)
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.text
    assert "AIzaSySHOULD_NEVER_BE_EXPOSED_12345" not in body
    data = resp.json()
    assert data["cobol_ready"] is True
    assert data["java_ready"] is True
    assert data["jacoco_ready"] is True
    assert data["gemini_configured"] is True


def test_passport_approve_reject_and_edit_reverifies_parity(monkeypatch, tmp_path) -> None:
    cfg = _isolated_settings(tmp_path)
    monkeypatch.setattr("backend.main.get_settings", lambda: cfg)

    cobol_source = (FIXTURES / "inv_fee" / "INV-FEE.cbl").read_text(encoding="utf-8")
    passport = run_full_pipeline(
        module_name="INV-FEE",
        cobol_source=cobol_source,
        run_fuzz=False,
        mock_llm=True,
        baseline_inputs=["1000.00|30|S", "1000.00|31|S", "1000.00|91|S"],
        invalid_inputs=["0.00|15|S"],
        settings=cfg,
        persist=True,
    )

    assert passport.status == "PARITY_VERIFIED_OVER_TESTED_INPUTS"
    assert passport.passed_count == passport.total_count
    assert passport.review.status == "PENDING"

    client = TestClient(app)

    # 1. APPROVE
    r_app = client.post(
        f"/api/passports/{passport.passport_id}/review",
        json={"action": "APPROVE", "reviewer_name": "Hadis", "notes": "Verified boundary rules."},
    )
    assert r_app.status_code == 200
    assert r_app.json()["review"]["status"] == "APPROVED"
    assert load_passport(passport.passport_id, cfg.passports_dir).review.status == "APPROVED"

    # 2. REJECT
    r_rej = client.post(
        f"/api/passports/{passport.passport_id}/review",
        json={"action": "REJECT", "reviewer_name": "Reviewer-2", "notes": "Need extra edge case."},
    )
    assert r_rej.status_code == 200
    assert r_rej.json()["review"]["status"] == "REJECTED"

    # 3. EDIT with a deliberate regression (`days > 30` -> `days >= 30`) and verify auto re-run catches it!
    broken_edit = passport.final_java_code.replace("days > 30", "days >= 30")
    r_edit_bad = client.post(
        f"/api/passports/{passport.passport_id}/review",
        json={
            "action": "EDIT",
            "reviewer_name": "Hadis",
            "notes": "Testing edit re-verification",
            "edited_java_code": broken_edit,
        },
    )
    assert r_edit_bad.status_code == 200
    bad_data = r_edit_bad.json()
    assert bad_data["review"]["status"] == "EDITED"
    assert bad_data["review"]["edited_java_applied"] is True
    assert bad_data["status"] == "PARTIAL_OR_UNRESOLVED"
    assert bad_data["passed_count"] < bad_data["total_count"]

    # 4. EDIT back to fixed Java and verify parity returns to 100%
    r_edit_ok = client.post(
        f"/api/passports/{passport.passport_id}/review",
        json={
            "action": "EDIT",
            "reviewer_name": "Hadis",
            "notes": "Restored strict > 30",
            "edited_java_code": passport.final_java_code,
        },
    )
    assert r_edit_ok.status_code == 200
    ok_data = r_edit_ok.json()
    assert ok_data["status"] == "PARITY_VERIFIED_OVER_TESTED_INPUTS"
    assert ok_data["passed_count"] == ok_data["total_count"]
