"""Fair Baseline Runner: Single-Shot Gemini COBOL->Java translation without Rule Ledger, boundary generation, or bounded repair."""

from __future__ import annotations

import time
from pathlib import Path

from backend.cobol_runner import run_cobol_suite
from backend.config import Settings, get_settings
from backend.gemini_client import GeminiAPIError, GeminiClient, MockGeminiClient
from backend.java_runner import run_java_suite
from backend.parity_engine import _evaluate_pairings
from backend.schemas import SystemEvalMetrics, TestCase


def run_baseline_eval(
    module_name: str,
    cobol_source: str,
    io_contract: str,
    test_cases: list[TestCase],
    total_rules_in_module: int,
    mock_llm: bool = False,
    settings: Settings | None = None,
) -> SystemEvalMetrics:
    """Run single-shot baseline translation and evaluate on the exact same COBOL oracle & test cases."""
    cfg = settings or get_settings()
    llm_client = MockGeminiClient(inject_initial_bug=True) if mock_llm else GeminiClient(settings=cfg)

    t0 = time.perf_counter()
    try:
        translation, metrics = llm_client.translate_baseline_single_shot(cobol_source, io_contract)
    except GeminiAPIError as exc:
        wall_s = round(time.perf_counter() - t0, 2)
        return SystemEvalMetrics(
            system="Baseline (Single-Shot Gemini)",
            module_name=module_name,
            compile_success=False,
            passed_count=0,
            total_count=len(test_cases),
            parity_rate_pct=0.0,
            branch_coverage_pct=0.0,
            line_coverage_pct=0.0,
            coverage_method="unavailable",
            traced_rules=0,
            total_rules=total_rules_in_module,
            mismatches_detected=0,
            repair_attempts=0,
            unresolved_failures=len(test_cases),
            wall_time_s=wall_s,
            gemini_api_calls=1,
            prompt_tokens=exc.metrics.prompt_tokens,
            output_tokens=exc.metrics.output_tokens,
            retry_count=exc.metrics.retry_count,
            failure_note=f"Gemini API error: {exc}",
        )

    inputs = [tc.input_data for tc in test_cases]
    cobol_comp, cobol_execs = run_cobol_suite(cobol_source, inputs, program_name=module_name, settings=cfg)
    if not cobol_comp.success:
        wall_s = round(time.perf_counter() - t0, 2)
        return SystemEvalMetrics(
            system="Baseline (Single-Shot Gemini)",
            module_name=module_name,
            compile_success=False,
            passed_count=0,
            total_count=len(test_cases),
            parity_rate_pct=0.0,
            branch_coverage_pct=0.0,
            line_coverage_pct=0.0,
            coverage_method="unavailable",
            traced_rules=0,
            total_rules=total_rules_in_module,
            mismatches_detected=0,
            repair_attempts=0,
            unresolved_failures=len(test_cases),
            wall_time_s=wall_s,
            gemini_api_calls=1,
            prompt_tokens=metrics.prompt_tokens,
            output_tokens=metrics.output_tokens,
            retry_count=metrics.retry_count,
            failure_note=f"COBOL compile failed: {cobol_comp.stderr}",
        )

    j_comp, j_execs, coverage = run_java_suite(translation.java_code, inputs, collect_coverage=True, settings=cfg)
    paired = _evaluate_pairings(test_cases, cobol_execs, j_comp.success, j_comp.stderr, j_execs)
    passed = sum(1 for r in paired if r.matched)
    total = len(paired)
    unresolved = total - passed
    wall_s = round(time.perf_counter() - t0, 2)

    failure_note = None
    if not j_comp.success:
        failure_note = f"Java compile failed: {j_comp.stderr[:220]}"
    elif unresolved > 0:
        first_fail = next(r for r in paired if not r.matched)
        failure_note = f"Silent behavioral mismatch on {unresolved}/{total} cases (e.g. {first_fail.input_data})"

    return SystemEvalMetrics(
        system="Baseline (Single-Shot Gemini)",
        module_name=module_name,
        compile_success=j_comp.success,
        passed_count=passed,
        total_count=total,
        parity_rate_pct=round((passed / total) * 100.0, 2) if total > 0 else 0.0,
        branch_coverage_pct=coverage.branch_coverage_pct,
        line_coverage_pct=coverage.line_coverage_pct,
        coverage_method=coverage.coverage_method,
        traced_rules=0,  # Single-shot baseline produces no Rule Ledger or @rule line traceability
        total_rules=total_rules_in_module,
        mismatches_detected=0,  # Baseline performs zero differential verification during translation
        repair_attempts=0,
        unresolved_failures=unresolved,
        wall_time_s=wall_s,
        gemini_api_calls=1,
        prompt_tokens=metrics.prompt_tokens,
        output_tokens=metrics.output_tokens,
        retry_count=metrics.retry_count,
        failure_note=failure_note,
    )
