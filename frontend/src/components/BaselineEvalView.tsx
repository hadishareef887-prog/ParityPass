import React from "react";
import { BarChart3, Play, RefreshCw } from "lucide-react";
import type { BaselineComparisonReport } from "../types";

interface BaselineEvalViewProps {
  report: BaselineComparisonReport | null;
  loading: boolean;
  mockLlm: boolean;
  onRunEval: () => void;
  onRefresh: () => void;
}

export const BaselineEvalView: React.FC<BaselineEvalViewProps> = ({
  report,
  loading,
  mockLlm,
  onRunEval,
  onRefresh,
}) => {
  return (
    <div className="space-y-4">
      <div className="rounded-xl bg-[#FFFDF9] border border-[#E5DDD0] p-4 flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="text-base font-semibold text-[#1F1A17] flex items-center gap-2">
            <BarChart3 className="w-4 h-4 text-[#B87B1E]" />
            Fair Baseline Evaluation — Single-Shot Gemini vs ParityPass
          </div>
          <p className="text-xs text-[#6B5E52] mt-0.5">
            Both systems run on the exact same COBOL modules (INV-FEE.cbl &amp; TIER-DISC.cbl) and identical baseline + boundary + rounding + fuzzed + invalid test suites.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={onRefresh}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-[#FAF6EF] border border-[#E5DDD0] hover:border-[#B87B1E] text-xs text-[#5C5045]"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
            Reload Latest
          </button>
          <button
            type="button"
            onClick={onRunEval}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-[#B87B1E] hover:bg-[#9F6815] disabled:opacity-50 text-[#FFFDF9] font-semibold text-xs"
          >
            <Play className="w-3.5 h-3.5 fill-current" />
            {loading ? "Running Eval..." : `Run Fresh Eval (${mockLlm ? "Mock CI" : "Live Gemini"})`}
          </button>
        </div>
      </div>

      {!report ? (
        <div className="rounded-xl bg-[#FFFDF9] border border-[#E5DDD0] p-10 text-center text-xs text-[#6B5E52]">
          No evaluation report loaded yet. Click <strong>Run Fresh Eval</strong> or run{" "}
          <code className="text-[#B87B1E]">python eval/run_eval.py</code>.
        </div>
      ) : (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-3 text-xs font-mono text-[#5C5045] bg-[#FFFDF9] border border-[#E5DDD0] rounded-xl px-4 py-3">
            <span>
              Mode:{" "}
              <strong className={report.execution_mode === "live_gemini" ? "text-[#2D7A4D]" : "text-[#B87B1E]"}>
                {report.execution_mode}
              </strong>
            </span>
            <span>·</span>
            <span>
              Model: <strong className="text-[#1F1A17]">{report.active_model}</strong>
            </span>
            <span>·</span>
            <span>Generated: {new Date(report.generated_at).toLocaleString()}</span>
            <span className="w-full text-[11px] font-sans text-[#6B5E52]">
              {report.cost_note}
            </span>
          </div>

          <div className="rounded-xl bg-[#FFFDF9] border border-[#E5DDD0] overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead className="bg-[#FAF6EF] border-b border-[#E5DDD0] text-[#6B5E52] uppercase text-[10px]">
                <tr>
                  <th className="py-3 px-3">Module</th>
                  <th className="py-3 px-3">System</th>
                  <th className="py-3 px-3">Compiled</th>
                  <th className="py-3 px-3">Parity (Pass/Total)</th>
                  <th className="py-3 px-3">Branch Cov (JaCoCo)</th>
                  <th className="py-3 px-3">Traced Rules</th>
                  <th className="py-3 px-3">Mismatches / Repairs</th>
                  <th className="py-3 px-3">Unresolved</th>
                  <th className="py-3 px-3">Wall (s)</th>
                  <th className="py-3 px-3">Tokens (In/Out)</th>
                  <th className="py-3 px-3">Outcome Note</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E5DDD0] font-mono">
                {report.rows.map((row, idx) => {
                  const isParityPass = row.system.startsWith("ParityPass");
                  return (
                    <tr
                      key={`${row.module_name}-${idx}`}
                      className={isParityPass ? "bg-[#2D7A4D]/[0.04]" : "bg-[#C92A2A]/[0.03]"}
                    >
                      <td className="py-3 px-3 text-[#1F1A17] font-semibold">{row.module_name}</td>
                      <td className="py-3 px-3 font-sans font-semibold text-[#1F1A17]">
                        {row.system}
                      </td>
                      <td className="py-3 px-3">
                        <span className={row.compile_success ? "text-[#2D7A4D]" : "text-[#C92A2A]"}>
                          {row.compile_success ? "YES" : "NO"}
                        </span>
                      </td>
                      <td className="py-3 px-3">
                        <span
                          className={
                            row.unresolved_failures === 0 && row.compile_success
                              ? "text-[#2D7A4D] font-bold"
                              : "text-[#C92A2A] font-bold"
                          }
                        >
                          {row.passed_count}/{row.total_count} ({row.parity_rate_pct.toFixed(1)}%)
                        </span>
                      </td>
                      <td className="py-3 px-3 text-[#B87B1E]">
                        {row.branch_coverage_pct.toFixed(1)}%{" "}
                        <span className="text-[10px] text-[#7A6C5F]">({row.coverage_method})</span>
                      </td>
                      <td className="py-3 px-3 text-[#1F1A17]">
                        {row.traced_rules}/{row.total_rules}
                      </td>
                      <td className="py-3 px-3 text-[#1F1A17]">
                        {row.mismatches_detected} / {row.repair_attempts}
                      </td>
                      <td className="py-3 px-3">
                        <span className={row.unresolved_failures === 0 ? "text-[#2D7A4D]" : "text-[#C92A2A]"}>
                          {row.unresolved_failures}
                        </span>
                      </td>
                      <td className="py-3 px-3 text-[#5C5045]">{row.wall_time_s.toFixed(2)}s</td>
                      <td className="py-3 px-3 text-[#5C5045]">
                        {row.prompt_tokens}/{row.output_tokens}
                      </td>
                      <td className="py-3 px-3 font-sans text-[11px] text-[#4F443A] max-w-xs">
                        {row.failure_note || "Clean pass over tested suite"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
};
