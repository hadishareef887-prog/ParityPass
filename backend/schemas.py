"""Strict Pydantic v2 schemas for ParityPass."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


EPISTEMIC_DISCLAIMER = (
    "Finite differential tests provide behavioral evidence only over the tested inputs shown here. "
    "They do not establish formal equivalence across all possible inputs. "
    "Human review is required prior to approval or deployment."
)


class GeminiCallMetrics(BaseModel):
    operation: str
    model: str = ""
    latency_ms: float = 0.0
    prompt_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    retry_count: int = 0
    success: bool = True
    error_message: str | None = None


class InputFieldSpec(BaseModel):
    name: str
    field_type: Literal["decimal", "integer", "enum", "string"]
    min_value: float | None = None
    max_value: float | None = None
    allowed_values: list[str] = Field(default_factory=list)
    thresholds: list[float] = Field(default_factory=list)
    description: str = ""


class RuleItem(BaseModel):
    rule_id: str
    title: str
    description: str
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    thresholds: list[str] = Field(default_factory=list)
    edge_cases: list[str] = Field(default_factory=list)
    cobol_snippet: str = ""


class RuleLedger(BaseModel):
    program_name: str
    summary: str
    io_contract: str
    rules: list[RuleItem] = Field(default_factory=list)
    input_fields: list[InputFieldSpec] = Field(default_factory=list)
    unsupported_constructs: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)


class RuleLineMapping(BaseModel):
    rule_id: str
    cobol_start_line: int = Field(ge=0)
    cobol_end_line: int = Field(ge=0)
    java_start_line: int = Field(ge=0)
    java_end_line: int = Field(ge=0)


class JavaTranslation(BaseModel):
    class_name: str = "ParityTarget"
    java_code: str
    rule_line_map: list[RuleLineMapping] = Field(default_factory=list)
    notes: str = ""


class JavaRepairResponse(BaseModel):
    root_cause: str
    repaired_java_code: str
    rule_line_map: list[RuleLineMapping] = Field(default_factory=list)


class TestCase(BaseModel):
    case_id: str
    input_data: str
    category: Literal["baseline", "boundary", "rounding", "generated", "invalid", "custom"]
    rationale: str = ""


class ParityRunResult(BaseModel):
    case_id: str
    input_data: str
    category: str
    cobol_output: str
    cobol_exit_code: int
    java_output: str
    java_exit_code: int
    matched: bool
    cobol_ms: float = 0.0
    java_ms: float = 0.0
    mismatch_reason: str | None = None
    rationale: str = ""


class RepairAttempt(BaseModel):
    attempt_number: int
    counterexample_input: str | None = None
    cobol_output: str = ""
    java_output_before: str = ""
    compile_error_before: str = ""
    root_cause: str = ""
    repaired_java_code: str = ""
    compiled_after: bool = False
    passed_after: int = 0
    total_after: int = 0
    status: str = ""
    metrics: GeminiCallMetrics | None = None


class CoverageReport(BaseModel):
    coverage_method: Literal["jacoco_bytecode", "ast_branch_probes", "unavailable"] = "unavailable"
    line_coverage_pct: float = 0.0
    branch_coverage_pct: float = 0.0
    lines_covered: int = 0
    lines_total: int = 0
    branches_covered: int = 0
    branches_total: int = 0
    uncovered_lines: list[int] = Field(default_factory=list)
    uncovered_branches: list[str] = Field(default_factory=list)


class HumanReview(BaseModel):
    status: Literal["PENDING", "APPROVED", "EDITED", "REJECTED"] = "PENDING"
    reviewer_name: str = ""
    notes: str = ""
    reviewed_at: str | None = None
    edited_java_applied: bool = False


class BehaviorPassport(BaseModel):
    passport_id: str
    created_at: str
    module_name: str
    execution_mode: Literal["live_gemini", "mock_offline_ci"] = "live_gemini"
    active_model: str = ""
    status: Literal[
        "PARITY_VERIFIED_OVER_TESTED_INPUTS",
        "PARTIAL_OR_UNRESOLVED",
        "COBOL_COMPILE_FAILED",
        "API_ERROR",
    ]
    cobol_source: str
    initial_java_code: str
    final_java_code: str
    code_diff: str
    rule_ledger: RuleLedger
    traceability_matrix: list[RuleLineMapping] = Field(default_factory=list)
    test_results: list[ParityRunResult] = Field(default_factory=list)
    passed_count: int = 0
    total_count: int = 0
    parity_rate_pct: float = 0.0
    coverage: CoverageReport = Field(default_factory=CoverageReport)
    repairs_applied: int = 0
    repair_history: list[RepairAttempt] = Field(default_factory=list)
    gemini_calls: list[GeminiCallMetrics] = Field(default_factory=list)
    total_tokens: int = 0
    total_latency_ms: float = 0.0
    total_retries: int = 0
    unsupported_constructs: list[str] = Field(default_factory=list)
    residual_risks: list[str] = Field(default_factory=list)
    epistemic_disclaimer: str = EPISTEMIC_DISCLAIMER
    review: HumanReview = Field(default_factory=HumanReview)
    error_detail: str | None = None


class HealthResponse(BaseModel):
    status: str = "ok"
    cobol_ready: bool
    java_ready: bool
    jacoco_ready: bool
    gemini_configured: bool
    active_model: str


class FixtureInfo(BaseModel):
    module_name: str
    display_name: str
    cobol_source: str
    numbered_lines: list[str]
    inputs_baseline: list[str]
    inputs_invalid: list[str] = Field(default_factory=list)
    io_contract: str


class RunRequest(BaseModel):
    module_name: str = "CUSTOM-MODULE"
    cobol_source: str
    custom_inputs: list[str] = Field(default_factory=list)
    run_fuzz: bool = True
    mock_llm: bool = False


class ReviewRequest(BaseModel):
    action: Literal["APPROVE", "EDIT", "REJECT"]
    reviewer_name: str = Field(min_length=1)
    notes: str = ""
    edited_java_code: str | None = None


class SystemEvalMetrics(BaseModel):
    system: Literal["Baseline (Single-Shot Gemini)", "ParityPass (Verified)"]
    module_name: str
    compile_success: bool
    passed_count: int
    total_count: int
    parity_rate_pct: float
    branch_coverage_pct: float
    line_coverage_pct: float
    coverage_method: str
    traced_rules: int
    total_rules: int
    mismatches_detected: int
    repair_attempts: int
    unresolved_failures: int
    wall_time_s: float
    gemini_api_calls: int
    prompt_tokens: int
    output_tokens: int
    retry_count: int
    failure_note: str | None = None


class BaselineComparisonReport(BaseModel):
    generated_at: str
    execution_mode: Literal["live_gemini", "mock_offline_ci"]
    active_model: str
    cost_note: str
    rows: list[SystemEvalMetrics] = Field(default_factory=list)


class WorkspaceFileItem(BaseModel):
    relative_path: str
    kind: Literal["program", "copybook", "inputs", "doc", "other"]
    module_name: str = ""
    loc: int = 0
    paragraphs: list[str] = Field(default_factory=list)
    copy_refs: list[str] = Field(default_factory=list)
    call_refs: list[str] = Field(default_factory=list)
    unsupported_constructs: list[str] = Field(default_factory=list)
    runnable_locally: bool = False
    io_contract_hint: str = ""
    baseline_inputs: list[str] = Field(default_factory=list)
    invalid_inputs: list[str] = Field(default_factory=list)
    content: str = ""


class WorkspaceDependencyEdge(BaseModel):
    source: str
    target: str
    kind: Literal["COPY", "CALL"]


class WorkspaceBrief(BaseModel):
    workspace_name: str
    executive_summary: str
    recommended_order: list[str] = Field(default_factory=list)
    shared_copybook_notes: list[str] = Field(default_factory=list)
    external_runtime_risks: list[str] = Field(default_factory=list)
    model: str = ""
    total_tokens: int = 0


class WorkspaceScanReport(BaseModel):
    workspace_root: str
    scanned_at: str
    total_files: int
    program_count: int
    copybook_count: int
    runnable_count: int
    guarded_count: int
    total_loc: int
    files: list[WorkspaceFileItem] = Field(default_factory=list)
    edges: list[WorkspaceDependencyEdge] = Field(default_factory=list)
    brief: WorkspaceBrief | None = None


class WorkspacePathRequest(BaseModel):
    directory_path: str = ""


class UploadedWorkspaceFile(BaseModel):
    relative_path: str
    content: str


class WorkspaceUploadRequest(BaseModel):
    workspace_name: str = "Uploaded Workspace"
    files: list[UploadedWorkspaceFile] = Field(default_factory=list)


class WorkspaceBriefRequest(BaseModel):
    report: WorkspaceScanReport
    mock_llm: bool = False


class WorkspaceBatchModule(BaseModel):
    module_name: str
    relative_path: str = ""
    cobol_source: str
    baseline_inputs: list[str] = Field(default_factory=list)
    invalid_inputs: list[str] = Field(default_factory=list)


class WorkspaceRunRequest(BaseModel):
    workspace_name: str = "COBOL Workspace"
    modules: list[WorkspaceBatchModule] = Field(default_factory=list)
    run_fuzz: bool = True
    mock_llm: bool = False
