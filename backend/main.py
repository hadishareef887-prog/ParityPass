"""FastAPI backend for ParityPass."""

from __future__ import annotations

import json
import queue
import threading
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from backend.cobol_runner import is_cobol_available
from backend.config import get_settings
from backend.gemini_client import GeminiAPIError, GeminiClient, MockGeminiClient, scan_unsupported_constructs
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
    WorkspaceBrief,
    WorkspaceBriefRequest,
    WorkspacePathRequest,
    WorkspaceRunRequest,
    WorkspaceScanReport,
    WorkspaceUploadRequest,
)
from backend.workspace_scanner import scan_workspace_directory, scan_workspace_files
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
                display_name=f"TIER-DISC.cbl ({len(src.splitlines())}L) — Tiered Discount & Rounding",
                cobol_source=src,
                numbered_lines=_numbered_lines(src),
                inputs_baseline=base_in,
                inputs_invalid=["0.00|10|B", "500.00|10|Z"],
                io_contract="STDIN: AMOUNT|QTY|TIER -> STDOUT: OK|DISC|TAX|FINAL|RULE_TAG or ERR|INVALID_INPUT (exit 1)",
            )
        )

    loan_dir = cfg.fixtures_dir / "loan_amort"
    loan_cbl = loan_dir / "LOAN-AMORT.cbl"
    if loan_cbl.exists():
        src = loan_cbl.read_text(encoding="utf-8")
        base_in = json.loads((loan_dir / "inputs_baseline.json").read_text(encoding="utf-8"))
        inv_in = json.loads((loan_dir / "inputs_invalid.json").read_text(encoding="utf-8"))
        fixtures.append(
            FixtureInfo(
                module_name="LOAN-AMORT",
                display_name=f"LOAN-AMORT.cbl ({len(src.splitlines())}L) — Commercial Loan Amortization & Prepayment",
                cobol_source=src,
                numbered_lines=_numbered_lines(src),
                inputs_baseline=base_in,
                inputs_invalid=inv_in,
                io_contract="STDIN: PRINCIPAL|RATE|TERM_MO|SCORE|TAX_YR|PREPAY_MO|TIER -> STDOUT: OK|PI_MO|ESCROW_MO|TOTAL_MO|PENALTY|YR1_INT|TAGS or ERR|INVALID_INPUT (exit 1)",
            )
        )

    pay_dir = cfg.fixtures_dir / "payroll_calc"
    pay_cbl = pay_dir / "PAYROLL-CALC.cbl"
    if pay_cbl.exists():
        src = pay_cbl.read_text(encoding="utf-8")
        base_in = json.loads((pay_dir / "inputs_baseline.json").read_text(encoding="utf-8"))
        inv_in = json.loads((pay_dir / "inputs_invalid.json").read_text(encoding="utf-8"))
        fixtures.append(
            FixtureInfo(
                module_name="PAYROLL-CALC",
                display_name=f"PAYROLL-CALC.cbl ({len(src.splitlines())}L) — Multi-State Payroll, FICA & Progressive Tax",
                cobol_source=src,
                numbered_lines=_numbered_lines(src),
                inputs_baseline=base_in,
                inputs_invalid=inv_in,
                io_contract="STDIN: RATE|HOURS|STATE|FILING|YTD_GROSS|PCT_401K|DEPENDENTS -> STDOUT: OK|GROSS|OVT|FED_TAX|STATE_TAX|FICA|RET_401K|NET|TAGS or ERR|INVALID_INPUT (exit 1)",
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


def _sse_stream(worker_fn):
    q: queue.Queue[dict[str, Any] | None] = queue.Queue()

    def _runner():
        try:
            worker_fn(lambda ev: q.put(ev))
        except Exception as exc:
            q.put({"type": "error", "message": str(exc)})
        finally:
            q.put(None)

    threading.Thread(target=_runner, daemon=True).start()

    def _gen():
        while True:
            item = q.get()
            if item is None:
                break
            yield f"data: {json.dumps(item)}\n\n"

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/api/run/stream")
def post_run_stream(req: RunRequest):
    if not req.cobol_source or not req.cobol_source.strip():
        raise HTTPException(status_code=400, detail="cobol_source cannot be empty.")

    cfg = get_settings()
    if not req.mock_llm and not cfg.gemini_configured:
        raise HTTPException(
            status_code=400,
            detail="GEMINI_API_KEY is not configured in paritypass/.env. Add your key server-side or run with mock_llm=true.",
        )

    def _work(emit):
        run_full_pipeline(
            module_name=req.module_name.strip() or "CUSTOM-MODULE",
            cobol_source=req.cobol_source,
            custom_inputs=req.custom_inputs,
            run_fuzz=req.run_fuzz,
            mock_llm=req.mock_llm,
            settings=cfg,
            persist=True,
            on_event=emit,
        )

    return _sse_stream(_work)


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


@app.get("/api/workspace/default", response_model=WorkspaceScanReport)
def get_default_workspace() -> WorkspaceScanReport:
    cfg = get_settings()
    return scan_workspace_directory(cfg.fixtures_dir)


@app.post("/api/workspace/scan", response_model=WorkspaceScanReport)
def post_workspace_scan(req: WorkspacePathRequest) -> WorkspaceScanReport:
    cfg = get_settings()
    target = Path(req.directory_path.strip()) if req.directory_path.strip() else cfg.fixtures_dir
    try:
        return scan_workspace_directory(target)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/workspace/scan-upload", response_model=WorkspaceScanReport)
def post_workspace_scan_upload(req: WorkspaceUploadRequest) -> WorkspaceScanReport:
    if not req.files:
        raise HTTPException(status_code=400, detail="No workspace files supplied.")
    entries = [(f.relative_path, f.content) for f in req.files]
    return scan_workspace_files(req.workspace_name, entries)


@app.post("/api/workspace/brief", response_model=WorkspaceBrief)
def post_workspace_brief(req: WorkspaceBriefRequest) -> WorkspaceBrief:
    cfg = get_settings()
    if not req.mock_llm and not cfg.gemini_configured:
        raise HTTPException(
            status_code=400,
            detail="GEMINI_API_KEY is not configured in paritypass/.env. Enable Mock CI Mode or add a key.",
        )
    client = MockGeminiClient() if req.mock_llm else GeminiClient(settings=cfg)
    try:
        return client.summarize_workspace(req.report)
    except GeminiAPIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/api/workspace/run/stream")
def post_workspace_run_stream(req: WorkspaceRunRequest):
    if not req.modules:
        raise HTTPException(status_code=400, detail="No COBOL modules provided for workspace run.")
    cfg = get_settings()
    if not req.mock_llm and not cfg.gemini_configured:
        raise HTTPException(
            status_code=400,
            detail="GEMINI_API_KEY is not configured in paritypass/.env. Enable Mock CI Mode or add a key.",
        )

    def _work(emit):
        total = len(req.modules)
        emit({
            "type": "workspace_start",
            "workspace_name": req.workspace_name,
            "total_modules": total,
        })
        passports: list[dict[str, Any]] = []
        guarded_modules: list[dict[str, Any]] = []

        for idx, mod in enumerate(req.modules, start=1):
            unsupported = scan_unsupported_constructs(mod.cobol_source)
            emit({
                "type": "module_start",
                "index": idx,
                "total": total,
                "module_name": mod.module_name,
                "relative_path": mod.relative_path,
                "loc": len(mod.cobol_source.splitlines()),
            })
            if unsupported:
                guard_info = {
                    "module_name": mod.module_name,
                    "relative_path": mod.relative_path,
                    "status": "GUARDED_EXTERNAL_IO",
                    "unsupported_constructs": unsupported,
                }
                guarded_modules.append(guard_info)
                emit({
                    "type": "module_guarded",
                    "index": idx,
                    "total": total,
                    **guard_info,
                })
                continue

            def _forward_event(ev: dict[str, Any], m_name=mod.module_name, m_idx=idx):
                if ev.get("type") == "complete":
                    return
                emit({"module_name": m_name, "module_index": m_idx, "total_modules": total, **ev})

            pp = run_full_pipeline(
                module_name=mod.module_name,
                cobol_source=mod.cobol_source,
                baseline_inputs=mod.baseline_inputs or None,
                invalid_inputs=mod.invalid_inputs or None,
                run_fuzz=req.run_fuzz,
                mock_llm=req.mock_llm,
                settings=cfg,
                persist=True,
                on_event=_forward_event,
            )
            pp_dict = pp.model_dump()
            passports.append(pp_dict)
            emit({
                "type": "module_done",
                "index": idx,
                "total": total,
                "module_name": mod.module_name,
                "passport": pp_dict,
            })

        emit({
            "type": "workspace_complete",
            "workspace_name": req.workspace_name,
            "total_modules": total,
            "verified_count": sum(1 for p in passports if p.get("status") == "PARITY_VERIFIED_OVER_TESTED_INPUTS"),
            "partial_count": sum(1 for p in passports if p.get("status") != "PARITY_VERIFIED_OVER_TESTED_INPUTS"),
            "guarded_count": len(guarded_modules),
            "passports": passports,
            "guarded_modules": guarded_modules,
        })

    return _sse_stream(_work)


FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_frontend_spa(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API endpoint not found")
        if full_path:
            candidate = (FRONTEND_DIST / full_path).resolve()
            if candidate.is_file() and candidate.is_relative_to(FRONTEND_DIST.resolve()):
                return FileResponse(candidate)
        return FileResponse(FRONTEND_DIST / "index.html")
