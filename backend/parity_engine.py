"""Differential Parity Engine & Counterexample-Guided Bounded Repair Loop (MAX_REPAIRS = 3)."""

from __future__ import annotations

import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from backend.cobol_runner import CobolCompileResult, CobolExecResult, run_cobol_binary, run_cobol_suite
from backend.config import Settings, get_settings
from backend.gemini_client import GeminiAPIError, build_rule_line_map, number_cobol_lines
from backend.java_runner import JavaExecResult, run_java_suite
from backend.schemas import (
    CoverageReport,
    GeminiCallMetrics,
    ParityRunResult,
    RepairAttempt,
    RuleLedger,
    RuleLineMapping,
    TestCase,
)

MAX_REPAIRS = 3

_CATEGORY_PRIORITY = {
    "baseline": 0,
    "boundary": 1,
    "rounding": 2,
    "invalid": 3,
    "custom": 4,
    "generated": 5,
}


@dataclass
class ParityEngineOutcome:
    cobol_compiled: bool
    cobol_compile_error: str
    initial_java_code: str
    final_java_code: str
    final_compiled: bool
    final_compile_error: str
    results: list[ParityRunResult]
    passed_count: int
    total_count: int
    coverage: CoverageReport
    repairs_applied: int
    repair_history: list[RepairAttempt] = field(default_factory=list)
    gemini_calls: list[GeminiCallMetrics] = field(default_factory=list)
    traceability_matrix: list[RuleLineMapping] = field(default_factory=list)
    status: str = "PARTIAL_OR_UNRESOLVED"
    error_detail: str | None = None


def compare_outputs(cobol_res: CobolExecResult, java_res: JavaExecResult) -> tuple[bool, str | None]:
    if cobol_res.timed_out:
        return False, f"COBOL timed out ({cobol_res.stderr})"
    if java_res.timed_out:
        return False, f"Java timed out ({java_res.stderr})"
    if cobol_res.stdout != java_res.stdout:
        return False, f"STDOUT mismatch: COBOL={cobol_res.stdout!r} vs Java={java_res.stdout!r}"
    if cobol_res.exit_code != java_res.exit_code:
        return False, f"Exit code mismatch: COBOL={cobol_res.exit_code} vs Java={java_res.exit_code}"
    return True, None


def select_minimal_counterexample(results: list[ParityRunResult]) -> ParityRunResult | None:
    failures = [r for r in results if not r.matched]
    if not failures:
        return None
    return min(
        failures,
        key=lambda r: (_CATEGORY_PRIORITY.get(r.category, 99), len(r.input_data), r.case_id),
    )


def _evaluate_pairings(
    test_cases: list[TestCase],
    cobol_results: list[CobolExecResult],
    java_compiled: bool,
    java_compile_err: str,
    java_results: list[JavaExecResult],
) -> list[ParityRunResult]:
    paired: list[ParityRunResult] = []
    for idx, tc in enumerate(test_cases):
        c_res = cobol_results[idx]
        if not java_compiled:
            paired.append(
                ParityRunResult(
                    case_id=tc.case_id,
                    input_data=tc.input_data,
                    category=tc.category,
                    cobol_output=c_res.stdout,
                    cobol_exit_code=c_res.exit_code,
                    java_output="COMPILE_ERROR",
                    java_exit_code=-1,
                    matched=False,
                    cobol_ms=c_res.duration_ms,
                    java_ms=0.0,
                    mismatch_reason=f"Java compilation failed: {java_compile_err[:240]}",
                    rationale=tc.rationale,
                )
            )
            continue

        j_res = java_results[idx]
        ok, reason = compare_outputs(c_res, j_res)
        paired.append(
            ParityRunResult(
                case_id=tc.case_id,
                input_data=tc.input_data,
                category=tc.category,
                cobol_output=c_res.stdout,
                cobol_exit_code=c_res.exit_code,
                java_output=j_res.stdout,
                java_exit_code=j_res.exit_code,
                matched=ok,
                cobol_ms=c_res.duration_ms,
                java_ms=j_res.duration_ms,
                mismatch_reason=reason,
                rationale=tc.rationale,
            )
        )
    return paired


def run_differential_parity(
    cobol_source: str,
    initial_java_code: str,
    rule_ledger: RuleLedger,
    test_cases: list[TestCase],
    llm_client,
    program_name: str = "module",
    max_repairs: int = MAX_REPAIRS,
    settings: Settings | None = None,
    on_event: Callable[[dict[str, Any]], None] | None = None,
    cobol_precompiled: tuple[CobolCompileResult, Path] | None = None,
) -> ParityEngineOutcome:
    """Compile and execute COBOL (oracle) vs Java, running bounded repair on failures."""
    cfg = settings or get_settings()
    inputs = [tc.input_data for tc in test_cases]
    numbered_cobol = number_cobol_lines(cobol_source)

    def _emit(ev: dict[str, Any]) -> None:
        if on_event is not None:
            on_event(ev)

    with tempfile.TemporaryDirectory(prefix="paritypass_engine_") as tmp:
        tmp_path = Path(tmp)
        cobol_dir = tmp_path / "cobol"
        cobol_comp, cobol_execs = run_cobol_suite(
            cobol_source,
            inputs,
            program_name=program_name,
            work_dir=cobol_dir,
            settings=cfg,
        )

        if not cobol_comp.success:
            return ParityEngineOutcome(
                cobol_compiled=False,
                cobol_compile_error=cobol_comp.stderr or "COBOL compilation failed",
                initial_java_code=initial_java_code,
                final_java_code=initial_java_code,
                final_compiled=False,
                final_compile_error="",
                results=[],
                passed_count=0,
                total_count=len(test_cases),
                coverage=CoverageReport(coverage_method="unavailable"),
                repairs_applied=0,
                traceability_matrix=build_rule_line_map(initial_java_code, rule_ledger),
                status="COBOL_COMPILE_FAILED",
                error_detail=cobol_comp.stderr,
            )

        _emit({
            "type": "log",
            "stage": 3,
            "message": f"GnuCOBOL oracle executed {len(cobol_execs)} baseline/boundary/fuzz inputs ({cobol_comp.compile_ms}ms compile).",
        })

        def _run_java_streaming(attempt_num: int, java_src: str, work_sub: Path):
            total_n = len(test_cases)
            pass_counter = 0
            fail_counter = 0
            batch_buffer: list[dict[str, Any]] = []
            batch_stride = max(1, min(4, total_n // 12 or 1))

            def _on_case(done_cnt: int, tot_cnt: int, idx: int, j_res: JavaExecResult) -> None:
                nonlocal pass_counter, fail_counter
                tc = test_cases[idx]
                c_res = cobol_execs[idx]
                ok, reason = compare_outputs(c_res, j_res)
                if ok:
                    pass_counter += 1
                else:
                    fail_counter += 1
                batch_buffer.append({
                    "case_id": tc.case_id,
                    "input_data": tc.input_data,
                    "category": tc.category,
                    "cobol_output": c_res.stdout,
                    "java_output": j_res.stdout,
                    "matched": ok,
                    "mismatch_reason": reason,
                })
                if len(batch_buffer) >= batch_stride or done_cnt == tot_cnt or not ok:
                    _emit({
                        "type": "test_progress",
                        "attempt": attempt_num,
                        "completed": done_cnt,
                        "total": tot_cnt,
                        "passed": pass_counter,
                        "failed": fail_counter,
                        "cases": list(batch_buffer),
                    })
                    batch_buffer.clear()

            j_comp, j_execs, cov = run_java_suite(
                java_src,
                inputs,
                work_dir=work_sub,
                collect_coverage=True,
                settings=cfg,
                on_case_done=_on_case if on_event is not None else None,
            )
            _emit({
                "type": "java_compile",
                "attempt": attempt_num,
                "success": j_comp.success,
                "compile_ms": j_comp.compile_ms,
                "stderr": "" if j_comp.success else j_comp.stderr[:400],
            })
            return j_comp, j_execs, cov

        current_java = initial_java_code
        attempt_dir = tmp_path / "java_attempt_0"
        j_comp, j_execs, coverage = _run_java_streaming(0, current_java, attempt_dir)
        paired = _evaluate_pairings(test_cases, cobol_execs, j_comp.success, j_comp.stderr, j_execs)
        passed = sum(1 for r in paired if r.matched)
        total = len(paired)

        repair_history: list[RepairAttempt] = []
        gemini_calls: list[GeminiCallMetrics] = []
        repairs_used = 0

        while (not j_comp.success or passed < total) and repairs_used < max_repairs:
            repairs_used += 1
            ce = select_minimal_counterexample(paired)
            counterexample_payload = {
                "compile_error": None if j_comp.success else j_comp.stderr,
                "failing_input": ce.input_data if ce else None,
                "category": ce.category if ce else None,
                "cobol_output": ce.cobol_output if ce else None,
                "cobol_exit_code": ce.cobol_exit_code if ce else None,
                "java_output": ce.java_output if ce else None,
                "java_exit_code": ce.java_exit_code if ce else None,
                "mismatch_reason": ce.mismatch_reason if ce else None,
                "total_failing_cases": total - passed,
            }
            ce_label = f"counterexample {ce.input_data}" if ce else "mismatch"
            _emit({
                "type": "stage",
                "step": 4,
                "status": "active",
                "message": f"Repair attempt {repairs_used}/{max_repairs}: fixing {'javac error' if not j_comp.success else ce_label}...",
            })
            _emit({
                "type": "repair_started",
                "attempt": repairs_used,
                "max_repairs": max_repairs,
                "counterexample_input": ce.input_data if ce else None,
                "cobol_output": ce.cobol_output if ce else "",
                "java_output_before": ce.java_output if ce else "",
                "compile_error_before": "" if j_comp.success else j_comp.stderr[:300],
            })

            try:
                repair_resp, repair_metrics = llm_client.repair_java(
                    numbered_cobol,
                    rule_ledger,
                    current_java,
                    counterexample_payload,
                )
                gemini_calls.append(repair_metrics)
                candidate_java = repair_resp.repaired_java_code
                root_cause = repair_resp.root_cause
            except GeminiAPIError as exc:
                gemini_calls.append(exc.metrics)
                repair_history.append(
                    RepairAttempt(
                        attempt_number=repairs_used,
                        counterexample_input=ce.input_data if ce else None,
                        cobol_output=ce.cobol_output if ce else "",
                        java_output_before=ce.java_output if ce else "",
                        compile_error_before="" if j_comp.success else j_comp.stderr,
                        root_cause=f"Repair API call failed: {exc}",
                        repaired_java_code=current_java,
                        compiled_after=j_comp.success,
                        passed_after=passed,
                        total_after=total,
                        status="API_ERROR",
                        metrics=exc.metrics,
                    )
                )
                _emit({
                    "type": "repair_done",
                    "attempt": repairs_used,
                    "status": "API_ERROR",
                    "passed": passed,
                    "total": total,
                    "root_cause": f"Repair API call failed: {exc}",
                })
                break

            current_java = candidate_java
            updated_trace = build_rule_line_map(current_java, rule_ledger)
            _emit({
                "type": "java_code",
                "attempt": repairs_used,
                "java_code": current_java,
                "traceability_matrix": [m.model_dump() for m in updated_trace],
                "root_cause": root_cause,
            })
            next_dir = tmp_path / f"java_attempt_{repairs_used}"
            j_comp, j_execs, coverage = _run_java_streaming(repairs_used, current_java, next_dir)
            paired = _evaluate_pairings(test_cases, cobol_execs, j_comp.success, j_comp.stderr, j_execs)
            passed = sum(1 for r in paired if r.matched)

            attempt_status = (
                "FIXED_ALL"
                if (j_comp.success and passed == total)
                else ("COMPILE_FAILED" if not j_comp.success else "PARTIAL_PROGRESS")
            )
            _emit({
                "type": "repair_done",
                "attempt": repairs_used,
                "status": attempt_status,
                "passed": passed,
                "total": total,
                "compiled_after": j_comp.success,
                "root_cause": root_cause,
            })
            repair_history.append(
                RepairAttempt(
                    attempt_number=repairs_used,
                    counterexample_input=ce.input_data if ce else None,
                    cobol_output=ce.cobol_output if ce else "",
                    java_output_before=ce.java_output if ce else "",
                    compile_error_before="" if j_comp.success else j_comp.stderr,
                    root_cause=root_cause,
                    repaired_java_code=current_java,
                    compiled_after=j_comp.success,
                    passed_after=passed,
                    total_after=total,
                    status=attempt_status,
                    metrics=repair_metrics,
                )
            )

            if j_comp.success and passed == total:
                break

        final_status = (
            "PARITY_VERIFIED_OVER_TESTED_INPUTS"
            if (j_comp.success and total > 0 and passed == total)
            else "PARTIAL_OR_UNRESOLVED"
        )

        return ParityEngineOutcome(
            cobol_compiled=True,
            cobol_compile_error="",
            initial_java_code=initial_java_code,
            final_java_code=current_java,
            final_compiled=j_comp.success,
            final_compile_error=j_comp.stderr,
            results=paired,
            passed_count=passed,
            total_count=total,
            coverage=coverage,
            repairs_applied=len(repair_history),
            repair_history=repair_history,
            gemini_calls=gemini_calls,
            traceability_matrix=build_rule_line_map(current_java, rule_ledger),
            status=final_status,
        )
