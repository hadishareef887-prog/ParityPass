"""Phase 4 Gate tests: counterexample detection & bounded repair loop (MAX_REPAIRS = 3)."""

from __future__ import annotations

from pathlib import Path

from backend.gemini_client import MockGeminiClient, build_rule_line_map
from backend.parity_engine import MAX_REPAIRS, run_differential_parity
from backend.schemas import GeminiCallMetrics, JavaRepairResponse
from backend.test_generator import generate_test_suite


FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def test_parity_engine_catches_days_30_bug_and_repairs() -> None:
    cobol_source = (FIXTURES / "inv_fee" / "INV-FEE.cbl").read_text(encoding="utf-8")
    mock = MockGeminiClient(inject_initial_bug=True)
    ledger, _ = mock.extract_rule_ledger(cobol_source, "INV-FEE")
    initial_tr, _ = mock.translate_to_java(cobol_source, ledger, ledger.io_contract)

    # Confirm initial Java actually contains the classic off-by-one bug `days >= 30`
    assert "days >= 30" in initial_tr.java_code

    suite = generate_test_suite(
        ledger,
        baseline_inputs=["1000.00|10|S", "1000.00|30|S", "1000.00|31|S", "1000.00|91|S"],
        run_fuzz=False,
    )

    outcome = run_differential_parity(
        cobol_source=cobol_source,
        initial_java_code=initial_tr.java_code,
        rule_ledger=ledger,
        test_cases=suite,
        llm_client=mock,
        program_name="INV-FEE",
    )

    assert outcome.cobol_compiled is True
    assert outcome.final_compiled is True
    assert outcome.repairs_applied == 1
    assert outcome.repair_history[0].counterexample_input == "1000.00|30|S"
    assert outcome.repair_history[0].cobol_output == "OK|0.00|1000.00|NONE"
    assert outcome.repair_history[0].java_output_before == "OK|25.00|1025.00|R02"
    assert outcome.passed_count == outcome.total_count
    assert outcome.status == "PARITY_VERIFIED_OVER_TESTED_INPUTS"
    assert outcome.coverage.coverage_method == "jacoco_bytecode"
    assert outcome.coverage.branch_coverage_pct > 0.0


class _StubbornUnfixableMock(MockGeminiClient):
    """Always returns an unfixed Java version to verify MAX_REPAIRS = 3 termination."""

    def repair_java(self, cobol_source_numbered, rule_ledger, current_java, counterexample):
        repaired = self._inv_fee_java(buggy=True)
        resp = JavaRepairResponse(
            root_cause="Unresolved mock repair attempt",
            repaired_java_code=repaired,
            rule_line_map=build_rule_line_map(repaired, rule_ledger),
        )
        metrics = GeminiCallMetrics(operation="repair_java", model="mock-offline-ci", latency_ms=5.0)
        return resp, metrics


def test_parity_engine_halts_cleanly_at_max_repairs_3() -> None:
    cobol_source = (FIXTURES / "inv_fee" / "INV-FEE.cbl").read_text(encoding="utf-8")
    mock = _StubbornUnfixableMock(inject_initial_bug=True)
    ledger, _ = mock.extract_rule_ledger(cobol_source, "INV-FEE")
    initial_tr, _ = mock.translate_to_java(cobol_source, ledger, ledger.io_contract)

    suite = generate_test_suite(
        ledger,
        baseline_inputs=["1000.00|30|S", "1000.00|31|S"],
        run_fuzz=False,
    )[:5]

    outcome = run_differential_parity(
        cobol_source=cobol_source,
        initial_java_code=initial_tr.java_code,
        rule_ledger=ledger,
        test_cases=suite,
        llm_client=mock,
        program_name="INV-FEE",
    )

    assert outcome.repairs_applied == MAX_REPAIRS
    assert len(outcome.repair_history) == 3
    assert [a.attempt_number for a in outcome.repair_history] == [1, 2, 3]
    assert outcome.status == "PARTIAL_OR_UNRESOLVED"
    assert outcome.passed_count < outcome.total_count
