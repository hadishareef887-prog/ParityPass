"""Behavior Passport builder, persistence, and human review re-verification."""

from __future__ import annotations

import difflib
import json
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from backend.cobol_runner import compile_cobol, run_cobol_suite
from backend.config import Settings, get_settings
from backend.gemini_client import (
    GeminiAPIError,
    GeminiClient,
    MockGeminiClient,
    build_rule_line_map,
    number_cobol_lines,
    scan_unsupported_constructs,
)
from backend.java_runner import run_java_suite
from backend.parity_engine import ParityEngineOutcome, _evaluate_pairings, run_differential_parity
from backend.schemas import (
    EPISTEMIC_DISCLAIMER,
    BehaviorPassport,
    CoverageReport,
    GeminiCallMetrics,
    HumanReview,
    ReviewRequest,
    RuleLedger,
    TestCase,
)
from backend.test_generator import generate_test_suite


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def build_unified_diff(initial_java: str, final_java: str) -> str:
    diff_lines = list(
        difflib.unified_diff(
            initial_java.splitlines(),
            final_java.splitlines(),
            fromfile="ParityTarget_initial.java",
            tofile="ParityTarget_final.java",
            lineterm="",
        )
    )
    return "\n".join(diff_lines) if diff_lines else "(No changes between initial and final Java candidate)"


def build_residual_risks(
    outcome: ParityEngineOutcome,
    ledger: RuleLedger,
    unsupported_constructs: list[str],
) -> list[str]:
    risks: list[str] = []
    for construct in unsupported_constructs:
        risks.append(f"Unsupported construct outside local batch oracle: {construct}")

    if not outcome.cobol_compiled:
        risks.append(f"COBOL compilation failed: {outcome.cobol_compile_error}")
        return risks

    if not outcome.final_compiled:
        risks.append(f"Final Java compilation failed: {outcome.final_compile_error}")

    failing = [r for r in outcome.results if not r.matched]
    if failing:
        sample = "; ".join(f"{r.input_data} ({r.mismatch_reason})" for r in failing[:5])
        risks.append(f"{len(failing)}/{outcome.total_count} tested case(s) remain mismatched: {sample}")

    if outcome.coverage.uncovered_branches:
        preview = "; ".join(outcome.coverage.uncovered_branches[:4])
        extra = f" (+{len(outcome.coverage.uncovered_branches) - 4} more)" if len(outcome.coverage.uncovered_branches) > 4 else ""
        risks.append(f"Uncovered Java branches ({outcome.coverage.coverage_method}): {preview}{extra}")

    for unc in ledger.uncertainties:
        if unc and unc not in risks:
            risks.append(f"Analyzer uncertainty: {unc}")

    risks.append("Finite test suite scope: passing differential checks do not constitute a formal equivalence proof.")
    return risks


def build_behavior_passport(
    module_name: str,
    cobol_source: str,
    ledger: RuleLedger,
    outcome: ParityEngineOutcome,
    gemini_calls: list[GeminiCallMetrics],
    execution_mode: str,
    active_model: str,
    passport_id: str | None = None,
) -> BehaviorPassport:
    pid = passport_id or f"PP-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    unsupported = list(dict.fromkeys([*ledger.unsupported_constructs, *scan_unsupported_constructs(cobol_source)]))
    all_calls = [*gemini_calls, *outcome.gemini_calls]
    total_tokens = sum(c.total_tokens for c in all_calls)
    total_latency_ms = round(sum(c.latency_ms for c in all_calls), 2)
    total_retries = sum(c.retry_count for c in all_calls)
    parity_pct = round((outcome.passed_count / outcome.total_count) * 100.0, 2) if outcome.total_count > 0 else 0.0

    return BehaviorPassport(
        passport_id=pid,
        created_at=_utc_now_iso(),
        module_name=module_name,
        execution_mode=execution_mode,  # type: ignore[arg-type]
        active_model=active_model,
        status=outcome.status,  # type: ignore[arg-type]
        cobol_source=cobol_source,
        initial_java_code=outcome.initial_java_code,
        final_java_code=outcome.final_java_code,
        code_diff=build_unified_diff(outcome.initial_java_code, outcome.final_java_code),
        rule_ledger=ledger,
        traceability_matrix=outcome.traceability_matrix,
        test_results=outcome.results,
        passed_count=outcome.passed_count,
        total_count=outcome.total_count,
        parity_rate_pct=parity_pct,
        coverage=outcome.coverage,
        repairs_applied=outcome.repairs_applied,
        repair_history=outcome.repair_history,
        gemini_calls=all_calls,
        total_tokens=total_tokens,
        total_latency_ms=total_latency_ms,
        total_retries=total_retries,
        unsupported_constructs=unsupported,
        residual_risks=build_residual_risks(outcome, ledger, unsupported),
        epistemic_disclaimer=EPISTEMIC_DISCLAIMER,
        review=HumanReview(),
        error_detail=outcome.error_detail,
    )


def save_passport(passport: BehaviorPassport, passports_dir: Path) -> Path:
    passports_dir.mkdir(parents=True, exist_ok=True)
    out_path = passports_dir / f"{passport.passport_id}.json"
    out_path.write_text(passport.model_dump_json(indent=2), encoding="utf-8")
    return out_path


def load_passport(passport_id: str, passports_dir: Path) -> BehaviorPassport:
    # Prevent path traversal
    safe_id = Path(passport_id).name
    target = passports_dir / f"{safe_id}.json"
    if not target.exists():
        raise FileNotFoundError(f"Passport '{safe_id}' not found.")
    return BehaviorPassport.model_validate_json(target.read_text(encoding="utf-8"))


def list_passports(passports_dir: Path) -> list[BehaviorPassport]:
    if not passports_dir.exists():
        return []
    items: list[BehaviorPassport] = []
    for p in sorted(passports_dir.glob("*.json"), key=lambda f: f.stat().st_mtime, reverse=True):
        try:
            items.append(BehaviorPassport.model_validate_json(p.read_text(encoding="utf-8")))
        except Exception:
            continue
    return items


def _load_fixture_inputs(module_name: str, settings: Settings) -> tuple[list[str], list[str]]:
    name_upper = module_name.upper()
    folder_map = {
        "INV-FEE": "inv_fee",
        "INV": "inv_fee",
        "TIER-DISC": "tier_disc",
        "TIER": "tier_disc",
        "LOAN-AMORT": "loan_amort",
        "LOAN": "loan_amort",
        "PAYROLL-CALC": "payroll_calc",
        "PAYROLL": "payroll_calc",
    }
    sub = folder_map.get(name_upper)
    if not sub:
        for key, folder in folder_map.items():
            if key in name_upper:
                sub = folder
                break
    if not sub and settings.fixtures_dir.exists():
        for cbl in settings.fixtures_dir.rglob("*.cbl"):
            if cbl.stem.upper() == name_upper:
                sub_dir = cbl.parent
                base_f = sub_dir / "inputs_baseline.json"
                inv_f = sub_dir / "inputs_invalid.json"
                baseline = json.loads(base_f.read_text(encoding="utf-8")) if base_f.exists() else []
                invalid = json.loads(inv_f.read_text(encoding="utf-8")) if inv_f.exists() else []
                return baseline, invalid
        return [], []
    base_f = settings.fixtures_dir / sub / "inputs_baseline.json"
    inv_f = settings.fixtures_dir / sub / "inputs_invalid.json"
    baseline = json.loads(base_f.read_text(encoding="utf-8")) if base_f.exists() else []
    invalid = json.loads(inv_f.read_text(encoding="utf-8")) if inv_f.exists() else []
    return baseline, invalid


def run_full_pipeline(
    module_name: str,
    cobol_source: str,
    custom_inputs: list[str] | None = None,
    run_fuzz: bool = True,
    mock_llm: bool = False,
    baseline_inputs: list[str] | None = None,
    invalid_inputs: list[str] | None = None,
    settings: Settings | None = None,
    persist: bool = True,
    on_event: Callable[[dict[str, Any]], None] | None = None,
) -> BehaviorPassport:
    cfg = settings or get_settings()
    llm_client = MockGeminiClient(inject_initial_bug=True) if mock_llm else GeminiClient(settings=cfg)
    execution_mode = "mock_offline_ci" if mock_llm else "live_gemini"
    numbered_cobol = number_cobol_lines(cobol_source)

    def _emit(ev: dict[str, Any]) -> None:
        if on_event is not None:
            on_event(ev)

    fix_base, fix_inv = _load_fixture_inputs(module_name, cfg)
    eff_baseline = baseline_inputs if baseline_inputs is not None else fix_base
    eff_invalid = invalid_inputs if invalid_inputs is not None else fix_inv
    static_unsupported = scan_unsupported_constructs(cobol_source)

    # Stage 0: Compile COBOL first so oracle readiness & syntax errors surface immediately
    _emit({
        "type": "stage",
        "step": 0,
        "status": "active",
        "message": f"Compiling {module_name} ({len(cobol_source.splitlines())} lines) with GnuCOBOL...",
    })
    with tempfile.TemporaryDirectory(prefix="paritypass_cobol_pre_") as pre_tmp:
        cobol_pre = compile_cobol(cobol_source, Path(pre_tmp), program_name=module_name, settings=cfg)
    if not cobol_pre.success:
        _emit({
            "type": "stage",
            "step": 0,
            "status": "error",
            "message": f"GnuCOBOL compilation failed: {cobol_pre.stderr[:220]}",
        })
        err_ledger = RuleLedger(
            program_name=module_name,
            summary="COBOL oracle failed to compile before translation.",
            io_contract="",
            unsupported_constructs=static_unsupported,
        )
        outcome = ParityEngineOutcome(
            cobol_compiled=False,
            cobol_compile_error=cobol_pre.stderr or "COBOL compilation failed",
            initial_java_code="",
            final_java_code="",
            final_compiled=False,
            final_compile_error="",
            results=[],
            passed_count=0,
            total_count=0,
            coverage=CoverageReport(coverage_method="unavailable"),
            repairs_applied=0,
            status="COBOL_COMPILE_FAILED",
            error_detail=cobol_pre.stderr,
        )
        passport = build_behavior_passport(
            module_name=module_name,
            cobol_source=cobol_source,
            ledger=err_ledger,
            outcome=outcome,
            gemini_calls=[],
            execution_mode=execution_mode,
            active_model=cfg.gemini_model or "",
        )
        if persist:
            save_passport(passport, cfg.passports_dir)
        _emit({"type": "complete", "passport": passport.model_dump()})
        return passport

    _emit({
        "type": "stage",
        "step": 0,
        "status": "done",
        "message": f"Compiled {module_name}.cbl via GnuCOBOL in {cobol_pre.compile_ms}ms.",
    })

    gemini_calls: list[GeminiCallMetrics] = []
    failed_stage = 1
    try:
        active_model = llm_client.discover_active_model()
        _emit({
            "type": "stage",
            "step": 1,
            "status": "active",
            "message": f"Extracting plain-English Rule Ledger via {active_model}...",
        })
        ledger, m1 = llm_client.extract_rule_ledger(numbered_cobol, program_name=module_name)
        active_model = m1.model or active_model
        gemini_calls.append(m1)
        _emit({
            "type": "rule_ledger",
            "active_model": active_model,
            "rule_ledger": ledger.model_dump(),
            "latency_ms": m1.latency_ms,
            "tokens": m1.total_tokens,
        })
        _emit({
            "type": "stage",
            "step": 1,
            "status": "done",
            "message": f"Extracted {len(ledger.rules)} rules via {active_model} ({m1.latency_ms:.0f}ms, {m1.total_tokens} tokens).",
        })

        failed_stage = 2
        _emit({
            "type": "stage",
            "step": 2,
            "status": "active",
            "message": f"Translating {module_name} to Java 21 BigDecimal via {active_model}...",
        })
        translation, m2 = llm_client.translate_to_java(numbered_cobol, ledger, ledger.io_contract)
        active_model = m2.model or active_model
        gemini_calls.append(m2)
        _emit({
            "type": "java_code",
            "attempt": 0,
            "java_code": translation.java_code,
            "traceability_matrix": [m.model_dump() for m in translation.rule_line_map],
            "latency_ms": m2.latency_ms,
            "tokens": m2.total_tokens,
        })
        _emit({
            "type": "stage",
            "step": 2,
            "status": "done",
            "message": f"Generated initial ParityTarget.java ({len(translation.java_code.splitlines())} lines, {m2.latency_ms:.0f}ms).",
        })
    except GeminiAPIError as exc:
        gemini_calls.append(exc.metrics)
        empty_ledger = RuleLedger(
            program_name=module_name,
            summary="Rule extraction or translation failed due to Gemini API error.",
            io_contract="",
            unsupported_constructs=static_unsupported,
        )
        outcome = ParityEngineOutcome(
            cobol_compiled=True,
            cobol_compile_error="",
            initial_java_code="",
            final_java_code="",
            final_compiled=False,
            final_compile_error="",
            results=[],
            passed_count=0,
            total_count=0,
            coverage=CoverageReport(coverage_method="unavailable"),
            repairs_applied=0,
            status="API_ERROR",
            error_detail=str(exc),
        )
        passport = build_behavior_passport(
            module_name=module_name,
            cobol_source=cobol_source,
            ledger=empty_ledger,
            outcome=outcome,
            gemini_calls=gemini_calls,
            execution_mode=execution_mode,
            active_model=exc.metrics.model or cfg.gemini_model or "",
        )
        if persist:
            save_passport(passport, cfg.passports_dir)
        _emit({"type": "stage", "step": failed_stage, "status": "error", "message": str(exc)})
        _emit({"type": "complete", "passport": passport.model_dump()})
        return passport

    suite = generate_test_suite(
        ledger=ledger,
        baseline_inputs=eff_baseline,
        invalid_inputs=eff_invalid,
        custom_inputs=custom_inputs or [],
        run_fuzz=run_fuzz,
    )
    _emit({
        "type": "stage",
        "step": 3,
        "status": "active",
        "message": f"Running {len(suite)} differential inputs against GnuCOBOL vs Java 21...",
    })

    outcome = run_differential_parity(
        cobol_source=cobol_source,
        initial_java_code=translation.java_code,
        rule_ledger=ledger,
        test_cases=suite,
        llm_client=llm_client,
        program_name=module_name,
        settings=cfg,
        on_event=on_event,
    )
    _emit({
        "type": "stage",
        "step": 3,
        "status": "done",
        "message": f"Dual parity finished: {outcome.passed_count}/{outcome.total_count} passed.",
    })
    _emit({
        "type": "stage",
        "step": 4,
        "status": "done",
        "message": (
            f"Completed {outcome.repairs_applied} bounded repair attempt(s)."
            if outcome.repairs_applied > 0
            else "Zero mismatches detected — repair loop skipped."
        ),
    })

    _emit({
        "type": "stage",
        "step": 5,
        "status": "active",
        "message": "Packaging JaCoCo coverage, residual risks & Behavior Passport...",
    })
    passport = build_behavior_passport(
        module_name=module_name,
        cobol_source=cobol_source,
        ledger=ledger,
        outcome=outcome,
        gemini_calls=gemini_calls,
        execution_mode=execution_mode,
        active_model=active_model,
    )
    if persist:
        save_passport(passport, cfg.passports_dir)
    _emit({
        "type": "stage",
        "step": 5,
        "status": "done",
        "message": f"Issued Behavior Passport {passport.passport_id} ({passport.parity_rate_pct}%).",
    })
    _emit({"type": "complete", "passport": passport.model_dump()})
    return passport


def apply_human_review(
    passport_id: str,
    req: ReviewRequest,
    settings: Settings | None = None,
) -> BehaviorPassport:
    cfg = settings or get_settings()
    passport = load_passport(passport_id, cfg.passports_dir)

    if req.action == "EDIT":
        if not req.edited_java_code or not req.edited_java_code.strip():
            raise ValueError("edited_java_code must be provided when action is EDIT.")

        edited_code = req.edited_java_code
        # Re-run full parity suite against COBOL oracle with the human-edited Java!
        test_cases = [
            TestCase(
                case_id=r.case_id,
                input_data=r.input_data,
                category=r.category if r.category in ("baseline", "boundary", "rounding", "generated", "invalid", "custom") else "custom",  # type: ignore[arg-type]
                rationale=r.rationale,
            )
            for r in passport.test_results
        ]
        inputs = [tc.input_data for tc in test_cases]
        cobol_comp, cobol_execs = run_cobol_suite(passport.cobol_source, inputs, program_name=passport.module_name, settings=cfg)
        if not cobol_comp.success:
            raise RuntimeError(f"COBOL oracle failed during re-verification: {cobol_comp.stderr}")

        j_comp, j_execs, coverage = run_java_suite(edited_code, inputs, collect_coverage=True, settings=cfg)
        paired = _evaluate_pairings(test_cases, cobol_execs, j_comp.success, j_comp.stderr, j_execs)
        passed = sum(1 for r in paired if r.matched)
        total = len(paired)

        outcome = ParityEngineOutcome(
            cobol_compiled=True,
            cobol_compile_error="",
            initial_java_code=passport.initial_java_code,
            final_java_code=edited_code,
            final_compiled=j_comp.success,
            final_compile_error=j_comp.stderr,
            results=paired,
            passed_count=passed,
            total_count=total,
            coverage=coverage,
            repairs_applied=passport.repairs_applied,
            repair_history=passport.repair_history,
            traceability_matrix=build_rule_line_map(edited_code, passport.rule_ledger),
            status="PARITY_VERIFIED_OVER_TESTED_INPUTS" if (j_comp.success and total > 0 and passed == total) else "PARTIAL_OR_UNRESOLVED",
        )

        passport.final_java_code = edited_code
        passport.code_diff = build_unified_diff(passport.initial_java_code, edited_code)
        passport.traceability_matrix = outcome.traceability_matrix
        passport.test_results = paired
        passport.passed_count = passed
        passport.total_count = total
        passport.parity_rate_pct = round((passed / total) * 100.0, 2) if total > 0 else 0.0
        passport.coverage = coverage
        passport.status = outcome.status  # type: ignore[assignment]
        passport.residual_risks = build_residual_risks(outcome, passport.rule_ledger, passport.unsupported_constructs)
        passport.review = HumanReview(
            status="EDITED",
            reviewer_name=req.reviewer_name.strip(),
            notes=req.notes.strip(),
            reviewed_at=_utc_now_iso(),
            edited_java_applied=True,
        )
    elif req.action == "APPROVE":
        passport.review = HumanReview(
            status="APPROVED",
            reviewer_name=req.reviewer_name.strip(),
            notes=req.notes.strip(),
            reviewed_at=_utc_now_iso(),
            edited_java_applied=passport.review.edited_java_applied,
        )
    else:
        passport.review = HumanReview(
            status="REJECTED",
            reviewer_name=req.reviewer_name.strip(),
            notes=req.notes.strip(),
            reviewed_at=_utc_now_iso(),
            edited_java_applied=passport.review.edited_java_applied,
        )

    save_passport(passport, cfg.passports_dir)
    return passport
