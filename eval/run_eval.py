"""Repeatable CLI & API evaluation comparing Baseline (Single-Shot Gemini) vs ParityPass."""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# Allow running directly as `python eval/run_eval.py`
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.baseline_runner import run_baseline_eval
from backend.config import Settings, get_settings
from backend.gemini_client import GeminiClient, MockGeminiClient
from backend.passport_builder import run_full_pipeline
from backend.schemas import BaselineComparisonReport, SystemEvalMetrics, TestCase
from backend.test_generator import generate_test_suite


def _load_fixtures(settings: Settings) -> list[dict]:
    fixtures = []
    inv_dir = settings.fixtures_dir / "inv_fee"
    if (inv_dir / "INV-FEE.cbl").exists():
        fixtures.append(
            {
                "module_name": "INV-FEE",
                "cobol_source": (inv_dir / "INV-FEE.cbl").read_text(encoding="utf-8"),
                "baseline_inputs": json.loads((inv_dir / "inputs_baseline.json").read_text(encoding="utf-8")),
                "invalid_inputs": json.loads((inv_dir / "inputs_invalid.json").read_text(encoding="utf-8")),
                "io_contract": "STDIN: AMOUNT|DAYS|TIER -> STDOUT: OK|FEE|TOTAL|RULE_TAG or ERR|INVALID_INPUT (exit 1)",
            }
        )
    tier_dir = settings.fixtures_dir / "tier_disc"
    if (tier_dir / "TIER-DISC.cbl").exists():
        fixtures.append(
            {
                "module_name": "TIER-DISC",
                "cobol_source": (tier_dir / "TIER-DISC.cbl").read_text(encoding="utf-8"),
                "baseline_inputs": json.loads((tier_dir / "inputs_baseline.json").read_text(encoding="utf-8")),
                "invalid_inputs": ["0.00|10|B", "-10.00|5|B", "500.00|0|B", "500.00|10|Z", "bad|10|B"],
                "io_contract": "STDIN: AMOUNT|QTY|TIER -> STDOUT: OK|DISC|TAX|FINAL|RULE_TAG or ERR|INVALID_INPUT (exit 1)",
            }
        )
    return fixtures


def render_eval_markdown(report: BaselineComparisonReport) -> str:
    lines = [
        "# ParityPass Evaluation Report — Baseline vs ParityPass",
        "",
        f"- **Generated At:** `{report.generated_at}`",
        f"- **Execution Mode:** `{report.execution_mode}`",
        f"- **Active Model:** `{report.active_model or 'N/A'}`",
        f"- **Cost & API Note:** {report.cost_note}",
        "",
        "> **Epistemic Honesty Notice:** Finite differential verification tests behavior only over the generated & baseline inputs below. Passing 100% of tested inputs does not constitute a formal proof of equivalence for arbitrary inputs.",
        "",
        "## Side-by-Side Comparison (Every Run Reported)",
        "",
        "| Module | System | Compiled | Parity (Pass/Total) | Parity % | Branch Cov % (Method) | Traced Rules | Mismatches Caught | Repairs | Unresolved | Wall Time (s) | Calls / Retries | Tokens (In/Out) | Notes |",
        "|--------|--------|----------|---------------------|----------|-----------------------|--------------|-------------------|---------|------------|---------------|-----------------|-----------------|-------|",
    ]

    for r in report.rows:
        cov_label = f"{r.branch_coverage_pct:.1f}% ({r.coverage_method})"
        note = (r.failure_note or "Clean pass over tested suite").replace("|", "/")
        lines.append(
            f"| `{r.module_name}` | {r.system} | {'Yes' if r.compile_success else 'No'} | "
            f"{r.passed_count}/{r.total_count} | {r.parity_rate_pct:.1f}% | {cov_label} | "
            f"{r.traced_rules}/{r.total_rules} | {r.mismatches_detected} | {r.repair_attempts} | "
            f"{r.unresolved_failures} | {r.wall_time_s:.2f} | {r.gemini_api_calls} / {r.retry_count} | "
            f"{r.prompt_tokens}/{r.output_tokens} | {note} |"
        )

    lines.append("")
    return "\n".join(lines)


def run_evaluation(
    mock_llm: bool = False,
    run_fuzz: bool = True,
    settings: Settings | None = None,
) -> BaselineComparisonReport:
    cfg = settings or get_settings()
    if not mock_llm and not cfg.gemini_configured:
        raise RuntimeError(
            "GEMINI_API_KEY is not configured in paritypass/.env. "
            "Set GEMINI_API_KEY for live Gemini evaluation, or pass --mock-llm for offline CI testing."
        )

    execution_mode = "mock_offline_ci" if mock_llm else "live_gemini"
    active_model = (
        MockGeminiClient().discover_active_model()
        if mock_llm
        else GeminiClient(settings=cfg).discover_active_model()
    )

    fixtures = _load_fixtures(cfg)
    rows: list[SystemEvalMetrics] = []

    for fx in fixtures:
        t0 = time.perf_counter()
        passport = run_full_pipeline(
            module_name=fx["module_name"],
            cobol_source=fx["cobol_source"],
            run_fuzz=run_fuzz,
            mock_llm=mock_llm,
            baseline_inputs=fx["baseline_inputs"],
            invalid_inputs=fx["invalid_inputs"],
            settings=cfg,
            persist=True,
        )
        pp_wall = round(time.perf_counter() - t0, 2)

        # Build the exact same TestCase list used by ParityPass so Baseline is evaluated on identical inputs
        if passport.test_results:
            eval_cases = [
                TestCase(
                    case_id=r.case_id,
                    input_data=r.input_data,
                    category=r.category if r.category in ("baseline", "boundary", "rounding", "generated", "invalid", "custom") else "custom",  # type: ignore[arg-type]
                    rationale=r.rationale,
                )
                for r in passport.test_results
            ]
        else:
            eval_cases = generate_test_suite(
                ledger=passport.rule_ledger,
                baseline_inputs=fx["baseline_inputs"],
                invalid_inputs=fx["invalid_inputs"],
                run_fuzz=run_fuzz,
            )

        total_rules = len(passport.rule_ledger.rules)
        traced_rules = sum(1 for m in passport.traceability_matrix if m.java_start_line > 0)
        mismatches_caught = (
            len(passport.repair_history)
            if passport.repair_history
            else (passport.total_count - passport.passed_count)
        )
        unresolved = passport.total_count - passport.passed_count

        pp_note = passport.error_detail
        if not pp_note and unresolved > 0:
            pp_note = f"{unresolved} unresolved failure(s) after {passport.repairs_applied} repair attempt(s)"

        pp_row = SystemEvalMetrics(
            system="ParityPass (Verified)",
            module_name=fx["module_name"],
            compile_success=passport.status != "API_ERROR" and passport.status != "COBOL_COMPILE_FAILED" and bool(passport.final_java_code),
            passed_count=passport.passed_count,
            total_count=passport.total_count,
            parity_rate_pct=passport.parity_rate_pct,
            branch_coverage_pct=passport.coverage.branch_coverage_pct,
            line_coverage_pct=passport.coverage.line_coverage_pct,
            coverage_method=passport.coverage.coverage_method,
            traced_rules=traced_rules,
            total_rules=total_rules,
            mismatches_detected=mismatches_caught,
            repair_attempts=passport.repairs_applied,
            unresolved_failures=unresolved,
            wall_time_s=pp_wall,
            gemini_api_calls=len(passport.gemini_calls),
            prompt_tokens=sum(c.prompt_tokens for c in passport.gemini_calls),
            output_tokens=sum(c.output_tokens for c in passport.gemini_calls),
            retry_count=passport.total_retries,
            failure_note=pp_note,
        )

        base_row = run_baseline_eval(
            module_name=fx["module_name"],
            cobol_source=fx["cobol_source"],
            io_contract=fx["io_contract"],
            test_cases=eval_cases,
            total_rules_in_module=total_rules,
            mock_llm=mock_llm,
            settings=cfg,
        )
        rows.extend([base_row, pp_row])

    report = BaselineComparisonReport(
        generated_at=datetime.now(timezone.utc).isoformat(),
        execution_mode=execution_mode,  # type: ignore[arg-type]
        active_model=active_model,
        cost_note=(
            "Offline deterministic CI mode (--mock-llm): zero live Gemini API calls billed."
            if mock_llm
            else f"Live Gemini API execution using {active_model} (Google AI Studio free/metered tier; exact token counts reported)."
        ),
        rows=rows,
    )

    cfg.eval_reports_dir.mkdir(parents=True, exist_ok=True)
    (cfg.eval_reports_dir / "eval_latest.json").write_text(report.model_dump_json(indent=2), encoding="utf-8")
    (cfg.eval_reports_dir / "EVAL_REPORT.md").write_text(render_eval_markdown(report), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="ParityPass Evaluation: Baseline vs ParityPass")
    parser.add_argument("--mock-llm", action="store_true", help="Run deterministic offline CI mock mode instead of live Gemini.")
    parser.add_argument("--no-fuzz", action="store_true", help="Disable seeded property-fuzzed inputs.")
    args = parser.parse_args()

    try:
        report = run_evaluation(mock_llm=args.mock_llm, run_fuzz=not args.no_fuzz)
    except Exception as exc:
        print(f"[ParityPass Eval Error] {exc}", file=sys.stderr)
        return 1

    print(render_eval_markdown(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
