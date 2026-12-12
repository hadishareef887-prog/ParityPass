"""Phase 1 Gate tests: verifies real GnuCOBOL execution and boundary precision."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.cobol_runner import is_cobol_available, run_cobol_suite
from backend.config import get_settings


FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def test_gnucobol_compiler_present() -> None:
    cfg = get_settings()
    assert is_cobol_available(cfg), "Real GnuCOBOL (cobc) must be installed and reachable."


def test_inv_fee_exact_oracle_boundaries() -> None:
    source = (FIXTURES / "inv_fee" / "INV-FEE.cbl").read_text(encoding="utf-8")
    cases = [
        ("1000.00|10|S", "OK|0.00|1000.00|NONE", 0),
        ("1000.00|30|S", "OK|0.00|1000.00|NONE", 0),       # critical boundary: days <= 30
        ("1000.00|31|S", "OK|25.00|1025.00|R02", 0),       # critical boundary: days > 30
        ("100.55|35|S", "OK|2.51|103.06|R02", 0),          # ROUNDED half-up: 100.55 * 0.025 = 2.51375 -> 2.51
        ("1000.00|91|S", "OK|40.00|1040.00|R02+R04", 0),   # 25.00 + 15.00 surcharge
        ("2000.00|45|P", "OK|0.00|2000.00|NONE", 0),       # priority boundary <= 45
        ("2000.00|46|P", "OK|30.00|2030.00|R03", 0),       # priority > 45 (1.5%)
        ("1500.00|120|E", "OK|0.00|1500.00|NONE", 0),      # exempt tier ignores escalation
        ("10.00|95|S", "OK|10.00|20.00|R02+R04", 0),       # fee capped at principal amount 10.00
    ]

    comp, results = run_cobol_suite(source, [c[0] for c in cases], program_name="inv_fee_oracle")
    assert comp.success, f"INV-FEE.cbl failed to compile: {comp.stderr}"
    assert len(results) == len(cases)

    for (inp, expected_out, expected_rc), actual in zip(cases, results):
        assert actual.stdout == expected_out, f"Input {inp}: expected {expected_out}, got {actual.stdout}"
        assert actual.exit_code == expected_rc, f"Input {inp}: expected rc={expected_rc}, got {actual.exit_code}"


def test_inv_fee_invalid_inputs() -> None:
    source = (FIXTURES / "inv_fee" / "INV-FEE.cbl").read_text(encoding="utf-8")
    invalid_inputs = json.loads((FIXTURES / "inv_fee" / "inputs_invalid.json").read_text(encoding="utf-8"))

    comp, results = run_cobol_suite(source, invalid_inputs, program_name="inv_fee_invalid")
    assert comp.success, f"INV-FEE.cbl failed to compile: {comp.stderr}"

    for inp, actual in zip(invalid_inputs, results):
        assert actual.stdout == "ERR|INVALID_INPUT", f"Invalid input {inp!r} produced {actual.stdout!r}"
        assert actual.exit_code == 1


def test_tier_disc_truncation_vs_rounded() -> None:
    source = (FIXTURES / "tier_disc" / "TIER-DISC.cbl").read_text(encoding="utf-8")
    # 500.55 * 0.075 = 37.54125 -> truncated (no ROUNDED) = 37.54
    # after = 500.55 - 37.54 = 463.01
    # tax = 463.01 * 0.0825 = 38.198325 -> ROUNDED = 38.20
    # final = 463.01 + 38.20 = 501.21
    # What about 500.50 * 0.075 = 37.5375 -> WITHOUT ROUNDED -> 37.53 (vs ROUNDED 37.54!)
    cases = [
        ("500.50|10|B", "OK|37.53|38.20|501.17|R02M", 0),   # truncation trap: 37.5375 -> 37.53!
        ("499.99|5|B", "OK|9.99|40.43|530.43|R02L", 0),     # 499.99 * 0.02 = 9.9998 -> truncated 9.99; after=490.00; tax=40.43; final=530.43
        ("2000.00|25|G", "OK|390.00|132.83|1742.83|R02H+R03G+R03Q", 0),  # 12% + 5% + 2.5% = 19.5%
        ("0.00|10|B", "ERR|INVALID_INPUT", 1),
        ("500.00|10|Z", "ERR|INVALID_INPUT", 1),
    ]

    comp, results = run_cobol_suite(source, [c[0] for c in cases], program_name="tier_disc_oracle")
    assert comp.success, f"TIER-DISC.cbl failed to compile: {comp.stderr}"

    for (inp, expected_out, expected_rc), actual in zip(cases, results):
        assert actual.stdout == expected_out, f"Input {inp}: expected {expected_out}, got {actual.stdout}"
        assert actual.exit_code == expected_rc
