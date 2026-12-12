export interface GeminiCallMetrics {
  operation: string;
  model: string;
  latency_ms: number;
  prompt_tokens: number;
  output_tokens: number;
  total_tokens: number;
  retry_count: number;
  success: boolean;
  error_message?: string | null;
}

export interface InputFieldSpec {
  name: string;
  field_type: "decimal" | "integer" | "enum" | "string";
  min_value?: number | null;
  max_value?: number | null;
  allowed_values: string[];
  thresholds: number[];
  description: string;
}

export interface RuleItem {
  rule_id: string;
  title: string;
  description: string;
  start_line: number;
  end_line: number;
  thresholds: string[];
  edge_cases: string[];
  cobol_snippet: string;
}

export interface RuleLedger {
  program_name: string;
  summary: string;
  io_contract: string;
  rules: RuleItem[];
  input_fields: InputFieldSpec[];
  unsupported_constructs: string[];
  uncertainties: string[];
}

export interface RuleLineMapping {
  rule_id: string;
  cobol_start_line: number;
  cobol_end_line: number;
  java_start_line: number;
  java_end_line: number;
}

export interface ParityRunResult {
  case_id: string;
  input_data: string;
  category: string;
  cobol_output: string;
  cobol_exit_code: number;
  java_output: string;
  java_exit_code: number;
  matched: boolean;
  cobol_ms: number;
  java_ms: number;
  mismatch_reason?: string | null;
  rationale: string;
}

export interface RepairAttempt {
  attempt_number: number;
  counterexample_input?: string | null;
  cobol_output: string;
  java_output_before: string;
  compile_error_before: string;
  root_cause: string;
  repaired_java_code: string;
  compiled_after: boolean;
  passed_after: number;
  total_after: number;
  status: string;
  metrics?: GeminiCallMetrics | null;
}

export interface CoverageReport {
  coverage_method: "jacoco_bytecode" | "ast_branch_probes" | "unavailable";
  line_coverage_pct: number;
  branch_coverage_pct: number;
  lines_covered: number;
  lines_total: number;
  branches_covered: number;
  branches_total: number;
  uncovered_lines: number[];
  uncovered_branches: string[];
}

export interface HumanReview {
  status: "PENDING" | "APPROVED" | "EDITED" | "REJECTED";
  reviewer_name: string;
  notes: string;
  reviewed_at?: string | null;
  edited_java_applied: boolean;
}

export interface BehaviorPassport {
  passport_id: string;
  created_at: string;
  module_name: string;
  execution_mode: "live_gemini" | "mock_offline_ci";
  active_model: string;
  status:
    | "PARITY_VERIFIED_OVER_TESTED_INPUTS"
    | "PARTIAL_OR_UNRESOLVED"
    | "COBOL_COMPILE_FAILED"
    | "API_ERROR";
  cobol_source: string;
  initial_java_code: string;
  final_java_code: string;
  code_diff: string;
  rule_ledger: RuleLedger;
  traceability_matrix: RuleLineMapping[];
  test_results: ParityRunResult[];
  passed_count: number;
  total_count: number;
  parity_rate_pct: number;
  coverage: CoverageReport;
  repairs_applied: number;
  repair_history: RepairAttempt[];
  gemini_calls: GeminiCallMetrics[];
  total_tokens: number;
  total_latency_ms: number;
  total_retries: number;
  unsupported_constructs: string[];
  residual_risks: string[];
  epistemic_disclaimer: string;
  review: HumanReview;
  error_detail?: string | null;
}

export interface HealthResponse {
  status: string;
  cobol_ready: boolean;
  java_ready: boolean;
  jacoco_ready: boolean;
  gemini_configured: boolean;
  active_model: string;
}

export interface FixtureInfo {
  module_name: string;
  display_name: string;
  cobol_source: string;
  numbered_lines: string[];
  inputs_baseline: string[];
  inputs_invalid: string[];
  io_contract: string;
}

export interface SystemEvalMetrics {
  system: "Baseline (Single-Shot Gemini)" | "ParityPass (Verified)";
  module_name: string;
  compile_success: boolean;
  passed_count: number;
  total_count: number;
  parity_rate_pct: number;
  branch_coverage_pct: number;
  line_coverage_pct: number;
  coverage_method: string;
  traced_rules: number;
  total_rules: number;
  mismatches_detected: number;
  repair_attempts: number;
  unresolved_failures: number;
  wall_time_s: number;
  gemini_api_calls: number;
  prompt_tokens: number;
  output_tokens: number;
  retry_count: number;
  failure_note?: string | null;
}

export interface BaselineComparisonReport {
  generated_at: string;
  execution_mode: "live_gemini" | "mock_offline_ci";
  active_model: string;
  cost_note: string;
  rows: SystemEvalMetrics[];
}
