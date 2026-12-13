"""Resilient Google Gemini API client using google-genai SDK.

Handles:
- Model discovery via client.models.list() (never hardcodes deprecated models)
- Bounded exponential backoff (2s -> 4s -> 8s + jitter) for 429, 503, timeout, bad JSON
- Server-side key isolation (never logs or leaks GEMINI_API_KEY)
- Token, retry, and latency instrumentation on every call
"""

from __future__ import annotations

import json
import random
import re
import time
import types as pytypes
from typing import Callable, TypeVar, get_args, get_origin

from google import genai
from google.genai import types
from pydantic import BaseModel, ValidationError

from backend.config import Settings, get_settings
from backend.schemas import (
    GeminiCallMetrics,
    InputFieldSpec,
    JavaRepairResponse,
    JavaTranslation,
    RuleItem,
    RuleLedger,
    RuleLineMapping,
    WorkspaceBrief,
    WorkspaceScanReport,
)

T = TypeVar("T", bound=BaseModel)

MAX_RETRIES = 3
DEFAULT_BACKOFF_DELAYS = (2.0, 4.0, 8.0)


class GeminiAPIError(RuntimeError):
    """Structured error raised when Gemini API fails after bounded retries."""

    def __init__(self, message: str, metrics: GeminiCallMetrics, status_code: int | None = None):
        super().__init__(message)
        self.metrics = metrics
        self.status_code = status_code


def number_cobol_lines(cobol_source: str) -> str:
    lines = cobol_source.splitlines()
    return "\n".join(f"{idx:03d}: {line}" for idx, line in enumerate(lines, start=1))


def scan_unsupported_constructs(cobol_source: str) -> list[str]:
    """Deterministically scan COBOL source for constructs outside local batch execution."""
    found: list[str] = []
    # Strip full-line comments before scanning
    active_lines = [
        ln for ln in cobol_source.splitlines()
        if not ln.lstrip().startswith("*>") and not (len(ln) >= 7 and ln[6:7] in ("*", "/"))
    ]
    code_upper = "\n".join(active_lines).upper()

    patterns = [
        (r"\bEXEC\s+SQL\b", "EXEC SQL embedded database call (requires external DB runtime)"),
        (r"\bEXEC\s+CICS\b", "EXEC CICS transaction command (requires CICS runtime)"),
        (r"\bCALL\s+['\"A-Z0-9_-]+", "External CALL subprogram invocation"),
        (r"\bSELECT\s+[A-Z0-9_-]+\s+ASSIGN\s+TO\b", "File I/O ASSIGN clause (external dataset dependency)"),
        (r"\bCOPY\s+[A-Z0-9_-]+", "COPYBOOK external include"),
    ]
    for pattern, label in patterns:
        if re.search(pattern, code_upper):
            found.append(label)
    return found


def build_rule_line_map(java_code: str, ledger: RuleLedger) -> list[RuleLineMapping]:
    """Build exact Rule ID <-> COBOL line <-> Java line mappings from @rule comments."""
    java_lines = java_code.splitlines()
    rule_lookup = {r.rule_id.upper(): r for r in ledger.rules}
    occurrences: dict[str, list[int]] = {}

    tag_pattern = re.compile(r"@rule\s+(R-?\d+[A-Z0-9_-]*)", re.IGNORECASE)
    for line_no, line in enumerate(java_lines, start=1):
        for match in tag_pattern.finditer(line):
            raw_id = match.group(1).upper()
            norm_id = raw_id if raw_id.startswith("R-") else f"R-{raw_id[1:]}"
            occurrences.setdefault(norm_id, []).append(line_no)

    mappings: list[RuleLineMapping] = []
    for rule in ledger.rules:
        rid = rule.rule_id.upper()
        norm_id = rid if rid.startswith("R-") else f"R-{rid[1:]}"
        lines_for_rule = occurrences.get(norm_id) or occurrences.get(rid) or []
        if lines_for_rule:
            j_start = min(lines_for_rule)
            # Extend block heuristically until next @rule or closing brace within ~12 lines
            j_end = max(lines_for_rule)
            for idx in range(j_end, min(len(java_lines), j_end + 12)):
                nxt = java_lines[idx]
                if idx + 1 > j_end and "@rule" in nxt.lower():
                    break
                j_end = idx + 1
                if nxt.strip() == "}":
                    break
        else:
            j_start, j_end = 0, 0

        mappings.append(
            RuleLineMapping(
                rule_id=rule.rule_id,
                cobol_start_line=rule.start_line,
                cobol_end_line=rule.end_line,
                java_start_line=j_start,
                java_end_line=j_end,
            )
        )
    return mappings


def _extract_status_code(exc: Exception) -> int | None:
    for attr in ("status_code", "code"):
        val = getattr(exc, attr, None)
        if isinstance(val, int):
            return val
    text = str(exc)
    for code in (429, 503, 504, 500, 408, 401, 403, 404):
        if str(code) in text:
            return code
    return None


def _is_retryable_exception(exc: Exception) -> bool:
    if isinstance(exc, (TimeoutError, json.JSONDecodeError, ValidationError)):
        return True
    code = _extract_status_code(exc)
    if code in (408, 429, 500, 502, 503, 504):
        return True
    msg = str(exc).upper()
    return any(
        token in msg
        for token in ("RESOURCE_EXHAUSTED", "RATE LIMIT", "TOO MANY REQUESTS", "UNAVAILABLE", "TIMEOUT", "TIMED OUT", "DEADLINE_EXCEEDED")
    )


def _strip_code_fences(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[A-Za-z0-9_-]*\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def _extract_json_payload(text: str) -> str:
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE).strip()
    cleaned = _strip_code_fences(cleaned)
    if cleaned.startswith("{") and cleaned.endswith("}"):
        return cleaned
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        return cleaned[start : end + 1]
    return cleaned


def _unwrap_optional(ann):
    origin = get_origin(ann)
    if origin is pytypes.UnionType or str(origin) == "typing.Union":
        args = [a for a in get_args(ann) if a is not type(None)]
        return args[0] if len(args) == 1 else ann
    return ann


def _coerce_nulls_for_schema(obj, schema_cls):
    if not isinstance(obj, dict) or not hasattr(schema_cls, "model_fields"):
        return obj
    coerced = dict(obj)
    for fname, field_info in schema_cls.model_fields.items():
        ann = _unwrap_optional(field_info.annotation)
        origin = get_origin(ann)
        val = coerced.get(fname)
        if val is None:
            raw_origin = get_origin(field_info.annotation)
            is_nullable = (raw_origin is pytypes.UnionType or str(raw_origin) == "typing.Union") and type(None) in get_args(field_info.annotation)
            if origin is list:
                coerced[fname] = []
            elif ann is str and not is_nullable:
                coerced[fname] = ""
        elif ann is int and isinstance(val, list) and val:
            pick = val[-1] if "end" in fname else val[0]
            try:
                coerced[fname] = int(pick)
            except (TypeError, ValueError):
                pass
        elif ann is int and isinstance(val, str):
            try:
                coerced[fname] = int(float(val.strip()))
            except ValueError:
                pass
        elif origin is list and isinstance(val, list):
            item_args = get_args(ann)
            item_cls = item_args[0] if item_args else None
            if item_cls and hasattr(item_cls, "model_fields"):
                coerced[fname] = [_coerce_nulls_for_schema(it, item_cls) for it in val]
            elif item_cls is str:
                coerced[fname] = [str(it) for it in val if it is not None]
        elif hasattr(ann, "model_fields") and isinstance(val, dict):
            coerced[fname] = _coerce_nulls_for_schema(val, ann)
    return coerced


def _parse_and_validate_json(raw_text: str, schema_cls: type[T]) -> T:
    payload = _extract_json_payload(raw_text)
    loaded = json.loads(payload)
    coerced = _coerce_nulls_for_schema(loaded, schema_cls)
    return schema_cls.model_validate(coerced)


def _sanitize_error_message(exc: Exception, api_key: str) -> str:
    msg = f"{type(exc).__name__}: {exc}"
    if api_key:
        msg = msg.replace(api_key, "***REDACTED***")
    return msg[:500]


class GeminiClient:
    """Official google-genai client with discovery, structured outputs, and bounded retries."""

    def __init__(
        self,
        settings: Settings | None = None,
        client_factory: Callable[[str], object] | None = None,
        backoff_delays: tuple[float, ...] = DEFAULT_BACKOFF_DELAYS,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.settings = settings or get_settings()
        self._client_factory = client_factory
        self._client = None
        self._discovered_model: str | None = None
        self._candidate_models: list[str] | None = None
        self._failed_models: set[str] = set()
        self._backoff_delays = backoff_delays
        self._sleep_fn = sleep_fn

    def _get_client(self):
        if self._client is not None:
            return self._client
        if not self.settings.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY is not configured in .env")
        if self._client_factory is not None:
            self._client = self._client_factory(self.settings.gemini_api_key)
        else:
            timeout_ms = (
                self.settings.gemini_timeout_ms
                if self.settings.gemini_timeout_ms > 0
                else 45000
            )
            self._client = genai.Client(
                api_key=self.settings.gemini_api_key,
                http_options=types.HttpOptions(
                    timeout=timeout_ms,
                    retry_options=types.HttpRetryOptions(attempts=1),
                ),
            )
        return self._client

    def discover_candidate_models(self, force_refresh: bool = False) -> list[str]:
        """Return ordered generateContent-capable Gemini models (preferred first, healthy fallbacks next)."""
        if self._candidate_models is not None and not force_refresh:
            return list(self._candidate_models)

        if not self.settings.gemini_api_key:
            return [self.settings.gemini_model] if self.settings.gemini_model else []

        client = self._get_client()
        available: list[str] = []
        try:
            for m in client.models.list():
                name = getattr(m, "name", "") or ""
                actions = getattr(m, "supported_actions", None) or getattr(m, "supported_generation_methods", None) or []
                actions_str = " ".join(str(a).lower() for a in actions)
                if "gemini" in name.lower() and (not actions or "generatecontent" in actions_str):
                    available.append(name)
        except Exception:
            if self.settings.gemini_model:
                self._candidate_models = [self.settings.gemini_model]
                return list(self._candidate_models)
            raise

        excluded_substrings = (
            "tts",
            "image",
            "nano-banana",
            "deep-research",
            "embedding",
            "robotics",
            "computer-use",
            "native-audio",
            "-live",
            "customtools",
        )
        priority_patterns = [
            "gemini-3.1-flash-lite",
            "gemini-3.5-flash-lite",
            "gemini-4-hydrogen",
            "gemini-3.8-flash",
            "gemini-3.6-flash",
            "gemini-3.7-flash",
            "gemini-3.5-flash",
            "gemini-2.5-flash",
            "gemini-2.5-pro",
        ]

        ordered: list[str] = []
        if self.settings.gemini_model:
            preferred = self.settings.gemini_model
            pref_short = preferred.replace("models/", "")
            matched_pref = next(
                (c for c in available if c == preferred or c.replace("models/", "") == pref_short),
                preferred,
            )
            ordered.append(matched_pref)

        for pat in priority_patterns:
            for candidate in available:
                cand_l = candidate.lower()
                if pat in cand_l and not any(ex in cand_l for ex in excluded_substrings):
                    if candidate not in ordered:
                        ordered.append(candidate)

        for candidate in available:
            cand_l = candidate.lower()
            if not any(ex in cand_l for ex in excluded_substrings) and candidate not in ordered:
                ordered.append(candidate)

        if not ordered:
            raise RuntimeError("No generateContent-capable Gemini models returned by client.models.list().")

        self._candidate_models = ordered
        return list(ordered)

    def discover_active_model(self, force_refresh: bool = False) -> str:
        """Validate or discover the active Gemini model (preserving any working fallback model)."""
        if self._discovered_model and not force_refresh and self._discovered_model not in self._failed_models:
            return self._discovered_model

        if not self.settings.gemini_api_key:
            return self.settings.gemini_model or ""

        candidates = self.discover_candidate_models(force_refresh=force_refresh)
        for cand in candidates:
            if cand not in self._failed_models:
                self._discovered_model = cand
                return cand
        self._discovered_model = candidates[0]
        return self._discovered_model

    def _is_failover_eligible(self, exc: Exception) -> bool:
        if _is_retryable_exception(exc):
            return True
        code = _extract_status_code(exc)
        if code in (404, 400):
            return True
        msg = str(exc).upper()
        return "NOT_FOUND" in msg or "NO LONGER AVAILABLE" in msg

    def _call_structured(
        self,
        operation: str,
        prompt: str,
        schema_cls: type[T],
        system_instruction: str,
    ) -> tuple[T, GeminiCallMetrics]:
        if not self.settings.gemini_api_key:
            metrics = GeminiCallMetrics(
                operation=operation,
                model="",
                success=False,
                error_message="GEMINI_API_KEY is missing. Set it in paritypass/.env.",
            )
            raise GeminiAPIError(metrics.error_message or "Missing API key", metrics, status_code=401)

        client = self._get_client()
        candidates = self.discover_candidate_models()
        ordered_candidates = [c for c in candidates if c not in self._failed_models] or list(candidates)
        if self._discovered_model and self._discovered_model in ordered_candidates:
            ordered_candidates = [
                self._discovered_model,
                *[c for c in ordered_candidates if c != self._discovered_model],
            ]

        t_start = time.perf_counter()
        last_exc: Exception | None = None
        last_model = ordered_candidates[0]
        retries_used = 0

        # Preserve full exponential backoff on single-model setups (and unit tests);
        # when multiple Gemini models exist, allow 1 quick retry before failing over.
        single_model_mode = len(ordered_candidates) <= 1

        for idx, model_name in enumerate(ordered_candidates):
            last_model = model_name
            max_model_attempts = (MAX_RETRIES + 1) if single_model_mode else 2
            switched_away = False

            for attempt in range(max_model_attempts):
                try:
                    use_zero_think = (
                        self._client_factory is None
                        and operation in ("extract_rule_ledger", "summarize_workspace")
                        and ("3.1" in model_name.lower() or "2.5-flash" in model_name.lower())
                    )
                    gen_cfg = types.GenerateContentConfig(
                        system_instruction=system_instruction,
                        response_mime_type="application/json",
                        response_schema=schema_cls,
                        temperature=0.1,
                        thinking_config=types.ThinkingConfig(thinking_budget=0) if use_zero_think else None,
                    )
                    response = client.models.generate_content(
                        model=model_name,
                        contents=prompt,
                        config=gen_cfg,
                    )
                    raw_text = getattr(response, "text", None) or ""
                    if not raw_text.strip():
                        raise ValueError("Empty response text returned by Gemini API.")
                    parsed = schema_cls.model_validate_json(_strip_code_fences(raw_text))

                    usage = getattr(response, "usage_metadata", None)
                    prompt_tokens = int(getattr(usage, "prompt_token_count", 0) or 0)
                    output_tokens = int(getattr(usage, "candidates_token_count", 0) or 0)
                    total_tokens = int(getattr(usage, "total_token_count", 0) or (prompt_tokens + output_tokens))

                    self._discovered_model = model_name
                    metrics = GeminiCallMetrics(
                        operation=operation,
                        model=model_name,
                        latency_ms=round((time.perf_counter() - t_start) * 1000.0, 2),
                        prompt_tokens=prompt_tokens,
                        output_tokens=output_tokens,
                        total_tokens=total_tokens,
                        retry_count=retries_used,
                        success=True,
                    )
                    return parsed, metrics

                except Exception as exc:
                    last_exc = exc
                    code = _extract_status_code(exc)

                    # Invalid credentials / auth errors must fail immediately across Gemini models
                    if code in (401, 403):
                        break

                    has_fallback = idx + 1 < len(ordered_candidates)
                    if code == 404 or "NOT_FOUND" in str(exc).upper():
                        self._failed_models.add(model_name)
                        if has_fallback:
                            retries_used += 1
                            switched_away = True
                        break

                    if single_model_mode:
                        if attempt < MAX_RETRIES and _is_retryable_exception(exc):
                            retries_used += 1
                            base_delay = self._backoff_delays[min(attempt, len(self._backoff_delays) - 1)]
                            jitter = random.uniform(0.05, 0.25) if base_delay > 0 else 0.0
                            self._sleep_fn(base_delay + jitter)
                            continue
                        break

                    # Multi-model failover mode
                    if _is_retryable_exception(exc):
                        retries_used += 1
                        if attempt == 0 and code not in (429,):
                            base_delay = min(self._backoff_delays[0], 1.5) if self._backoff_delays else 0.0
                            if base_delay > 0:
                                self._sleep_fn(base_delay + random.uniform(0.05, 0.2))
                            continue
                        if has_fallback:
                            self._failed_models.add(model_name)
                            switched_away = True
                        break

                    if has_fallback and self._is_failover_eligible(exc):
                        retries_used += 1
                        self._failed_models.add(model_name)
                        switched_away = True
                    break

            if not switched_away:
                break

        assert last_exc is not None
        err_msg = _sanitize_error_message(last_exc, self.settings.gemini_api_key)
        metrics = GeminiCallMetrics(
            operation=operation,
            model=last_model,
            latency_ms=round((time.perf_counter() - t_start) * 1000.0, 2),
            retry_count=retries_used,
            success=False,
            error_message=err_msg,
        )
        raise GeminiAPIError(err_msg, metrics, status_code=_extract_status_code(last_exc))

    def extract_rule_ledger(self, cobol_source_numbered: str, program_name: str = "MODULE") -> tuple[RuleLedger, GeminiCallMetrics]:
        system_instruction = (
            "You are a legacy COBOL compiler & business-rule analyst. "
            "Extract precise business rules from the numbered COBOL source. "
            "Every rule MUST set exact integer fields `start_line` and `end_line` (single integers, never arrays) from the provided source. "
            "Do not invent behavior not present in the code."
        )
        prompt = f"""Analyze the following numbered COBOL program ({program_name}) and extract a complete Rule Ledger JSON matching the schema.

Requirements:
1. Identify each distinct business rule (e.g., R-01, R-02, ...) with exact `start_line` and `end_line` numbers.
2. List numeric thresholds (e.g., "> 30", ">= 500.00") and edge cases (e.g., rounding mode: ROUNDED half-up vs truncation).
3. Describe `io_contract` (stdin delimiter format, stdout format, exit codes).
4. Populate `input_fields` with each pipe-delimited input field in exact stdin order (`name`, `field_type`, `min_value`, `max_value`, `allowed_values`, `thresholds`).
5. Populate `unsupported_constructs` if the COBOL uses EXEC SQL, EXEC CICS, external CALL, file ASSIGN, or COPYbooks; otherwise return [].
6. Populate `uncertainties` with any subtle edge cases or implicit PIC overflow/truncation semantics.

Numbered COBOL source:
```cobol
{cobol_source_numbered}
```"""
        ledger, metrics = self._call_structured("extract_rule_ledger", prompt, RuleLedger, system_instruction)
        # Merge deterministic static scan for unsupported constructs
        static_unsupported = scan_unsupported_constructs(
            "\n".join(re.sub(r"^\d+:\s?", "", ln) for ln in cobol_source_numbered.splitlines())
        )
        merged_unsupported = list(dict.fromkeys([*ledger.unsupported_constructs, *static_unsupported]))
        ledger.unsupported_constructs = merged_unsupported
        return ledger, metrics

    def translate_to_java(
        self,
        cobol_source_numbered: str,
        rule_ledger: RuleLedger,
        io_contract: str,
    ) -> tuple[JavaTranslation, GeminiCallMetrics]:
        system_instruction = (
            "You are a senior COBOL-to-Java 21 modernization engineer. "
            "Translate the COBOL program into a standalone Java 21 class named `ParityTarget` (no package declaration). "
            "Use `java.math.BigDecimal` and exact COBOL arithmetic/rounding semantics (`RoundingMode.HALF_UP` for ROUNDED, `RoundingMode.DOWN` when ROUNDED is omitted). "
            "Match the STDIN/STDOUT/EXIT_CODE contract byte-for-byte."
        )
        prompt = f"""Translate the numbered COBOL source below into standalone Java 21 (`public class ParityTarget`).

Strict Requirements:
- No `package` statement; standard JDK 21 imports only (`java.io.*`, `java.math.*`).
- Read ONE line from `System.in` via `BufferedReader`.
- Use `BigDecimal` for all monetary/decimal values. Format decimal outputs with exact 2 decimal places (`setScale(2, ...).toPlainString()`).
- Match COBOL's validation behavior: print `ERR|INVALID_INPUT` and call `System.exit(1)` on invalid/malformed inputs.
- Format `java_code` cleanly as multi-line indented source with standard newlines (NEVER minify onto a single line).
- For COBOL `PERFORM VARYING` or multi-step division without `ROUNDED`, mirror intermediate `PIC` decimal scale with `setScale(scale, RoundingMode.DOWN)` so intermediate truncation matches GnuCOBOL byte-for-byte.
- Replicate COBOL rounding literally: `ROUNDED` -> `RoundingMode.HALF_UP`; WITHOUT `ROUNDED` -> `RoundingMode.DOWN` (truncation).
- Annotate each translated rule block in the Java source with inline comments like `// @rule R-01 (L40-L85)` matching the Rule IDs below.
- Populate `rule_line_map` linking each Rule ID to COBOL lines and Java lines.

IO Contract:
{io_contract}

Rule Ledger:
{rule_ledger.model_dump_json(indent=2)}

Numbered COBOL source:
```cobol
{cobol_source_numbered}
```"""
        translation, metrics = self._call_structured("translate_to_java", prompt, JavaTranslation, system_instruction)
        translation.rule_line_map = build_rule_line_map(translation.java_code, rule_ledger)
        return translation, metrics

    def repair_java(
        self,
        cobol_source_numbered: str,
        rule_ledger: RuleLedger,
        current_java: str,
        counterexample: dict,
    ) -> tuple[JavaRepairResponse, GeminiCallMetrics]:
        system_instruction = (
            "You are debugging a Java 21 translation of a legacy COBOL program using a concrete failing counterexample from GnuCOBOL (the behavioral oracle). "
            "Fix ONLY the bug(s) causing the compile error or behavioral mismatch while preserving all other passing behavior and `// @rule R-XX` annotations."
        )
        prompt = f"""The candidate Java class `ParityTarget` failed verification against the compiled GnuCOBOL reference binary.

Counterexample / Failure Details:
{json.dumps(counterexample, indent=2)}

Rule Ledger:
{rule_ledger.model_dump_json(indent=2)}

Numbered COBOL source (Oracle):
```cobol
{cobol_source_numbered}
```

Current Java source (`ParityTarget.java`):
```java
{current_java}
```

Return JSON with `root_cause`, complete multi-line properly indented `repaired_java_code` (keeping `public class ParityTarget` and `// @rule R-XX` comments, NEVER minified onto one line), and updated `rule_line_map`."""
        repair, metrics = self._call_structured("repair_java", prompt, JavaRepairResponse, system_instruction)
        repair.rule_line_map = build_rule_line_map(repair.repaired_java_code, rule_ledger)
        return repair, metrics

    def translate_baseline_single_shot(self, cobol_source: str, io_contract: str) -> tuple[JavaTranslation, GeminiCallMetrics]:
        """Single-shot direct translation used ONLY for fair baseline comparison."""
        system_instruction = (
            "Translate the provided COBOL program into a standalone Java 21 class named `ParityTarget` (no package declaration). "
            "Read one line from stdin and write the expected output to stdout."
        )
        prompt = f"""Translate this COBOL program into a single standalone Java 21 file (`public class ParityTarget`, no package declaration).

IO Contract:
{io_contract}

COBOL source:
```cobol
{cobol_source}
```"""
        return self._call_structured("baseline_single_shot", prompt, JavaTranslation, system_instruction)

    def summarize_workspace(self, scan_report: WorkspaceScanReport) -> WorkspaceBrief:
        """Analyze an entire scanned COBOL workspace to recommend migration order & risk guards."""
        system_instruction = (
            "You are a principal legacy modernization architect analyzing an entire COBOL workspace. "
            "Produce a concise, honest WorkspaceBrief JSON grounded strictly in the scanned module metadata provided. "
            "Recommend migrating standalone pure-batch modules first and explicitly flag COPY/CALL/EXEC SQL/CICS dependencies."
        )
        summary_rows = [
            {
                "path": f.relative_path,
                "kind": f.kind,
                "module": f.module_name,
                "loc": f.loc,
                "paragraphs": f.paragraphs[:12],
                "copy_refs": f.copy_refs,
                "call_refs": f.call_refs,
                "unsupported_constructs": f.unsupported_constructs,
                "runnable_locally": f.runnable_locally,
                "baseline_inputs_count": len(f.baseline_inputs),
            }
            for f in scan_report.files
            if f.kind in ("program", "copybook")
        ]
        prompt = f"""Analyze this scanned COBOL repository workspace and return a WorkspaceBrief JSON.

Workspace Name: {scan_report.workspace_root}
Totals: {scan_report.program_count} programs, {scan_report.copybook_count} copybooks, {scan_report.total_loc} total LOC ({scan_report.runnable_count} locally runnable, {scan_report.guarded_count} guarded for external I/O).

Scanned Modules & Copybooks:
{json.dumps(summary_rows, indent=2)}

Cross-File Dependency Edges:
{json.dumps([e.model_dump() for e in scan_report.edges], indent=2)}
"""
        brief, metrics = self._call_structured("summarize_workspace", prompt, WorkspaceBrief, system_instruction)
        brief.workspace_name = scan_report.workspace_root
        brief.model = metrics.model
        brief.total_tokens = metrics.total_tokens
        return brief


class MockGeminiClient:
    """Deterministic offline LLM mock strictly for CI unit tests (`--mock-llm`).

    Deliberately injects realistic boundary/truncation bugs on initial translation
    so the differential parity engine and bounded repair loop are genuinely exercised.
    """

    def __init__(self, inject_initial_bug: bool = True) -> None:
        self.inject_initial_bug = inject_initial_bug

    def discover_active_model(self, force_refresh: bool = False) -> str:
        return "mock-offline-ci"

    def extract_rule_ledger(self, cobol_source_numbered: str, program_name: str = "MODULE") -> tuple[RuleLedger, GeminiCallMetrics]:
        upper = cobol_source_numbered.upper()
        unsupported = scan_unsupported_constructs(
            "\n".join(re.sub(r"^\d+:\s?", "", ln) for ln in cobol_source_numbered.splitlines())
        )
        if "INV-FEE" in upper or "WS-DAYS" in upper:
            ledger = RuleLedger(
                program_name="INV-FEE",
                summary="Synthetic invoice late-fee calculator with tier-based thresholds, escalation surcharge, and fee cap.",
                io_contract="STDIN: AMOUNT|DAYS|TIER -> STDOUT: OK|FEE|TOTAL|RULE_TAG or ERR|INVALID_INPUT (exit 1)",
                rules=[
                    RuleItem(rule_id="R-01", title="Input Validation & Guard", description="Validate AMOUNT in (0, 9999999.99], integer DAYS in [0, 9999], TIER in {S,P,E}; else ERR|INVALID_INPUT.", start_line=35, end_line=104, thresholds=["amount > 0", "days >= 0"], edge_cases=["non-numeric", "fractional days", "extra pipes"]),
                    RuleItem(rule_id="R-02", title="Standard Late Fee", description="For TIER='S' and DAYS > 30, fee = ROUNDED(AMOUNT * 0.025).", start_line=109, end_line=113, thresholds=["days > 30"], edge_cases=["days == 30 yields 0.00", "HALF_UP rounding"]),
                    RuleItem(rule_id="R-03", title="Priority Late Fee", description="For TIER='P' and DAYS > 45, fee = ROUNDED(AMOUNT * 0.015).", start_line=115, end_line=119, thresholds=["days > 45"], edge_cases=["days == 45 yields 0.00"]),
                    RuleItem(rule_id="R-04", title="Escalation Surcharge & Cap", description="If TIER != 'E' and DAYS > 90, add 15.00; cap fee at AMOUNT.", start_line=121, end_line=135, thresholds=["days > 90", "fee <= amount"], edge_cases=["exempt tier skips surcharge", "small principal cap"]),
                    RuleItem(rule_id="R-05", title="Canonical Output Format", description="Print OK|<FEE 2dp>|<TOTAL 2dp>|<RULE_TAG> with trimmed decimals.", start_line=137, end_line=147, thresholds=[], edge_cases=["leading zero trimming"]),
                ],
                input_fields=[
                    InputFieldSpec(name="AMOUNT", field_type="decimal", min_value=0.01, max_value=9999999.99, thresholds=[10.0, 100.55, 1000.0]),
                    InputFieldSpec(name="DAYS", field_type="integer", min_value=0, max_value=9999, thresholds=[30, 45, 90]),
                    InputFieldSpec(name="TIER", field_type="enum", allowed_values=["S", "P", "E"]),
                ],
                unsupported_constructs=unsupported,
                uncertainties=["Finite test coverage does not prove equivalence for arbitrary untested inputs."],
            )
        else:
            ledger = RuleLedger(
                program_name="TIER-DISC",
                summary="Tiered order discount and tax calculator highlighting COBOL truncation (no ROUNDED) vs ROUNDED.",
                io_contract="STDIN: AMOUNT|QTY|TIER -> STDOUT: OK|DISC|TAX|FINAL|RULE_TAG or ERR|INVALID_INPUT (exit 1)",
                rules=[
                    RuleItem(rule_id="R-01", title="Input Validation & Guard", description="Validate AMOUNT in (0, 9999999.99], integer QTY in [1, 99999], TIER in {B,S,G}.", start_line=39, end_line=107, thresholds=["amount > 0", "qty >= 1"], edge_cases=["fractional qty"]),
                    RuleItem(rule_id="R-02", title="Order Amount Threshold Rate", description="Base discount rate: >=2000 -> 12%, >=500 -> 7.5%, else 2%.", start_line=109, end_line=122, thresholds=["500.00", "2000.00"], edge_cases=["499.99 vs 500.00", "1999.99 vs 2000.00"]),
                    RuleItem(rule_id="R-03", title="Tier & Bulk Quantity Bonus", description="Add 5% for Gold, 2% for Silver, and 2.5% when QTY >= 25.", start_line=124, end_line=144, thresholds=["qty >= 25"], edge_cases=["additive rate stacking"]),
                    RuleItem(rule_id="R-04", title="Discount Truncation vs Tax Rounding", description="Truncate discount (no ROUNDED -> DOWN), then compute tax ROUNDED (HALF_UP) at 8.25%.", start_line=146, end_line=150, thresholds=[], edge_cases=["HALF_UP vs DOWN truncation trap"]),
                    RuleItem(rule_id="R-05", title="Canonical Output Format", description="Print OK|<DISC>|<TAX>|<FINAL>|<RULE_TAG>.", start_line=152, end_line=163, thresholds=[], edge_cases=[]),
                ],
                input_fields=[
                    InputFieldSpec(name="AMOUNT", field_type="decimal", min_value=0.01, max_value=9999999.99, thresholds=[500.0, 2000.0]),
                    InputFieldSpec(name="QTY", field_type="integer", min_value=1, max_value=99999, thresholds=[25]),
                    InputFieldSpec(name="TIER", field_type="enum", allowed_values=["B", "S", "G"]),
                ],
                unsupported_constructs=unsupported,
                uncertainties=[],
            )
        metrics = GeminiCallMetrics(operation="extract_rule_ledger", model="mock-offline-ci", latency_ms=12.0, prompt_tokens=320, output_tokens=210, total_tokens=530)
        return ledger, metrics

    def _inv_fee_java(self, buggy: bool) -> str:
        cond_r02 = "days >= 30" if buggy else "days > 30"
        return f"""import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.math.BigDecimal;
import java.math.RoundingMode;

public class ParityTarget {{
    public static void main(String[] args) throws Exception {{
        BufferedReader br = new BufferedReader(new InputStreamReader(System.in));
        String line = br.readLine();
        if (line == null) {{
            System.out.println("ERR|INVALID_INPUT");
            System.exit(1);
            return;
        }}
        // @rule R-01 (L35-L104)
        String[] parts = line.split("\\\\|", -1);
        if (parts.length != 3) {{
            System.out.println("ERR|INVALID_INPUT");
            System.exit(1);
            return;
        }}
        String amtStr = parts[0].trim();
        String daysStr = parts[1].trim();
        String tier = parts[2].trim();
        if (amtStr.isEmpty() || daysStr.isEmpty() || tier.length() != 1) {{
            System.out.println("ERR|INVALID_INPUT");
            System.exit(1);
            return;
        }}
        BigDecimal amt;
        int days;
        try {{
            amt = new BigDecimal(amtStr);
            BigDecimal daysBd = new BigDecimal(daysStr);
            if (daysBd.stripTrailingZeros().scale() > 0) {{
                System.out.println("ERR|INVALID_INPUT");
                System.exit(1);
                return;
            }}
            days = daysBd.intValueExact();
        }} catch (Exception e) {{
            System.out.println("ERR|INVALID_INPUT");
            System.exit(1);
            return;
        }}
        if (amt.compareTo(BigDecimal.ZERO) <= 0 || amt.compareTo(new BigDecimal("9999999.99")) > 0 || amt.scale() > 2) {{
            if (amt.stripTrailingZeros().scale() > 2) {{
                System.out.println("ERR|INVALID_INPUT");
                System.exit(1);
                return;
            }}
        }}
        if (amt.compareTo(BigDecimal.ZERO) <= 0 || amt.compareTo(new BigDecimal("9999999.99")) > 0 || days < 0 || days > 9999
                || (!tier.equals("S") && !tier.equals("P") && !tier.equals("E"))) {{
            System.out.println("ERR|INVALID_INPUT");
            System.exit(1);
            return;
        }}
        amt = amt.setScale(2, RoundingMode.HALF_UP);
        BigDecimal fee = BigDecimal.ZERO.setScale(2, RoundingMode.HALF_UP);
        String tag = "NONE";

        // @rule R-02 (L109-L113)
        if (tier.equals("S") && {cond_r02}) {{
            fee = amt.multiply(new BigDecimal("0.025")).setScale(2, RoundingMode.HALF_UP);
            tag = "R02";
        }}

        // @rule R-03 (L115-L119)
        if (tier.equals("P") && days > 45) {{
            fee = amt.multiply(new BigDecimal("0.015")).setScale(2, RoundingMode.HALF_UP);
            tag = "R03";
        }}

        // @rule R-04 (L121-L135)
        if (!tier.equals("E") && days > 90) {{
            fee = fee.add(new BigDecimal("15.00"));
            tag = tag.equals("NONE") ? "R04" : tag + "+R04";
        }}
        if (fee.compareTo(amt) > 0) {{
            fee = amt;
        }}

        // @rule R-05 (L137-L147)
        BigDecimal total = amt.add(fee).setScale(2, RoundingMode.HALF_UP);
        System.out.println("OK|" + fee.setScale(2, RoundingMode.HALF_UP).toPlainString()
                + "|" + total.toPlainString() + "|" + tag);
    }}
}}
"""

    def _tier_disc_java(self, buggy: bool) -> str:
        disc_mode = "RoundingMode.HALF_UP" if buggy else "RoundingMode.DOWN"
        return f"""import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.math.BigDecimal;
import java.math.RoundingMode;

public class ParityTarget {{
    public static void main(String[] args) throws Exception {{
        BufferedReader br = new BufferedReader(new InputStreamReader(System.in));
        String line = br.readLine();
        if (line == null) {{
            System.out.println("ERR|INVALID_INPUT");
            System.exit(1);
            return;
        }}
        // @rule R-01 (L39-L107)
        String[] parts = line.split("\\\\|", -1);
        if (parts.length != 3) {{
            System.out.println("ERR|INVALID_INPUT");
            System.exit(1);
            return;
        }}
        String amtStr = parts[0].trim();
        String qtyStr = parts[1].trim();
        String tier = parts[2].trim();
        if (amtStr.isEmpty() || qtyStr.isEmpty() || tier.length() != 1) {{
            System.out.println("ERR|INVALID_INPUT");
            System.exit(1);
            return;
        }}
        BigDecimal amt;
        int qty;
        try {{
            amt = new BigDecimal(amtStr);
            BigDecimal qtyBd = new BigDecimal(qtyStr);
            if (qtyBd.stripTrailingZeros().scale() > 0 || amt.stripTrailingZeros().scale() > 2) {{
                System.out.println("ERR|INVALID_INPUT");
                System.exit(1);
                return;
            }}
            qty = qtyBd.intValueExact();
        }} catch (Exception e) {{
            System.out.println("ERR|INVALID_INPUT");
            System.exit(1);
            return;
        }}
        if (amt.compareTo(BigDecimal.ZERO) <= 0 || amt.compareTo(new BigDecimal("9999999.99")) > 0
                || qty <= 0 || qty > 99999
                || (!tier.equals("B") && !tier.equals("S") && !tier.equals("G"))) {{
            System.out.println("ERR|INVALID_INPUT");
            System.exit(1);
            return;
        }}
        amt = amt.setScale(2, RoundingMode.HALF_UP);

        // @rule R-02 (L109-L122)
        BigDecimal rate;
        String tag;
        if (amt.compareTo(new BigDecimal("2000.00")) >= 0) {{
            rate = new BigDecimal("0.1200");
            tag = "R02H";
        }} else if (amt.compareTo(new BigDecimal("500.00")) >= 0) {{
            rate = new BigDecimal("0.0750");
            tag = "R02M";
        }} else {{
            rate = new BigDecimal("0.0200");
            tag = "R02L";
        }}

        // @rule R-03 (L124-L144)
        if (tier.equals("G")) {{
            rate = rate.add(new BigDecimal("0.0500"));
            tag = tag + "+R03G";
        }} else if (tier.equals("S")) {{
            rate = rate.add(new BigDecimal("0.0200"));
            tag = tag + "+R03S";
        }}
        if (qty >= 25) {{
            rate = rate.add(new BigDecimal("0.0250"));
            tag = tag + "+R03Q";
        }}

        // @rule R-04 (L146-L150)
        BigDecimal disc = amt.multiply(rate).setScale(2, {disc_mode});
        BigDecimal after = amt.subtract(disc);
        BigDecimal tax = after.multiply(new BigDecimal("0.0825")).setScale(2, RoundingMode.HALF_UP);
        BigDecimal fin = after.add(tax);

        // @rule R-05 (L152-L163)
        System.out.println("OK|" + disc.setScale(2, RoundingMode.HALF_UP).toPlainString()
                + "|" + tax.setScale(2, RoundingMode.HALF_UP).toPlainString()
                + "|" + fin.setScale(2, RoundingMode.HALF_UP).toPlainString()
                + "|" + tag);
    }}
}}
"""

    def translate_to_java(
        self,
        cobol_source_numbered: str,
        rule_ledger: RuleLedger,
        io_contract: str,
    ) -> tuple[JavaTranslation, GeminiCallMetrics]:
        is_inv = "INV-FEE" in rule_ledger.program_name.upper() or "WS-DAYS" in cobol_source_numbered.upper()
        java_code = self._inv_fee_java(self.inject_initial_bug) if is_inv else self._tier_disc_java(self.inject_initial_bug)
        translation = JavaTranslation(
            class_name="ParityTarget",
            java_code=java_code,
            rule_line_map=build_rule_line_map(java_code, rule_ledger),
            notes="Mock offline CI translation",
        )
        metrics = GeminiCallMetrics(operation="translate_to_java", model="mock-offline-ci", latency_ms=15.0, prompt_tokens=480, output_tokens=520, total_tokens=1000)
        return translation, metrics

    def repair_java(
        self,
        cobol_source_numbered: str,
        rule_ledger: RuleLedger,
        current_java: str,
        counterexample: dict,
    ) -> tuple[JavaRepairResponse, GeminiCallMetrics]:
        is_inv = "INV-FEE" in rule_ledger.program_name.upper() or "WS-DAYS" in cobol_source_numbered.upper()
        if is_inv:
            repaired = self._inv_fee_java(buggy=False)
            root_cause = "Replaced off-by-one boundary `days >= 30` with strict `days > 30` per COBOL Rule R-02."
        else:
            repaired = self._tier_disc_java(buggy=False)
            root_cause = "Replaced `RoundingMode.HALF_UP` on `disc` with `RoundingMode.DOWN` to match COBOL truncation without ROUNDED."
        resp = JavaRepairResponse(
            root_cause=root_cause,
            repaired_java_code=repaired,
            rule_line_map=build_rule_line_map(repaired, rule_ledger),
        )
        metrics = GeminiCallMetrics(operation="repair_java", model="mock-offline-ci", latency_ms=10.0, prompt_tokens=410, output_tokens=310, total_tokens=720)
        return resp, metrics

    def translate_baseline_single_shot(self, cobol_source: str, io_contract: str) -> tuple[JavaTranslation, GeminiCallMetrics]:
        is_inv = "INV-FEE" in cobol_source.upper() or "WS-DAYS" in cobol_source.upper()
        # Baseline single-shot keeps the classic off-by-one / ROUNDED trap unverified
        java_code = self._inv_fee_java(buggy=True) if is_inv else self._tier_disc_java(buggy=True)
        metrics = GeminiCallMetrics(operation="baseline_single_shot", model="mock-offline-ci", latency_ms=14.0, prompt_tokens=360, output_tokens=440, total_tokens=800)
        return JavaTranslation(class_name="ParityTarget", java_code=java_code, notes="Mock single-shot baseline"), metrics

    def summarize_workspace(self, scan_report: WorkspaceScanReport) -> WorkspaceBrief:
        runnable = [f.module_name or f.relative_path for f in scan_report.files if f.kind == "program" and f.runnable_locally]
        guarded = [f.module_name or f.relative_path for f in scan_report.files if f.kind == "program" and not f.runnable_locally]
        copybooks = [f.relative_path for f in scan_report.files if f.kind == "copybook"]
        return WorkspaceBrief(
            workspace_name=scan_report.workspace_root,
            executive_summary=(
                f"Static workspace scan of {scan_report.program_count} COBOL program(s) ({scan_report.total_loc} LOC) "
                f"and {scan_report.copybook_count} copybook(s). {len(runnable)} pure-batch module(s) can be differentially verified "
                f"locally with GnuCOBOL; {len(guarded)} module(s) require external CICS/DB/CALL runtimes and are safely guarded."
            ),
            recommended_order=[
                *[f"Verify standalone batch module: {name}" for name in runnable],
                *[f"Hold & manually scaffold external runtime stubs: {name}" for name in guarded],
            ],
            shared_copybook_notes=[
                f"Copybook present: {cp}" for cp in copybooks
            ] or ["No shared copybooks detected in workspace."],
            external_runtime_risks=[
                f"{f.module_name}: {', '.join(f.unsupported_constructs)}"
                for f in scan_report.files
                if f.unsupported_constructs
            ] or ["All scanned batch modules are self-contained STDIN/STDOUT programs."],
            model="mock-offline-ci",
            total_tokens=0,
        )
