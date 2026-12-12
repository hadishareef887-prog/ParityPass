import React, { useState } from "react";
import {
  AlertTriangle,
  Check,
  ChevronDown,
  ChevronUp,
  Download,
  Edit3,
  FileWarning,
  ShieldAlert,
  ShieldCheck,
  X,
} from "lucide-react";
import type { BehaviorPassport } from "../types";

interface PassportViewProps {
  passport: BehaviorPassport | null;
  passportsHistory: BehaviorPassport[];
  onSelectPassport: (p: BehaviorPassport) => void;
  onSubmitReview: (payload: {
    action: "APPROVE" | "EDIT" | "REJECT";
    reviewer_name: string;
    notes: string;
    edited_java_code?: string;
  }) => Promise<void>;
  reviewSubmitting: boolean;
}

export const PassportView: React.FC<PassportViewProps> = ({
  passport,
  passportsHistory,
  onSelectPassport,
  onSubmitReview,
  reviewSubmitting,
}) => {
  const [filterCat, setFilterCat] = useState<string>("all");
  const [showRepairDiff, setShowRepairDiff] = useState<boolean>(true);
  const [reviewerName, setReviewerName] = useState<string>("Team Nexus Reviewer");
  const [reviewNotes, setReviewNotes] = useState<string>("");
  const [editModalOpen, setEditModalOpen] = useState<boolean>(false);
  const [editedJava, setEditedJava] = useState<string>("");

  if (!passport) {
    return (
      <div className="rounded-xl bg-[#FFFDF9] border border-[#E5DDD0] p-10 text-center space-y-3">
        <ShieldCheck className="w-10 h-10 text-[#B87B1E] mx-auto" />
        <div className="text-base font-semibold text-[#1F1A17]">
          No Behavior Passport Selected
        </div>
        <p className="text-xs text-[#6B5E52] max-w-md mx-auto">
          Run the pipeline in the Workspace tab to execute compiled GnuCOBOL vs Java 21 and issue an auditable Behavior Passport.
        </p>
        {passportsHistory.length > 0 && (
          <div className="pt-2">
            <select
              onChange={(e) => {
                const found = passportsHistory.find((p) => p.passport_id === e.target.value);
                if (found) onSelectPassport(found);
              }}
              defaultValue=""
              className="bg-[#FAF6EF] border border-[#E5DDD0] rounded-lg px-3 py-2 text-xs text-[#1F1A17]"
            >
              <option value="" disabled>
                Load a previously saved passport ({passportsHistory.length})...
              </option>
              {passportsHistory.map((p) => (
                <option key={p.passport_id} value={p.passport_id}>
                  {p.passport_id} — {p.module_name} ({p.passed_count}/{p.total_count})
                </option>
              ))}
            </select>
          </div>
        )}
      </div>
    );
  }

  const filteredResults = passport.test_results.filter((r) => {
    if (filterCat === "all") return true;
    if (filterCat === "mismatch") return !r.matched;
    if (filterCat === "boundary") return r.category === "boundary" || r.category === "rounding";
    return r.category === filterCat;
  });

  const downloadPassportJson = () => {
    const blob = new Blob([JSON.stringify(passport, null, 2)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${passport.passport_id}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const reviewBadgeColor =
    passport.review.status === "APPROVED"
      ? "bg-[#2D7A4D]/15 text-[#2D7A4D] border-[#2D7A4D]/40"
      : passport.review.status === "REJECTED"
      ? "bg-[#C92A2A]/15 text-[#C92A2A] border-[#C92A2A]/40"
      : passport.review.status === "EDITED"
      ? "bg-[#B87B1E]/15 text-[#B87B1E] border-[#B87B1E]/40"
      : "bg-[#EDE4D6] text-[#5C5045] border-[#E5DDD0]";

  return (
    <div className="space-y-4">
      {/* Header & History Picker */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-[#FFFDF9] border border-[#E5DDD0] px-4 py-3">
        <div className="flex flex-wrap items-center gap-3">
          <span className="font-mono text-xs px-2.5 py-1 rounded bg-[#FAF6EF] border border-[#E5DDD0] text-[#B87B1E]">
            {passport.passport_id}
          </span>
          <span className="text-sm font-semibold text-[#1F1A17]">
            {passport.module_name}
          </span>
          <span
            className={`text-[11px] font-mono px-2 py-0.5 rounded border ${
              passport.execution_mode === "live_gemini"
                ? "bg-[#2D7A4D]/10 text-[#2D7A4D] border-[#2D7A4D]/40"
                : "bg-[#B87B1E]/10 text-[#B87B1E] border-[#B87B1E]/40"
            }`}
          >
            {passport.execution_mode} ({passport.active_model || "N/A"})
          </span>
        </div>

        <div className="flex items-center gap-2">
          {passportsHistory.length > 1 && (
            <select
              value={passport.passport_id}
              onChange={(e) => {
                const found = passportsHistory.find((p) => p.passport_id === e.target.value);
                if (found) onSelectPassport(found);
              }}
              className="bg-[#FAF6EF] border border-[#E5DDD0] rounded-lg px-2.5 py-1.5 text-xs text-[#5C5045]"
            >
              {passportsHistory.map((p) => (
                <option key={p.passport_id} value={p.passport_id}>
                  {p.passport_id} ({p.module_name})
                </option>
              ))}
            </select>
          )}
          <button
            type="button"
            onClick={downloadPassportJson}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#FAF6EF] border border-[#E5DDD0] hover:border-[#B87B1E] text-xs text-[#1F1A17] transition"
          >
            <Download className="w-3.5 h-3.5 text-[#B87B1E]" />
            Download Passport JSON
          </button>
        </div>
      </div>

      {/* KPI Strip */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
        <div className="rounded-xl bg-[#FFFDF9] border border-[#E5DDD0] p-4">
          <div className="text-[11px] uppercase tracking-wider text-[#6B5E52]">
            Parity Over Tested Inputs
          </div>
          <div
            className={`mt-1 text-2xl font-bold font-mono ${
              passport.passed_count === passport.total_count && passport.total_count > 0
                ? "text-[#2D7A4D]"
                : "text-[#C92A2A]"
            }`}
          >
            {passport.passed_count}/{passport.total_count}{" "}
            <span className="text-sm font-normal text-[#5C5045]">
              ({passport.parity_rate_pct.toFixed(1)}%)
            </span>
          </div>
          <div className="mt-1 text-[11px] text-[#7A6C5F]">
            Oracle: Compiled GnuCOBOL 3.2
          </div>
        </div>

        <div className="rounded-xl bg-[#FFFDF9] border border-[#E5DDD0] p-4">
          <div className="text-[11px] uppercase tracking-wider text-[#6B5E52]">
            Branch &amp; Line Coverage
          </div>
          <div className="mt-1 text-2xl font-bold font-mono text-[#B87B1E]">
            {passport.coverage.branch_coverage_pct.toFixed(1)}%{" "}
            <span className="text-sm font-normal text-[#5C5045]">
              branch
            </span>
          </div>
          <div className="mt-1 text-[11px] text-[#7A6C5F] font-mono">
            {passport.coverage.coverage_method} · Line {passport.coverage.line_coverage_pct.toFixed(1)}%
          </div>
        </div>

        <div className="rounded-xl bg-[#FFFDF9] border border-[#E5DDD0] p-4">
          <div className="text-[11px] uppercase tracking-wider text-[#6B5E52]">
            Bounded Repairs Applied
          </div>
          <div className="mt-1 text-2xl font-bold font-mono text-[#1F1A17]">
            {passport.repairs_applied}/3
          </div>
          <div className="mt-1 text-[11px] text-[#7A6C5F] font-mono">
            {passport.total_tokens.toLocaleString()} tokens · {passport.total_retries} retries
          </div>
        </div>

        <div className="rounded-xl bg-[#FFFDF9] border border-[#E5DDD0] p-4">
          <div className="text-[11px] uppercase tracking-wider text-[#6B5E52]">
            Human Review Status
          </div>
          <div className="mt-2">
            <span className={`inline-flex px-2.5 py-1 rounded-md border text-xs font-mono font-semibold ${reviewBadgeColor}`}>
              {passport.review.status}
            </span>
          </div>
          <div className="mt-1.5 text-[11px] text-[#7A6C5F] truncate">
            {passport.review.reviewer_name || "Awaiting engineer sign-off"}
          </div>
        </div>
      </div>

      {/* Counterexample & Repair History Accordion */}
      <div className="rounded-xl bg-[#FFFDF9] border border-[#E5DDD0] overflow-hidden">
        <button
          type="button"
          onClick={() => setShowRepairDiff((v) => !v)}
          className="w-full flex items-center justify-between px-4 py-3 bg-[#F3ECE1] border-b border-[#E5DDD0] text-left"
        >
          <div className="flex items-center gap-2">
            <ShieldAlert className="w-4 h-4 text-[#B87B1E]" />
            <span className="text-sm font-semibold text-[#1F1A17]">
              Counterexample Diagnostics, Bounded Repair History &amp; Unified Diff
            </span>
            <span className="text-xs font-mono text-[#6B5E52]">
              ({passport.repair_history.length} repair iteration(s))
            </span>
          </div>
          {showRepairDiff ? (
            <ChevronUp className="w-4 h-4 text-[#5C5045]" />
          ) : (
            <ChevronDown className="w-4 h-4 text-[#5C5045]" />
          )}
        </button>

        {showRepairDiff && (
          <div className="p-4 grid grid-cols-1 lg:grid-cols-12 gap-4">
            <div className="lg:col-span-5 space-y-2.5">
              {passport.repair_history.length === 0 ? (
                <div className="p-4 rounded-lg bg-[#FAF6EF] border border-[#E5DDD0] text-xs text-[#6B5E52]">
                  Initial Java translation matched all {passport.total_count} tested inputs on first pass (0 repairs needed).
                </div>
              ) : (
                passport.repair_history.map((att) => (
                  <div
                    key={att.attempt_number}
                    className="p-3 rounded-lg bg-[#FAF6EF] border border-[#E5DDD0] space-y-1.5"
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-mono text-xs font-semibold text-[#B87B1E]">
                        Repair Attempt #{att.attempt_number}
                      </span>
                      <span
                        className={`text-[11px] font-mono px-2 py-0.5 rounded ${
                          att.status === "FIXED_ALL"
                            ? "bg-[#2D7A4D]/15 text-[#2D7A4D]"
                            : "bg-[#C92A2A]/15 text-[#C92A2A]"
                        }`}
                      >
                        {att.status} ({att.passed_after}/{att.total_after})
                      </span>
                    </div>
                    {att.counterexample_input && (
                      <div className="text-xs font-mono space-y-0.5 bg-[#FFFDF9] p-2 rounded border border-[#E5DDD0]">
                        <div>
                          <span className="text-[#7A6C5F]">Counterexample:</span>{" "}
                          <span className="text-[#1F1A17]">{att.counterexample_input}</span>
                        </div>
                        <div>
                          <span className="text-[#2D7A4D]">COBOL Oracle:</span>{" "}
                          <span className="text-[#1F1A17]">{att.cobol_output}</span>
                        </div>
                        <div>
                          <span className="text-[#C92A2A]">Java Before :</span>{" "}
                          <span className="text-[#1F1A17]">{att.java_output_before}</span>
                        </div>
                      </div>
                    )}
                    <div className="text-xs text-[#4F443A] leading-relaxed">
                      <strong className="text-[#1F1A17]">Root Cause:</strong> {att.root_cause}
                    </div>
                  </div>
                ))
              )}
            </div>

            <div className="lg:col-span-7">
              <div className="rounded-lg bg-[#FAF6EF] border border-[#E5DDD0] overflow-hidden">
                <div className="px-3 py-2 border-b border-[#E5DDD0] text-xs font-mono text-[#5C5045]">
                  Unified Diff (Initial Candidate → Final Verified Java)
                </div>
                <pre className="p-3 font-mono text-[11px] leading-5 overflow-x-auto max-h-64">
                  {passport.code_diff.split(/\r?\n/).map((line, i) => {
                    const cls = line.startsWith("+") && !line.startsWith("+++")
                      ? "text-[#2D7A4D] bg-[#2D7A4D]/10 block"
                      : line.startsWith("-") && !line.startsWith("---")
                      ? "text-[#C92A2A] bg-[#C92A2A]/10 block"
                      : line.startsWith("@@")
                      ? "text-[#B87B1E] block"
                      : "text-[#5C5045] block";
                    return (
                      <span key={i} className={cls}>
                        {line}
                      </span>
                    );
                  })}
                </pre>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Dual Execution Table & Residual Risks */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <div className="lg:col-span-8 rounded-xl bg-[#FFFDF9] border border-[#E5DDD0] overflow-hidden flex flex-col">
          <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 border-b border-[#E5DDD0] bg-[#F3ECE1]">
            <div className="text-sm font-semibold text-[#1F1A17]">
              Dual Execution Evidence ({filteredResults.length} shown)
            </div>
            <div className="flex flex-wrap gap-1.5">
              {[
                ["all", "All"],
                ["mismatch", "Mismatches"],
                ["boundary", "Boundary & Rounding"],
                ["baseline", "Baseline"],
                ["invalid", "Invalid"],
                ["generated", "Fuzzed"],
              ].map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => setFilterCat(key)}
                  className={`px-2.5 py-1 rounded text-[11px] font-medium transition ${
                    filterCat === key
                      ? "bg-[#B87B1E] text-[#FFFDF9]"
                      : "bg-[#FAF6EF] text-[#5C5045] border border-[#E5DDD0] hover:border-[#B87B1E]/50"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>

          <div className="overflow-auto max-h-[380px]">
            <table className="w-full text-left border-collapse text-xs">
              <thead className="sticky top-0 bg-[#FAF6EF] border-b border-[#E5DDD0] text-[#6B5E52] uppercase text-[10px]">
                <tr>
                  <th className="py-2.5 px-3 whitespace-nowrap">Case</th>
                  <th className="py-2.5 px-3">Input</th>
                  <th className="py-2.5 px-3 whitespace-nowrap">Category</th>
                  <th className="py-2.5 px-3">GnuCOBOL Oracle</th>
                  <th className="py-2.5 px-3">Java 21 Output</th>
                  <th className="py-2.5 px-3 whitespace-nowrap">Verdict</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E5DDD0] font-mono">
                {filteredResults.map((row) => (
                  <tr key={row.case_id} className="hover:bg-[#F6EFE4]">
                    <td className="py-2 px-3 text-[#6B5E52] whitespace-nowrap">{row.case_id}</td>
                    <td className="py-2 px-3 text-[#1F1A17] break-all">{row.input_data}</td>
                    <td className="py-2 px-3 whitespace-nowrap">
                      <span className="px-1.5 py-0.5 rounded bg-[#EDE4D6] text-[#5C5045] text-[10px] font-sans uppercase">
                        {row.category}
                      </span>
                    </td>
                    <td className="py-2 px-3 text-[#1F1A17] break-all">{row.cobol_output}</td>
                    <td className="py-2 px-3 text-[#1F1A17] break-all">{row.java_output}</td>
                    <td className="py-2 px-3 whitespace-nowrap">
                      {row.matched ? (
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-[#2D7A4D]/15 text-[#2D7A4D] border border-[#2D7A4D]/30 text-[10px] font-sans font-semibold whitespace-nowrap">
                          <Check className="w-3 h-3" /> MATCH
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-[#C92A2A]/15 text-[#C92A2A] border border-[#C92A2A]/30 text-[10px] font-sans font-semibold whitespace-nowrap">
                          <X className="w-3 h-3" /> MISMATCH
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        {/* Residual Risks & Epistemic Caveat */}
        <div className="lg:col-span-4 rounded-xl bg-[#FFFDF9] border border-[#E5DDD0] p-4 flex flex-col justify-between space-y-4">
          <div className="space-y-3">
            <div className="flex items-center gap-2 text-sm font-semibold text-[#1F1A17]">
              <FileWarning className="w-4 h-4 text-[#B87B1E]" />
              Residual Risks &amp; Unverified Paths
            </div>
            <ul className="space-y-2 text-xs text-[#4F443A]">
              {passport.residual_risks.map((risk, idx) => (
                <li
                  key={idx}
                  className="p-2.5 rounded-lg bg-[#FAF6EF] border border-[#E5DDD0] leading-relaxed"
                >
                  {risk}
                </li>
              ))}
            </ul>
          </div>

          <div className="p-3 rounded-lg bg-[#B87B1E]/10 border border-[#B87B1E]/30 text-[11px] text-[#1F1A17] leading-relaxed">
            <div className="font-semibold text-[#B87B1E] mb-1 flex items-center gap-1.5">
              <AlertTriangle className="w-3.5 h-3.5" />
              Epistemic Scope Disclaimer
            </div>
            {passport.epistemic_disclaimer}
          </div>
        </div>
      </div>

      {/* Human Governance Bar */}
      <div className="rounded-xl bg-[#FFFDF9] border border-[#E5DDD0] p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="text-sm font-semibold text-[#1F1A17]">
              Human Sign-Off &amp; Governance Gate
            </div>
            <div className="text-xs text-[#6B5E52]">
              Approve, manually edit Java (auto re-runs full COBOL parity suite), or reject before deployment.
            </div>
          </div>
          {passport.review.reviewed_at && (
            <div className="text-xs font-mono text-[#6B5E52]">
              Last decision: <strong className="text-[#1F1A17]">{passport.review.status}</strong> by{" "}
              {passport.review.reviewer_name}
            </div>
          )}
        </div>

        <div className="grid grid-cols-1 md:grid-cols-12 gap-3 items-center">
          <input
            type="text"
            value={reviewerName}
            onChange={(e) => setReviewerName(e.target.value)}
            placeholder="Reviewer Name"
            className="md:col-span-3 bg-[#FAF6EF] border border-[#E5DDD0] rounded-lg px-3 py-2 text-xs text-[#1F1A17]"
          />
          <input
            type="text"
            value={reviewNotes}
            onChange={(e) => setReviewNotes(e.target.value)}
            placeholder="Review notes / audit justification..."
            className="md:col-span-5 bg-[#FAF6EF] border border-[#E5DDD0] rounded-lg px-3 py-2 text-xs text-[#1F1A17]"
          />
          <div className="md:col-span-4 flex flex-wrap items-center justify-end gap-2">
            <button
              type="button"
              disabled={reviewSubmitting || !reviewerName.trim()}
              onClick={() =>
                onSubmitReview({
                  action: "APPROVE",
                  reviewer_name: reviewerName,
                  notes: reviewNotes || "Approved after reviewing differential evidence.",
                })
              }
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-[#2D7A4D] hover:bg-[#23633D] disabled:opacity-50 text-[#FFFDF9] font-semibold text-xs transition"
            >
              <Check className="w-3.5 h-3.5" /> Approve
            </button>

            <button
              type="button"
              disabled={reviewSubmitting}
              onClick={() => {
                setEditedJava(passport.final_java_code);
                setEditModalOpen(true);
              }}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-[#B87B1E]/15 border border-[#B87B1E] hover:bg-[#B87B1E]/25 text-[#B87B1E] font-semibold text-xs transition"
            >
              <Edit3 className="w-3.5 h-3.5" /> Edit Java &amp; Re-Verify
            </button>

            <button
              type="button"
              disabled={reviewSubmitting || !reviewerName.trim()}
              onClick={() =>
                onSubmitReview({
                  action: "REJECT",
                  reviewer_name: reviewerName,
                  notes: reviewNotes || "Rejected pending manual investigation.",
                })
              }
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-[#C92A2A]/15 border border-[#C92A2A] hover:bg-[#C92A2A]/25 text-[#C92A2A] font-semibold text-xs transition"
            >
              <X className="w-3.5 h-3.5" /> Reject
            </button>
          </div>
        </div>
      </div>

      {/* Edit Java & Re-Verify Modal */}
      {editModalOpen && (
        <div className="fixed inset-0 z-50 bg-[#1F1A17]/45 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="w-full max-w-4xl rounded-xl bg-[#FFFDF9] border border-[#E5DDD0] p-5 space-y-3 shadow-2xl">
            <div className="flex items-center justify-between">
              <div className="text-sm font-semibold text-[#1F1A17]">
                Edit ParityTarget.java &amp; Re-Run GnuCOBOL Differential Suite
              </div>
              <button
                type="button"
                onClick={() => setEditModalOpen(false)}
                className="text-[#5C5045] hover:text-[#1F1A17]"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <textarea
              value={editedJava}
              onChange={(e) => setEditedJava(e.target.value)}
              rows={18}
              className="w-full bg-[#FAF6EF] border border-[#E5DDD0] rounded-lg p-3 font-mono text-xs text-[#1F1A17] focus:outline-none focus:border-[#B87B1E]"
            />
            <div className="flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setEditModalOpen(false)}
                className="px-4 py-2 rounded-lg border border-[#E5DDD0] text-xs text-[#5C5045]"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={reviewSubmitting || !reviewerName.trim()}
                onClick={async () => {
                  await onSubmitReview({
                    action: "EDIT",
                    reviewer_name: reviewerName,
                    notes: reviewNotes || "Human edit re-verified against GnuCOBOL oracle.",
                    edited_java_code: editedJava,
                  });
                  setEditModalOpen(false);
                }}
                className="px-4 py-2 rounded-lg bg-[#B87B1E] text-[#FFFDF9] font-semibold text-xs"
              >
                {reviewSubmitting ? "Re-compiling & Verifying..." : "Save Edit & Re-Verify"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
