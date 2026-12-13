import React, { useMemo, useState } from "react";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Code2,
  History,
  Loader2,
  Play,
  Sparkles,
  Square,
  Upload,
  XCircle,
} from "lucide-react";
import type {
  BehaviorPassport,
  FixtureInfo,
  LiveTestCaseRow,
  RuleItem,
  RuleLedger,
  RuleLineMapping,
  StageState,
  StreamLogItem,
} from "../types";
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
  stageStates: StageState[];
  stageMessage: string;
  passport: BehaviorPassport | null;
  liveLedger: RuleLedger | null;
  liveJavaCode: string;
  liveTraceMatrix: RuleLineMapping[];
  liveUnsupported: string[];
  liveTestProgress: {
    attempt: number;
    completed: number;
    total: number;
    passed: number;
    failed: number;
  } | null;
  liveTestRows: LiveTestCaseRow[];
  streamLogs: StreamLogItem[];
  hasSavedForModule: boolean;
  onSelectFixture: (moduleName: string) => void;
  onChangeModuleName: (name: string) => void;
  onChangeCobolSource: (src: string) => void;
  onChangeCustomInputs: (raw: string) => void;
  onToggleFuzz: (v: boolean) => void;
  onToggleMockLlm: (v: boolean) => void;
  onRun: () => void;
  onCancelRun: () => void;
  onLoadSaved: () => void;
  onOpenPassportTab: () => void;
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
  stageStates,
  stageMessage,
  passport,
  liveLedger,
  liveJavaCode,
  liveTraceMatrix,
  liveUnsupported,
  liveTestProgress,
  liveTestRows,
  streamLogs,
  hasSavedForModule,
  onSelectFixture,
  onChangeModuleName,
  onChangeCobolSource,
  onChangeCustomInputs,
  onToggleFuzz,
  onToggleMockLlm,
  onRun,
  onCancelRun,
  onLoadSaved,
  onOpenPassportTab,
}) => {
  const [selectedRuleId, setSelectedRuleId] = useState<string | null>(null);
  const [editingCobol, setEditingCobol] = useState(false);
  const [showLiveFeed, setShowLiveFeed] = useState(true);

  const effectiveLedger = liveLedger ?? passport?.rule_ledger ?? null;
  const effectiveJava = liveJavaCode || passport?.final_java_code || "";
  const effectiveTrace =
    liveTraceMatrix.length > 0 ? liveTraceMatrix : passport?.traceability_matrix ?? [];
  const effectiveUnsupported =
    liveUnsupported.length > 0 ? liveUnsupported : passport?.unsupported_constructs ?? [];
  const rules: RuleItem[] = effectiveLedger?.rules ?? [];

  const cobolLineCount = cobolSource ? cobolSource.split(/\r?\n/).length : 0;

  const activeMapping = useMemo(() => {
    if (!selectedRuleId) return null;
    return (
      effectiveTrace.find(
        (m) => m.rule_id.toUpperCase() === selectedRuleId.toUpperCase()
      ) || null
    );
  }, [selectedRuleId, effectiveTrace]);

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
        onChangeModuleName(file.name.replace(/\.(cbl|cob|cpy)$/i, "").toUpperCase());
        onChangeCobolSource(reader.result);
        setEditingCobol(false);
        setSelectedRuleId(null);
      }
    };
    reader.readAsText(file);
  };

  const progressPct =
    liveTestProgress && liveTestProgress.total > 0
      ? Math.round((liveTestProgress.completed / liveTestProgress.total) * 100)
      : 0;

  return (
    <div className="space-y-4">
      {/* Control Bar */}
      <div className="rounded-xl bg-[#FFFDF9] border border-[#E5DDD0] p-4 space-y-3">
        <div className="flex flex-col xl:flex-row xl:items-end justify-between gap-4">
          <div className="flex flex-wrap items-end gap-3 flex-1">
            <div className="min-w-[260px] flex-1 sm:flex-none">
              <label className="block text-[11px] uppercase tracking-wider text-[#6B5E52] mb-1">
                Legacy COBOL Module ({cobolLineCount} lines)
              </label>
              <div className="flex flex-wrap items-center gap-2">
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
                  className="max-w-full bg-[#FAF6EF] border border-[#E5DDD0] rounded-lg px-3 py-2 text-sm text-[#1F1A17] focus:outline-none focus:border-[#B87B1E]"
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
                    accept=".cbl,.cob,.cpy,.txt"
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
                  {editingCobol ? "Done Editing" : "Edit / Paste"}
                </button>
              </div>
            </div>

            <div className="min-w-[240px] flex-1 max-w-md">
              <label className="block text-[11px] uppercase tracking-wider text-[#6B5E52] mb-1">
                Custom Test Inputs (JSON array or one per line)
              </label>
              <input
                type="text"
                value={customInputsRaw}
                onChange={(e) => onChangeCustomInputs(e.target.value)}
                placeholder="e.g. 1000.00|30|S, 250.55|95|P"
                className="w-full bg-[#FAF6EF] border border-[#E5DDD0] rounded-lg px-3 py-2 text-xs font-mono text-[#1F1A17] placeholder:text-[#9C8D7E] focus:outline-none focus:border-[#B87B1E]"
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3">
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

            {!running && hasSavedForModule && !passport && (
              <button
                type="button"
                onClick={onLoadSaved}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-[#FAF6EF] border border-[#E5DDD0] hover:border-[#B87B1E] text-xs font-medium text-[#5C5045] transition"
              >
                <History className="w-3.5 h-3.5 text-[#B87B1E]" />
                Load Last Saved Run
              </button>
            )}

            {running ? (
              <button
                type="button"
                onClick={onCancelRun}
                className="inline-flex items-center gap-2 px-4 py-2.5 rounded-lg bg-[#C92A2A] hover:bg-[#a82222] text-[#FFFDF9] font-semibold text-sm transition"
              >
                <Square className="w-3.5 h-3.5 fill-current" />
                Stop Stream
              </button>
            ) : (
              <button
                type="button"
                onClick={onRun}
                disabled={!cobolSource.trim()}
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-[#B87B1E] hover:bg-[#9F6815] disabled:opacity-50 text-[#FFFDF9] font-semibold text-sm transition shadow-lg shadow-[#B87B1E]/10"
              >
                <Play className="w-4 h-4 fill-current" />
                Verify &amp; Translate Live
              </button>
            )}
          </div>
        </div>

        {/* Real 6-Stage Streaming Progress Strip */}
        <div className="pt-3 border-t border-[#E5DDD0] grid grid-cols-2 sm:grid-cols-3 md:grid-cols-6 gap-2">
          {PIPELINE_STEPS.map((label, idx) => {
            const st = stageStates[idx] || "pending";
            return (
              <div
                key={label}
                className={`flex items-center gap-2 px-2.5 py-1.5 rounded-lg border text-xs font-medium transition ${
                  st === "done"
                    ? "bg-[#2D7A4D]/10 border-[#2D7A4D]/40 text-[#2D7A4D]"
                    : st === "active"
                    ? "bg-[#B87B1E]/15 border-[#B87B1E] text-[#B87B1E]"
                    : st === "error"
                    ? "bg-[#C92A2A]/10 border-[#C92A2A]/40 text-[#C92A2A]"
                    : "bg-[#F6EFE4] border-[#E5DDD0] text-[#7A6C5F]"
                }`}
              >
                {st === "active" ? (
                  <Loader2 className="w-3.5 h-3.5 shrink-0 animate-spin" />
                ) : st === "error" ? (
                  <XCircle className="w-3.5 h-3.5 shrink-0" />
                ) : (
                  <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
                )}
                <span className="truncate">{label}</span>
              </div>
            );
          })}
        </div>

        {/* Live Telemetry & Test Stream Bar */}
        {(running || streamLogs.length > 0 || liveTestProgress || passport) && (
          <div className="rounded-lg bg-[#F8F3EA] border border-[#E5DDD0] p-3 space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2 text-xs text-[#1F1A17] min-w-0">
                <Activity
                  className={`w-4 h-4 shrink-0 ${
                    running ? "text-[#B87B1E] animate-pulse" : "text-[#2D7A4D]"
                  }`}
                />
                <span className="font-medium truncate">
                  {stageMessage ||
                    (passport
                      ? `Completed ${passport.module_name}: ${passport.passed_count}/${passport.total_count} matching (${passport.parity_rate_pct}%)`
                      : "Ready")}
                </span>
              </div>

              <div className="flex flex-wrap items-center gap-2 text-[11px] font-mono">
                {liveTestProgress && (
                  <>
                    <span className="px-2 py-0.5 rounded bg-[#FFFDF9] border border-[#E5DDD0] text-[#5C5045]">
                      Attempt #{liveTestProgress.attempt}: {liveTestProgress.completed}/
                      {liveTestProgress.total} ({progressPct}%)
                    </span>
                    <span className="px-2 py-0.5 rounded bg-[#2D7A4D]/12 text-[#2D7A4D]">
                      {liveTestProgress.passed} match
                    </span>
                    {liveTestProgress.failed > 0 && (
                      <span className="px-2 py-0.5 rounded bg-[#C92A2A]/12 text-[#C92A2A]">
                        {liveTestProgress.failed} fail
                      </span>
                    )}
                  </>
                )}

                {passport && !running && (
                  <button
                    type="button"
                    onClick={onOpenPassportTab}
                    className="px-2.5 py-0.5 rounded bg-[#B87B1E] text-[#FFFDF9] font-sans font-semibold hover:bg-[#9F6815] transition"
                  >
                    Open Full Passport →
                  </button>
                )}

                <button
                  type="button"
                  onClick={() => setShowLiveFeed((v) => !v)}
                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-[#FFFDF9] border border-[#E5DDD0] text-[#5C5045] hover:border-[#B87B1E]"
                >
                  {showLiveFeed ? (
                    <>
                      Hide Stream <ChevronUp className="w-3 h-3" />
                    </>
                  ) : (
                    <>
                      Show Stream <ChevronDown className="w-3 h-3" />
                    </>
                  )}
                </button>
              </div>
            </div>

            {liveTestProgress && liveTestProgress.total > 0 && (
              <div className="w-full h-1.5 rounded-full bg-[#E5DDD0] overflow-hidden">
                <div
                  className={`h-full transition-all duration-200 ${
                    liveTestProgress.failed > 0 ? "bg-[#B87B1E]" : "bg-[#2D7A4D]"
                  }`}
                  style={{ width: `${progressPct}%` }}
                />
              </div>
            )}

            {showLiveFeed && (streamLogs.length > 0 || liveTestRows.length > 0) && (
              <div className="grid grid-cols-1 lg:grid-cols-12 gap-3 pt-1">
                {/* Step Event Console */}
                <div className="lg:col-span-5 rounded-lg bg-[#FFFDF9] border border-[#E5DDD0] p-2.5 max-h-40 overflow-y-auto font-mono text-[11px] space-y-1">
                  {streamLogs.map((item) => (
                    <div key={item.id} className="flex items-start gap-2 leading-4">
                      <span className="text-[#9C8D7E] shrink-0">{item.timestamp}</span>
                      <span
                        className={
                          item.level === "success"
                            ? "text-[#2D7A4D]"
                            : item.level === "warn"
                            ? "text-[#B87B1E]"
                            : item.level === "error"
                            ? "text-[#C92A2A]"
                            : "text-[#4F443A]"
                        }
                      >
                        {item.text}
                      </span>
                    </div>
                  ))}
                </div>

                {/* Live Case-by-Case Oracle vs Java Comparison Feed */}
                <div className="lg:col-span-7 rounded-lg bg-[#FFFDF9] border border-[#E5DDD0] max-h-40 overflow-y-auto">
                  {liveTestRows.length === 0 ? (
                    <div className="p-3 text-center text-[11px] text-[#8C7D6E]">
                      Waiting for dual GnuCOBOL vs Java 21 test executions...
                    </div>
                  ) : (
                    <table className="w-full text-[11px] font-mono">
                      <thead className="bg-[#F3ECE1] text-[#6B5E52] sticky top-0">
                        <tr>
                          <th className="text-left px-2 py-1">Case</th>
                          <th className="text-left px-2 py-1">Input</th>
                          <th className="text-left px-2 py-1">COBOL</th>
                          <th className="text-left px-2 py-1">Java 21</th>
                          <th className="text-right px-2 py-1">Verdict</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#EDE4D6]">
                        {liveTestRows.slice(-18).reverse().map((row) => (
                          <tr key={`${row.case_id}-${row.java_output}`} className="hover:bg-[#FAF6EF]">
                            <td className="px-2 py-1 text-[#6B5E52]">{row.case_id}</td>
                            <td className="px-2 py-1 text-[#1F1A17] truncate max-w-[140px]">
                              {row.input_data}
                            </td>
                            <td className="px-2 py-1 text-[#2D7A4D] truncate max-w-[140px]">
                              {row.cobol_output}
                            </td>
                            <td
                              className={`px-2 py-1 truncate max-w-[140px] ${
                                row.matched ? "text-[#1F1A17]" : "text-[#C92A2A]"
                              }`}
                            >
                              {row.java_output}
                            </td>
                            <td className="px-2 py-1 text-right">
                              <span
                                className={`px-1.5 py-0.5 rounded text-[10px] font-semibold ${
                                  row.matched
                                    ? "bg-[#2D7A4D]/12 text-[#2D7A4D]"
                                    : "bg-[#C92A2A]/12 text-[#C92A2A]"
                                }`}
                              >
                                {row.matched ? "MATCH" : "DRIFT"}
                              </span>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Optional Editable COBOL Drawer */}
      {editingCobol && (
        <div className="rounded-xl bg-[#FFFDF9] border border-[#B87B1E]/40 p-4 space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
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
            subtitle={`GnuCOBOL Reference Oracle · ${cobolLineCount} lines`}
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

        {/* Middle: Interactive Rule Ledger (Streams in right after Step 2!) */}
        <div className="lg:col-span-4 flex flex-col rounded-xl bg-[#FFFDF9] border border-[#E5DDD0] overflow-hidden h-[420px] sm:h-[480px] lg:h-[560px]">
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
            {!effectiveLedger ? (
              <div className="h-full flex flex-col items-center justify-center text-center px-6 text-[#7A6C5F] text-xs space-y-2">
                {stageStates[1] === "active" ? (
                  <>
                    <Loader2 className="w-6 h-6 text-[#B87B1E] animate-spin" />
                    <p className="text-[#B87B1E] font-medium">
                      Gemini is reading {cobolLineCount} lines of {selectedModule} and extracting business rules...
                    </p>
                  </>
                ) : (
                  <>
                    <Sparkles className="w-6 h-6 text-[#B87B1E]/60" />
                    <p>
                      Click <strong className="text-[#1F1A17]">Verify &amp; Translate Live</strong> to
                      compile COBOL, extract rules step-by-step, generate Java 21, and stream dual parity runs live.
                    </p>
                  </>
                )}
              </div>
            ) : (
              <>
                {effectiveUnsupported.length > 0 && (
                  <div className="p-2.5 rounded-lg bg-[#C92A2A]/10 border border-[#C92A2A]/40 text-xs text-[#1F1A17] space-y-1">
                    <div className="font-semibold text-[#C92A2A] flex items-center gap-1.5">
                      <AlertTriangle className="w-3.5 h-3.5" />
                      Unsupported Constructs Detected
                    </div>
                    {effectiveUnsupported.map((uc, i) => (
                      <div key={i} className="text-[#5C5045] text-[11px]">
                        • {uc}
                      </div>
                    ))}
                  </div>
                )}

                {rules.map((rule) => {
                  const isSelected = selectedRuleId === rule.rule_id;
                  const map = effectiveTrace.find(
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

        {/* Right: Target Java 21 (Populates live on Step 3 & updates live on repairs!) */}
        <div className="lg:col-span-4">
          <CodePane
            title="Target Java 21 — ParityTarget.java"
            subtitle={
              passport
                ? `BigDecimal · ${passport.repairs_applied} bounded repair(s) applied`
                : stageStates[4] === "active"
                ? "Repairing Java from counterexample..."
                : liveJavaCode
                ? `Candidate generated (${liveJavaCode.split(/\r?\n/).length} lines) — verifying parity...`
                : "Generated live after Rule Ledger extraction"
            }
            code={effectiveJava}
            highlightRange={javaHighlight}
            highlightColor="sage"
            badgeText={
              javaHighlight
                ? `L${javaHighlight[0]}–L${javaHighlight[1]}`
                : "BigDecimal"
            }
            loadingText={
              stageStates[2] === "active"
                ? `Gemini translating ${selectedModule} into Java 21 BigDecimal...`
                : null
            }
            emptyMessage="Click Verify & Translate Live to watch Java 21 appear here."
          />
        </div>
      </div>
    </div>
  );
};
