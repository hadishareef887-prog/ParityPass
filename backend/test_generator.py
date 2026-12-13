"""Deterministic test suite generator combining baseline, boundary, rounding, fuzzed, invalid, and custom inputs."""

from __future__ import annotations

import random
import re
from typing import Iterable

from backend.schemas import InputFieldSpec, RuleLedger, TestCase


def _extract_numeric_thresholds(ledger: RuleLedger) -> list[float]:
    values: list[float] = []
    for field in ledger.input_fields:
        values.extend(field.thresholds)
    for rule in ledger.rules:
        for text in [*rule.thresholds, *rule.edge_cases, rule.description]:
            for match in re.findall(r"\b\d+(?:\.\d+)?\b", text):
                try:
                    val = float(match)
                    if 0 <= val <= 1_000_000:
                        values.append(val)
                except ValueError:
                    pass
    return sorted(set(values))


def _format_decimal(val: float) -> str:
    return f"{val:.2f}"


def generate_test_suite(
    ledger: RuleLedger,
    baseline_inputs: Iterable[str] = (),
    invalid_inputs: Iterable[str] = (),
    custom_inputs: Iterable[str] = (),
    run_fuzz: bool = True,
    seed: int = 42,
    fuzz_count: int = 28,
) -> list[TestCase]:
    """Generate a deterministic, deduplicated test suite grounded in the Rule Ledger."""
    cases: list[TestCase] = []
    seen: set[str] = set()
    counter = 1

    def _add(raw_input: str, category: str, rationale: str) -> None:
        nonlocal counter
        cleaned = raw_input.strip()
        if not cleaned or cleaned in seen:
            return
        seen.add(cleaned)
        cases.append(
            TestCase(
                case_id=f"TC-{counter:03d}",
                input_data=cleaned,
                category=category,  # type: ignore[arg-type]
                rationale=rationale,
            )
        )
        counter += 1

    # 1. Baseline inputs
    for idx, inp in enumerate(baseline_inputs, start=1):
        _add(inp, "baseline", f"Baseline fixture input #{idx}")

    # 2. Boundary & rounding cases driven by Rule Ledger input_fields + thresholds
    fields = ledger.input_fields
    if len(fields) == 3:
        f0, f1, f2 = fields[0], fields[1], fields[2]
        f0_vals = [10.00, 100.00, 500.00, 1000.00, 2000.00]
        for t in f0.thresholds:
            if t > 1:
                f0_vals.extend([round(t - 0.01, 2), round(t, 2), round(t + 0.01, 2)])
        f0_vals = sorted(set(v for v in f0_vals if v > 0))

        # Integer second field (e.g., DAYS or QTY)
        int_thresholds = [int(t) for t in f1.thresholds if t >= 0]
        if not int_thresholds:
            # Scan ledger text for common thresholds
            all_nums = [int(x) for x in _extract_numeric_thresholds(ledger) if x.is_integer() and 1 <= x <= 365]
            int_thresholds = all_nums or [30, 45, 90]
        f1_vals: list[int] = [0 if (f1.min_value or 0) <= 0 else 1, 1]
        for t in int_thresholds:
            if t > 0:
                f1_vals.extend([max(0, t - 1), t, t + 1])
        f1_vals = sorted(set(v for v in f1_vals if v >= (f1.min_value or 0)))

        tiers = f2.allowed_values or (["S", "P", "E"] if "INV" in ledger.program_name.upper() else ["B", "S", "G"])

        # Systematic boundary sweep around integer thresholds (e.g., 29, 30, 31; 44, 45, 46; 89, 90, 91)
        for tier in tiers:
            for iv in f1_vals:
                amt = f0_vals[min(2, len(f0_vals) - 1)]
                _add(
                    f"{_format_decimal(amt)}|{iv}|{tier}",
                    "boundary",
                    f"Threshold boundary sweep for {f1.name}={iv}, {f2.name}={tier}",
                )

        # Decimal threshold sweep (e.g., 499.99, 500.00, 500.01, 1999.99, 2000.00, 2000.01)
        for t in f0.thresholds:
            for delta in (-0.01, 0.0, 0.01):
                val = round(t + delta, 2)
                if val > 0:
                    mid_iv = f1_vals[len(f1_vals) // 2]
                    _add(
                        f"{_format_decimal(val)}|{mid_iv}|{tiers[0]}",
                        "boundary",
                        f"Amount threshold boundary {t} ({delta:+.2f})",
                    )

        # Fee cap / extreme boundary
        _add(f"10.00|{max(f1_vals)}|{tiers[0]}", "boundary", "Small principal + high escalation boundary (tests fee cap)")
        _add(f"9999999.99|{max(f1_vals)}|{tiers[0]}", "boundary", "PIC 9(7)V99 upper numeric bound")

        # 3. Decimal rounding / truncation trap cases (.005, .015, .50, .55, .99)
        rounding_amts = [100.55, 100.20, 200.50, 333.33, 500.50, 500.55, 755.55, 999.99]
        sample_iv = max(f1_vals) if f1_vals else 35
        for amt in rounding_amts:
            for tier in tiers[:2]:
                _add(
                    f"{_format_decimal(amt)}|{sample_iv}|{tier}",
                    "rounding",
                    f"Decimal rounding/truncation trap ({amt:.2f} * rate)",
                )

        # 4. Seeded property/fuzz cases (seed=42)
        if run_fuzz:
            rng = random.Random(seed)
            min_amt = max(1.0, float(f0.min_value or 1.0))
            max_amt = min(50000.0, float(f0.max_value or 50000.0))
            min_i = int(f1.min_value if f1.min_value is not None else 0)
            max_i = int(min(365, f1.max_value or 365))
            for idx in range(fuzz_count):
                amt = round(rng.uniform(min_amt, max_amt), 2)
                iv = rng.randint(min_i, max_i)
                tier = rng.choice(tiers)
                _add(
                    f"{_format_decimal(amt)}|{iv}|{tier}",
                    "generated",
                    f"Seeded property case (seed={seed}, #{idx + 1})",
                )
    else:
        # Multi-field (e.g., 7-field LOAN-AMORT / PAYROLL-CALC) deterministic boundaries + fuzz
        def _default_val(field: InputFieldSpec) -> str:
            if field.field_type == "enum" and field.allowed_values:
                return field.allowed_values[0]
            if field.field_type == "integer":
                lo = int(field.min_value if field.min_value is not None else 0)
                hi = int(field.max_value if field.max_value is not None else max(lo + 10, 100))
                mid = (lo + hi) // 2
                if field.thresholds:
                    mid = int(field.thresholds[len(field.thresholds) // 2])
                return str(max(lo, min(hi, mid)))
            if field.field_type == "decimal":
                lo = float(field.min_value if field.min_value is not None else 1.0)
                hi = float(field.max_value if field.max_value is not None else max(lo + 100.0, 1000.0))
                mid = round((lo + hi) / 2.0, 2)
                if field.thresholds:
                    mid = float(field.thresholds[len(field.thresholds) // 2])
                return _format_decimal(max(lo, min(hi, mid)))
            return "SAMPLE"

        anchor_parts: list[str] = []
        if cases and "|" in cases[0].input_data:
            cand = [p.strip() for p in cases[0].input_data.split("|")]
            if len(cand) == len(fields):
                anchor_parts = cand
        if not anchor_parts:
            anchor_parts = [_default_val(f) for f in fields]

        # Sweep every field's thresholds, bounds, and enums individually around the valid anchor
        for f_idx, field in enumerate(fields):
            if field.field_type == "enum":
                for val in field.allowed_values:
                    mutated = list(anchor_parts)
                    mutated[f_idx] = val
                    _add("|".join(mutated), "boundary", f"Enum sweep {field.name}={val}")
            elif field.field_type == "integer":
                lo = int(field.min_value if field.min_value is not None else 0)
                hi = int(field.max_value if field.max_value is not None else 9999)
                sweep_vals = {lo, hi}
                for t in field.thresholds:
                    ti = int(round(t))
                    for d in (-1, 0, 1):
                        if lo <= ti + d <= hi:
                            sweep_vals.add(ti + d)
                for iv in sorted(sweep_vals):
                    mutated = list(anchor_parts)
                    mutated[f_idx] = str(iv)
                    _add("|".join(mutated), "boundary", f"Integer threshold/bound {field.name}={iv}")
            elif field.field_type == "decimal":
                lo = float(field.min_value if field.min_value is not None else 0.0)
                hi = float(field.max_value if field.max_value is not None else 999999.99)
                sweep_vals = {round(lo, 2), round(hi, 2)}
                for t in field.thresholds:
                    for d in (-0.01, 0.0, 0.01):
                        v = round(float(t) + d, 2)
                        if lo <= v <= hi:
                            sweep_vals.add(v)
                for dv in sorted(sweep_vals):
                    mutated = list(anchor_parts)
                    mutated[f_idx] = _format_decimal(dv)
                    _add("|".join(mutated), "rounding" if (int(round(dv * 100)) % 10 != 0) else "boundary", f"Decimal threshold/bound {field.name}={dv:.2f}")

        if run_fuzz and fields:
            rng = random.Random(seed)
            for idx in range(min(16, fuzz_count)):
                parts: list[str] = []
                for field in fields:
                    if field.field_type == "enum" and field.allowed_values:
                        parts.append(rng.choice(field.allowed_values))
                    elif field.field_type == "integer":
                        lo = int(field.min_value if field.min_value is not None else 0)
                        hi = int(min(500, field.max_value if field.max_value is not None else 200))
                        parts.append(str(rng.randint(lo, max(lo, hi))))
                    else:
                        lo = max(1.0, float(field.min_value if field.min_value is not None else 1.0))
                        hi = float(min(250000.0, field.max_value if field.max_value is not None else 5000.0))
                        parts.append(f"{rng.uniform(lo, max(lo + 1.0, hi)):.2f}")
                if parts:
                    _add("|".join(parts), "generated", f"Multi-field seeded property case #{idx + 1}")

    # 5. Invalid / malformed cases
    if invalid_inputs:
        effective_invalids = list(invalid_inputs)
    elif len(fields) == 3:
        effective_invalids = [
            "0.00|15|S",
            "-50.00|15|S",
            "1000.00|-1|S",
            "1000.00|30|X",
            "abc|30|S",
            "1000.00|30.5|S",
            "1000.00|30",
            "1000.00|30|S|EXTRA",
        ]
    else:
        n_f = max(1, len(fields))
        bad_row = "|".join(["abc"] * n_f)
        short_row = "|".join(["10"] * max(1, n_f - 1))
        long_row = "|".join(["10"] * (n_f + 1))
        neg_row = "|".join(["-1"] * n_f)
        effective_invalids = [bad_row, short_row, long_row, neg_row]

    for inp in effective_invalids:
        _add(inp, "invalid", "Invalid / malformed input guard verification")

    # 6. User-supplied custom inputs
    for idx, inp in enumerate(custom_inputs, start=1):
        _add(inp, "custom", f"User-supplied custom input #{idx}")

    return cases
