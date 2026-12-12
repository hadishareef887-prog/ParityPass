"""FastAPI backend for ParityPass."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from backend.cobol_runner import is_cobol_available
from backend.config import get_settings
from backend.gemini_client import GeminiClient
from backend.java_runner import is_java_available
from backend.passport_builder import (
    apply_human_review,
    list_passports,
    load_passport,
    run_full_pipeline,
)
from backend.schemas import (
    BaselineComparisonReport,
    BehaviorPassport,
    FixtureInfo,
    HealthResponse,
    ReviewRequest,
    RunRequest,
)
from eval.run_eval import run_evaluation


app = FastAPI(
    title="ParityPass API",
    version="1.0.0",
    description="Verified AI Modernization of Legacy COBOL with GnuCOBOL Oracle & Behavior Passports.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _numbered_lines(source: str) -> list[str]:
    return [f"{idx:03d}: {line}" for idx, line in enumerate(source.splitlines(), start=1)]


@app.get("/api/health", response_model=HealthResponse)
def get_health() -> HealthResponse:
    cfg = get_settings()
    active_model = cfg.gemini_model or ""
    if cfg.gemini_configured and not active_model:
        try:
            active_model = GeminiClient(settings=cfg).discover_active_model()
        except Exception:
            active_model = "configured-discovery-failed"

    return HealthResponse(
        status="ok",
        cobol_ready=is_cobol_available(cfg),
        java_ready=is_java_available(cfg),
        jacoco_ready=cfg.jacoco_ready,
        gemini_configured=cfg.gemini_configured,
        active_model=active_model or ("mock-offline-ci" if not cfg.gemini_configured else ""),
    )


@app.get("/api/fixtures", response_model=list[FixtureInfo])
def get_fixtures() -> list[FixtureInfo]:
    cfg = get_settings()
    fixtures: list[FixtureInfo] = []

    inv_dir = cfg.fixtures_dir / "inv_fee"
    inv_cbl = inv_dir / "INV-FEE.cbl"
    if inv_cbl.exists():
        src = inv_cbl.read_text(encoding="utf-8")
        base_in = json.loads((inv_dir / "inputs_baseline.json").read_text(encoding="utf-8"))
        inv_in = json.loads((inv_dir / "inputs_invalid.json").read_text(encoding="utf-8"))
        fixtures.append(
            FixtureInfo(
                module_name="INV-FEE",
                display_name="INV-FEE.cbl — Invoice Late-Fee Calculator",
                cobol_source=src,
                numbered_lines=_numbered_lines(src),
                inputs_baseline=base_in,
                inputs_invalid=inv_in,
                io_contract="STDIN: AMOUNT|DAYS|TIER -> STDOUT: OK|FEE|TOTAL|RULE_TAG or ERR|INVALID_INPUT (exit 1)",
            )
        )

    tier_dir = cfg.fixtures_dir / "tier_disc"
    tier_cbl = tier_dir / "TIER-DISC.cbl"
    if tier_cbl.exists():
        src = tier_cbl.read_text(encoding="utf-8")
        base_in = json.loads((tier_dir / "inputs_baseline.json").read_text(encoding="utf-8"))
        fixtures.append(
            FixtureInfo(
                module_name="TIER-DISC",
                display_name="TIER-DISC.cbl — Tiered Order Discount & Rounding",
                cobol_source=src,
                numbered_lines=_numbered_lines(src),
                inputs_baseline=base_in,
                inputs_invalid=["0.00|10|B", "500.00|10|Z"],
                io_contract="STDIN: AMOUNT|QTY|TIER -> STDOUT: OK|DISC|TAX|FINAL|RULE_TAG or ERR|INVALID_INPUT (exit 1)",
            )
        )

    return fixtures


@app.post("/api/run", response_model=BehaviorPassport)
def post_run(req: RunRequest) -> BehaviorPassport:
    if not req.cobol_source or not req.cobol_source.strip():
        raise HTTPException(status_code=400, detail="cobol_source cannot be empty.")

    cfg = get_settings()
    if not req.mock_llm and not cfg.gemini_configured:
        raise HTTPException(
            status_code=400,
            detail="GEMINI_API_KEY is not configured in paritypass/.env. Add your key server-side or run with mock_llm=true for offline demo.",
        )

    return run_full_pipeline(
        module_name=req.module_name.strip() or "CUSTOM-MODULE",
        cobol_source=req.cobol_source,
        custom_inputs=req.custom_inputs,
        run_fuzz=req.run_fuzz,
        mock_llm=req.mock_llm,
        settings=cfg,
        persist=True,
    )


@app.get("/api/passports", response_model=list[BehaviorPassport])
def get_passports() -> list[BehaviorPassport]:
    cfg = get_settings()
    return list_passports(cfg.passports_dir)


@app.get("/api/passports/{passport_id}", response_model=BehaviorPassport)
def get_passport(passport_id: str) -> BehaviorPassport:
    cfg = get_settings()
    try:
        return load_passport(passport_id, cfg.passports_dir)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/passports/{passport_id}/review", response_model=BehaviorPassport)
def post_passport_review(passport_id: str, req: ReviewRequest) -> BehaviorPassport:
    cfg = get_settings()
    try:
        return apply_human_review(passport_id, req, settings=cfg)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/eval/run", response_model=BaselineComparisonReport)
def post_eval_run(mock_llm: bool = False) -> BaselineComparisonReport:
    cfg = get_settings()
    if not mock_llm and not cfg.gemini_configured:
        raise HTTPException(
            status_code=400,
            detail="GEMINI_API_KEY is not configured in paritypass/.env. Pass ?mock_llm=true for offline CI evaluation.",
        )
    return run_evaluation(mock_llm=mock_llm, settings=cfg)


@app.get("/api/eval/latest", response_model=BaselineComparisonReport)
def get_eval_latest() -> BaselineComparisonReport:
    cfg = get_settings()
    latest = cfg.eval_reports_dir / "eval_latest.json"
    if not latest.exists():
        raise HTTPException(status_code=404, detail="No evaluation report generated yet. Run POST /api/eval/run or python eval/run_eval.py.")
    return BaselineComparisonReport.model_validate_json(latest.read_text(encoding="utf-8"))
