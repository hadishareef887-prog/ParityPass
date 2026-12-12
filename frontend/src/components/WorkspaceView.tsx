import React, { useMemo, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Code2,
  Play,
  Sparkles,
  Upload,
} from "lucide-react";
import type { BehaviorPassport, FixtureInfo, RuleItem } from "../types";
import { CodePane } from "./CodePane";

interface WorkspaceViewProps {
  fixtures: FixtureInfo[];
  selectedModule: string;
  cobolSource: string;
  customInputsRaw: string;
  runFuzz: boolean;
  mockLlm: boolean;
  geminiConfigured: boolean;
  running: boolean;
  activeStep: number;
  passport: BehaviorPassport | null;
  onSelectFixture: (moduleName: string) => void;
  onChangeModuleName: (name: string) => void;
  onChangeCobolSource: (src: string) => void;
  onChangeCustomInputs: (raw: string) => void;
  onToggleFuzz: (v: boolean) => void;
  onToggleMockLlm: (v: boolean) => void;
  onRun: () => void;
}

const PIPELINE_STEPS = [
  "1. Compile COBOL",
  "2. Rule Ledger",
  "3. Translate Java",
  "4. Dual Parity",
  "5. Bounded Repair",
  "6. Behavior Passport",
];

export const WorkspaceView: React.FC<WorkspaceViewProps> = ({
  fixtures,
  selectedModule,
  cobolSource,
  customInputsRaw,
  runFuzz,
  mockLlm,
  geminiConfigured,
  running,
  activeStep,
  passport,
  onSelectFixture,
  onChangeModuleName,
  onChangeCobolSource,
  onChangeCustomInputs,
  onToggleFuzz,
  onToggleMockLlm,
  onRun,
}) => {
  const [selectedRuleId, setSelectedRuleId] = useState<string | null>(null);
  const [editingCobol, setEditingCobol] = useState(false);

  const rules: RuleItem[] = passport?.rule_ledger.rules ?? [];

  const activeMapping = useMemo(() => {
    if (!selectedRuleId || !passport) return null;
    return (
      passport.traceability_matrix.find(
        (m) => m.rule_id.toUpperCase() === selectedRuleId.toUpperCase()
      ) || null
    );
  }, [selectedRuleId, passport]);

  const activeRule = useMemo(() => {
    if (!selectedRuleId) return null;
    return rules.find((r) => r.rule_id === selectedRuleId) || null;
  }, [selectedRuleId, rules]);

  const cobolHighlight: [number, number] | null = activeMapping
    ? [activeMapping.cobol_start_line, activeMapping.cobol_end_line]
    : activeRule
    ? [activeRule.start_line, activeRule.end_line]
    : null;

  const javaHighlight: [number, number] | null =
    activeMapping && activeMapping.java_start_line > 0
      ? [activeMapping.java_start_line, activeMapping.java_end_line]
      : null;

  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === "string") {
        onChangeModuleName(file.name.replace(/\.(cbl|cob)$/i, "").toUpperCase());
        onChangeCobolSource(reader.result);
        setEditingCobol(false);
      }
    };
    reader.readAsText(file);
  };

  return (
    <div className="space-y-4">
      {/* Control Bar */}
      <div className="rounded-xl bg-[#FFFDF9] border border-[#E5DDD0] p-4">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="flex flex-wrap items-center gap-3">
            <div>
              <label className="block text-[11px] uppercase tracking-wider text-[#6B5E52] mb-1">
                Legacy COBOL Fixture / Custom Module
              </label>
              <div className="flex items-center gap-2">
                <select
                  value={
                    fixtures.some((f) => f.module_name === selectedModule)
                      ? selectedModule
                      : "__CUSTOM__"
                  }
                  onChange={(e) => {
                    if (e.target.value !== "__CUSTOM__") {
                      onSelectFixture(e.target.value);
                      setEditingCobol(false);
                      setSelectedRuleId(null);
                    } else {
                      setEditingCobol(true);
                    }
                  }}
                  className="bg-[#FAF6EF] border border-[#E5DDD0] rounded-lg px-3 py-2 text-sm text-[#1F1A17] focus:outline-none focus:border-[#B87B1E]"
                >
                  {fixtures.map((f) => (
                    <option key={f.module_name} value={f.module_name}>
                      {f.display_name}
                    </option>
                  ))}
                  <option value="__CUSTOM__">Custom / Paste COBOL...</option>
                </select>

                <label className="cursor-pointer inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-[#FAF6EF] border border-[#E5DDD0] hover:border-[#B87B1E]/60 text-xs text-[#5C5045] transition">
                  <Upload className="w-3.5 h-3.5 text-[#B87B1E]" />
                  Upload .cbl
                  <input
                    type="file"
                    accept=".cbl,.cob,.txt"
                    className="hidden"
                    onChange={handleFileUpload}
                  />
                </label>

                <button
                  type="button"
                  onClick={() => setEditingCobol((v) => !v)}
                  className={`inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border text-xs transition ${
                    editingCobol
                      ? "bg-[#B87B1E]/15 border-[#B87B1E] text-[#B87B1E]"
                      : "bg-[#FAF6EF] border-[#E5DDD0] text-[#5C5045] hover:border-[#B87B1E]/60"
                  }`}
                >
                  <Code2 className="w-3.5 h-3.5" />
                  {editingCobol ? "Done Editing COBOL" : "Edit / Paste COBOL"}
                </button>
              </div>
            </div>

            <div className="min-w-[260px]">
              <label className="block text-[11px] uppercase tracking-wider text-[#6B5E52] mb-1">
                Custom Test Inputs (JSON array or one per line)
              </label>
              <input
                type="text"
                value={customInputsRaw}
                onChange={(e) => onChangeCustomInputs(e.target.value)}
                placeholder='e.g. 1000.00|30|S, 250.55|95|P'
                className="w-full bg-[#FAF6EF] border border-[#E5DDD0] rounded-lg px-3 py-2 text-xs font-mono text-[#1F1A17] placeholder:text-[#9C8D7E] focus:outline-none focus:border-[#B87B1E]"
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-4">
            <label className="inline-flex items-center gap-2 text-xs text-[#5C5045] cursor-pointer select-none">
              <input
                type="checkbox"
                checked={runFuzz}
                onChange={(e) => onToggleFuzz(e.target.checked)}
                className="accent-[#B87B1E] rounded"
              />
              Seeded Fuzz (seed=42)
            </label>

            <label
              className="inline-flex items-center gap-2 text-xs text-[#5C5045] cursor-pointer select-none"
              title="Use deterministic offline CI mock instead of live Gemini API"
            >
              <input
                type="checkbox"
                checked={mockLlm}
                onChange={(e) => onToggleMockLlm(e.target.checked)}
                className="accent-[#B87B1E] rounded"
              />
              Mock CI Mode {!geminiConfigured && "(No Key)"}
            </label>

            <button
              type="button"
              onClick={onRun}
              disabled={running || !cobolSource.trim()}
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-[#B87B1E] hover:bg-[#9F6815] disabled:opacity-50 text-[#FFFDF9] font-semibold text-sm transition shadow-lg shadow-[#B87B1E]/10"
            >
              <Play className="w-4 h-4 fill-current" />
              {running ? "Running Pipeline..." : "Verify & Translate"}
            </button>
          </div>
        </div>

        {/* 6-Stage Progress Strip */}
        <div className="mt-4 pt-3 border-t border-[#E5DDD0] grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2">
          {PIPELINE_STEPS.map((label, idx) => {
            const done = !running && passport !== null;
            const isCurrent = running && activeStep === idx;
            const isPast = running && activeStep > idx;
            return (
              <div
                key={label}
                className={`flex items-center gap-2 px-2.5 py-1.5 rounded-lg border text-xs font-medium transition ${
                  done || isPast
                    ? "bg-[#2D7A4D]/10 border-[#2D7A4D]/40 text-[#2D7A4D]"
                    : isCurrent
                    ? "bg-[#B87B1E]/15 border-[#B87B1E] text-[#B87B1E] animate-pulse"
                    : "bg-[#F6EFE4] border-[#E5DDD0] text-[#7A6C5F]"
                }`}
              >
                <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
                <span className="truncate">{label}</span>
              </div>
            );
          })}
        </div>
      </div>

      {/* Optional Editable COBOL Drawer */}
      {editingCobol && (
        <div className="rounded-xl bg-[#FFFDF9] border border-[#B87B1E]/40 p-4 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-[#B87B1E] uppercase tracking-wider">
              Edit COBOL Source ({selectedModule})
            </span>
            <input
              type="text"
              value={selectedModule}
              onChange={(e) => onChangeModuleName(e.target.value)}
              className="bg-[#FAF6EF] border border-[#E5DDD0] rounded px-2.5 py-1 text-xs font-mono text-[#1F1A17]"
              placeholder="MODULE-NAME"
            />
          </div>
          <textarea
            value={cobolSource}
            onChange={(e) => onChangeCobolSource(e.target.value)}
            rows={10}
            className="w-full bg-[#FAF6EF] border border-[#E5DDD0] rounded-lg p-3 font-mono text-xs text-[#1F1A17] focus:outline-none focus:border-[#B87B1E]"
          />
        </div>
      )}

      {/* 3-Column Synchronized Traceability View */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        {/* Left: COBOL Source */}
        <div className="lg:col-span-4">
          <CodePane
            title={`Legacy COBOL — ${selectedModule}`}
            subtitle="GnuCOBOL Reference Oracle"
            code={cobolSource}
            highlightRange={cobolHighlight}
            highlightColor="gold"
            badgeText={
              cobolHighlight
                ? `L${cobolHighlight[0]}–L${cobolHighlight[1]}`
                : "Oracle"
            }
          />
        </div>

        {/* Middle: Interactive Rule Ledger */}
        <div className="lg:col-span-4 flex flex-col rounded-xl bg-[#FFFDF9] border border-[#E5DDD0] overflow-hidden h-[560px]">
          <div className="flex items-center justify-between px-4 py-2.5 border-b border-[#E5DDD0] bg-[#F3ECE1]">
            <div>
              <div className="text-sm font-semibold text-[#1F1A17] flex items-center gap-1.5">
                <Sparkles className="w-4 h-4 text-[#B87B1E]" />
                Gemini Rule Ledger
              </div>
              <div className="text-xs text-[#6B5E52]">
                Click any rule to synchronize COBOL &amp; Java lines
              </div>
            </div>
            <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-[#EDE4D6] text-[#1F1A17]">
              {rules.length} rules
            </span>
          </div>

          <div className="flex-1 overflow-y-auto p-3 space-y-2.5">
            {!passport ? (
              <div className="h-full flex flex-col items-center justify-center text-center px-6 text-[#7A6C5F] text-xs space-y-2">
                <Sparkles className="w-6 h-6 text-[#B87B1E]/60" />
                <p>
                  Click <strong className="text-[#1F1A17]">Verify &amp; Translate</strong> to extract
                  the Rule Ledger, generate Java 21, and execute differential tests against compiled GnuCOBOL.
                </p>
              </div>
            ) : (
              <>
                {passport.unsupported_constructs.length > 0 && (
                  <div className="p-2.5 rounded-lg bg-[#C92A2A]/10 border border-[#C92A2A]/40 text-xs text-[#1F1A17] space-y-1">
                    <div className="font-semibold text-[#C92A2A] flex items-center gap-1.5">
                      <AlertTriangle className="w-3.5 h-3.5" />
                      Unsupported Constructs Detected
                    </div>
                    {passport.unsupported_constructs.map((uc, i) => (
                      <div key={i} className="text-[#5C5045] text-[11px]">
                        • {uc}
                      </div>
                    ))}
                  </div>
                )}

                {rules.map((rule) => {
                  const isSelected = selectedRuleId === rule.rule_id;
                  const map = passport.traceability_matrix.find(
                    (m) => m.rule_id.toUpperCase() === rule.rule_id.toUpperCase()
                  );
                  return (
                    <button
                      key={rule.rule_id}
                      type="button"
                      onClick={() =>
                        setSelectedRuleId(isSelected ? null : rule.rule_id)
                      }
                      className={`w-full text-left p-3 rounded-lg border transition ${
                        isSelected
                          ? "bg-[#B87B1E]/12 border-[#B87B1E] shadow-md shadow-[#B87B1E]/5"
                          : "bg-[#F8F3EA] border-[#E5DDD0] hover:border-[#B87B1E]/50"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2 mb-1">
                        <span className="font-mono text-xs font-semibold px-2 py-0.5 rounded bg-[#B87B1E]/20 text-[#B87B1E]">
                          {rule.rule_id}
                        </span>
                        <span className="font-mono text-[11px] text-[#6B5E52]">
                          COBOL L{rule.start_line}–{rule.end_line}
                          {map && map.java_start_line > 0
                            ? ` ↔ Java L${map.java_start_line}–${map.java_end_line}`
                            : ""}
                        </span>
                      </div>
                      <div className="text-xs font-semibold text-[#1F1A17] mb-1">
                        {rule.title}
                      </div>
                      <div className="text-[11px] text-[#4F443A] leading-relaxed">
                        {rule.description}
                      </div>
                      {(rule.thresholds.length > 0 || rule.edge_cases.length > 0) && (
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          {rule.thresholds.map((t, idx) => (
                            <span
                              key={`th-${idx}`}
                              className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-[#EDE4D6] text-[#B87B1E]"
                            >
                              {t}
                            </span>
                          ))}
                          {rule.edge_cases.map((ec, idx) => (
                            <span
                              key={`ec-${idx}`}
                              className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-[#F1E9DC] text-[#5C5045]"
                            >
                              {ec}
                            </span>
                          ))}
                        </div>
                      )}
                    </button>
                  );
                })}
              </>
            )}
          </div>
        </div>

        {/* Right: Target Java 21 */}
        <div className="lg:col-span-4">
          <CodePane
            title="Target Java 21 — ParityTarget.java"
            subtitle={
              passport
                ? `BigDecimal · ${passport.repairs_applied} bounded repair(s) applied`
                : "Generated after Rule Ledger extraction"
            }
            code={passport?.final_java_code || ""}
            highlightRange={javaHighlight}
            highlightColor="sage"
            badgeText={
              javaHighlight
                ? `L${javaHighlight[0]}–L${javaHighlight[1]}`
                : "BigDecimal"
            }
            emptyMessage="Run verification to generate and trace ParityTarget.java."
          />
        </div>
      </div>
    </div>
  );
};
