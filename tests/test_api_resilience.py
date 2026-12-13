"""Phase 2 Gate tests: HTTP 429 retry resilience, malformed inputs, and API key isolation."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.config import Settings
from backend.gemini_client import GeminiAPIError, GeminiClient, scan_unsupported_constructs
from backend.schemas import RuleLedger


class RateLimitError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code


class _FakeModelsSuccessAfterRetries:
    def __init__(self, fail_times: int, api_key: str) -> None:
        self.calls = 0
        self.fail_times = fail_times
        self.api_key = api_key

    def list(self):
        return [SimpleNamespace(name="models/gemini-2.5-flash", supported_actions=["generateContent"])]

    def generate_content(self, **kwargs):
        self.calls += 1
        if self.calls <= self.fail_times:
            raise RateLimitError(429, f"429 RESOURCE_EXHAUSTED for key={self.api_key}")
        ledger = RuleLedger(
            program_name="INV-FEE",
            summary="Test summary",
            io_contract="AMOUNT|DAYS|TIER",
            rules=[],
            input_fields=[],
            unsupported_constructs=[],
            uncertainties=[],
        )
        return SimpleNamespace(
            text=ledger.model_dump_json(),
            usage_metadata=SimpleNamespace(prompt_token_count=100, candidates_token_count=50, total_token_count=150),
        )


def _dummy_settings(tmp_path) -> Settings:
    return Settings(
        project_root=tmp_path,
        fixtures_dir=tmp_path / "fixtures",
        passports_dir=tmp_path / "passports",
        eval_reports_dir=tmp_path / "eval",
        jacoco_agent_jar=tmp_path / "agent.jar",
        jacoco_cli_jar=tmp_path / "cli.jar",
        gemini_api_key="AIzaSyDUMMY_SECRET_KEY_12345",
        gemini_model="",
        cobol_cmd="",
        java_cmd="",
        javac_cmd="",
    )


def test_http_429_retries_and_recovers_with_backoff(tmp_path) -> None:
    fake_models = _FakeModelsSuccessAfterRetries(fail_times=2, api_key="AIzaSyDUMMY_SECRET_KEY_12345")
    sleep_calls: list[float] = []

    client = GeminiClient(
        settings=_dummy_settings(tmp_path),
        client_factory=lambda _key: SimpleNamespace(models=fake_models),
        backoff_delays=(2.0, 4.0, 8.0),
        sleep_fn=lambda d: sleep_calls.append(d),
    )

    ledger, metrics = client.extract_rule_ledger("001: IDENTIFICATION DIVISION.", "INV-FEE")
    assert ledger.program_name == "INV-FEE"
    assert metrics.success is True
    assert metrics.retry_count == 2
    assert len(sleep_calls) == 2
    assert 2.0 <= sleep_calls[0] <= 2.3
    assert 4.0 <= sleep_calls[1] <= 4.3
    assert metrics.total_tokens == 150


def test_http_429_exhaustion_redacts_api_key(tmp_path) -> None:
    secret = "AIzaSyDUMMY_SECRET_KEY_12345"
    fake_models = _FakeModelsSuccessAfterRetries(fail_times=10, api_key=secret)
    sleep_calls: list[float] = []

    client = GeminiClient(
        settings=_dummy_settings(tmp_path),
        client_factory=lambda _key: SimpleNamespace(models=fake_models),
        backoff_delays=(2.0, 4.0, 8.0),
        sleep_fn=lambda d: sleep_calls.append(d),
    )

    with pytest.raises(GeminiAPIError) as exc_info:
        client.extract_rule_ledger("001: IDENTIFICATION DIVISION.", "INV-FEE")

    err = exc_info.value
    assert err.metrics.success is False
    assert err.metrics.retry_count == 3
    assert len(sleep_calls) == 3
    assert secret not in str(err)
    assert secret not in (err.metrics.error_message or "")


def test_scan_unsupported_constructs_flags_exec_sql_and_call() -> None:
    cobol = """
    >>SOURCE FORMAT IS FREE
    IDENTIFICATION DIVISION.
    PROGRAM-ID. TEST-UNSUP.
    PROCEDURE DIVISION.
        *> Comment with EXEC SQL should be ignored
        EXEC SQL SELECT 1 INTO :WS-X END-EXEC
        CALL "EXTSUB"
        STOP RUN.
    """
    flags = scan_unsupported_constructs(cobol)
    assert any("EXEC SQL" in f for f in flags)
    assert any("CALL" in f for f in flags)


class _FakeModelsFailover503:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def list(self):
        return [
            SimpleNamespace(name="models/gemini-3.5-flash-lite", supported_actions=["generateContent"]),
            SimpleNamespace(name="models/gemini-3.1-flash-lite", supported_actions=["generateContent"]),
            SimpleNamespace(name="models/gemini-4-hydrogen", supported_actions=["generateContent"]),
        ]

    def generate_content(self, **kwargs):
        model = kwargs.get("model", "")
        self.calls.append(model)
        if model == "models/gemini-3.5-flash-lite":
            raise RateLimitError(503, "503 UNAVAILABLE. high demand")
        ledger = RuleLedger(
            program_name="INV-FEE",
            summary="Recovered via fallback model",
            io_contract="AMOUNT|DAYS|TIER",
            rules=[],
            input_fields=[],
            unsupported_constructs=[],
            uncertainties=[],
        )
        return SimpleNamespace(
            text=ledger.model_dump_json(),
            usage_metadata=SimpleNamespace(prompt_token_count=90, candidates_token_count=40, total_token_count=130),
        )


def test_http_503_fails_over_to_healthy_sibling_model(tmp_path) -> None:
    fake_models = _FakeModelsFailover503()
    sleep_calls: list[float] = []
    cfg = _dummy_settings(tmp_path)
    cfg = Settings(**{**cfg.__dict__, "gemini_model": "models/gemini-3.5-flash-lite"})

    client = GeminiClient(
        settings=cfg,
        client_factory=lambda _key: SimpleNamespace(models=fake_models),
        backoff_delays=(1.0, 2.0, 4.0),
        sleep_fn=lambda d: sleep_calls.append(d),
    )

    ledger, metrics = client.extract_rule_ledger("001: IDENTIFICATION DIVISION.", "INV-FEE")
    assert ledger.program_name == "INV-FEE"
    assert metrics.success is True
    assert metrics.model == "models/gemini-3.1-flash-lite"
    assert client.discover_active_model() == "models/gemini-3.1-flash-lite"
    # Second call should go directly to the promoted healthy model without hitting 3.5-flash-lite again
    ledger2, metrics2 = client.extract_rule_ledger("001: IDENTIFICATION DIVISION.", "INV-FEE")
    assert metrics2.model == "models/gemini-3.1-flash-lite"
    assert fake_models.calls[-1] == "models/gemini-3.1-flash-lite"
