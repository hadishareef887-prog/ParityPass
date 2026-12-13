import React, { useEffect, useMemo, useRef, useState } from "react";
import { AlertCircle, ShieldCheck, Terminal } from "lucide-react";
import { api } from "./api";
import type {
  BaselineComparisonReport,
  BehaviorPassport,
  FixtureInfo,
  HealthResponse,
  LiveTestCaseRow,
  PipelineStreamEvent,
  RuleLedger,
  RuleLineMapping,
  StageState,
  StreamLogItem,
  WorkspaceFileItem,
} from "./types";
import { WorkspaceView } from "./components/WorkspaceView";
import { WholeWorkspaceView } from "./components/WholeWorkspaceView";
import { PassportView } from "./components/PassportView";
import { BaselineEvalView } from "./components/BaselineEvalView";

type TabId = "workspace" | "whole" | "passport" | "eval";

const INITIAL_STAGES: StageState[] = [
  "pending",
  "pending",
  "pending",
  "pending",
  "pending",
  "pending",
];

function nowTime(): string {
  return new Date().toLocaleTimeString([], {
    hour12: false,
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function parseCustomInputs(raw: string): string[] {
  const trimmed = raw.trim();
  if (!trimmed) return [];
  if (trimmed.startsWith("[")) {
    try {
      const parsed = JSON.parse(trimmed);
      if (Array.isArray(parsed)) {
        return parsed.map((v) => String(v).trim()).filter(Boolean);
      }
    } catch {
      // Fall through to line/comma parsing
    }
  }
  return trimmed
    .split(/[\r\n,]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

export function App() {
  const [tab, setTab] = useState<TabId>("workspace");
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [fixtures, setFixtures] = useState<FixtureInfo[]>([]);
  const [selectedModule, setSelectedModule] = useState<string>("INV-FEE");
  const [cobolSource, setCobolSource] = useState<string>("");
  const [customInputsRaw, setCustomInputsRaw] = useState<string>("");
  const [runFuzz, setRunFuzz] = useState<boolean>(true);
  const [mockLlm, setMockLlm] = useState<boolean>(false);

  const [running, setRunning] = useState<boolean>(false);
  const [stageStates, setStageStates] = useState<StageState[]>(INITIAL_STAGES);
  const [stageMessage, setStageMessage] = useState<string>(
    "Ready — choose a COBOL fixture or open a whole workspace to begin live conversion."
  );
  const [liveLedger, setLiveLedger] = useState<RuleLedger | null>(null);
  const [liveJavaCode, setLiveJavaCode] = useState<string>("");
  const [liveTraceMatrix, setLiveTraceMatrix] = useState<RuleLineMapping[]>([]);
  const [liveUnsupported, setLiveUnsupported] = useState<string[]>([]);
  const [liveTestProgress, setLiveTestProgress] = useState<{
    attempt: number;
    completed: number;
    total: number;
    passed: number;
    failed: number;
  } | null>(null);
  const [liveTestRows, setLiveTestRows] = useState<LiveTestCaseRow[]>([]);
  const [streamLogs, setStreamLogs] = useState<StreamLogItem[]>([]);

  const [passport, setPassport] = useState<BehaviorPassport | null>(null);
  const [passportsHistory, setPassportsHistory] = useState<BehaviorPassport[]>(
    []
  );
  const [reviewSubmitting, setReviewSubmitting] = useState<boolean>(false);

  const [evalReport, setEvalReport] = useState<BaselineComparisonReport | null>(
    null
  );
  const [evalLoading, setEvalLoading] = useState<boolean>(false);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const logSeqRef = useRef<number>(0);
  const activeAttemptRef = useRef<number>(0);

  const appendLog = (level: StreamLogItem["level"], text: string) => {
    const nextId = ++logSeqRef.current;
    const entry: StreamLogItem = {
      id: nextId,
      timestamp: nowTime(),
      level,
      text,
    };
    setStreamLogs((prev) =>
      prev.some((item) => item.id === nextId)
        ? prev
        : [...prev.slice(-119), entry]
    );
  };

  const resetLiveState = (message: string) => {
    activeAttemptRef.current = 0;
    setStageStates([...INITIAL_STAGES]);
    setStageMessage(message);
    setLiveLedger(null);
    setLiveJavaCode("");
    setLiveTraceMatrix([]);
    setLiveUnsupported([]);
    setLiveTestProgress(null);
    setLiveTestRows([]);
    setStreamLogs([]);
    setPassport(null);
  };

  useEffect(() => {
    const loadInitialData = async () => {
      try {
        const [h, fx] = await Promise.all([api.health(), api.fixtures()]);
        setHealth(h);
        setFixtures(fx);
        const firstModule = fx[0]?.module_name ?? "INV-FEE";
        if (fx.length > 0) {
          setSelectedModule(firstModule);
          setCobolSource(fx[0].cobol_source);
        }
        setMockLlm(!h.gemini_configured);
      } catch (err) {
        setErrorBanner(
          `Backend not reachable yet: ${
            err instanceof Error ? err.message : String(err)
          }`
        );
      }

      try {
        const list = await api.listPassports();
        setPassportsHistory(list);
      } catch {
        // Optional history on clean workspace
      }

      try {
        const evalData = await api.getLatestEval();
        setEvalReport(evalData);
      } catch {
        // Optional until baseline eval is run
      }
    };

    void loadInitialData();
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  const hasSavedForModule = useMemo(
    () => passportsHistory.some((p) => p.module_name === selectedModule),
    [passportsHistory, selectedModule]
  );

  const handleSelectFixture = (moduleName: string) => {
    const fx = fixtures.find((f) => f.module_name === moduleName);
    if (!fx) return;
    abortRef.current?.abort();
    abortRef.current = null;
    setRunning(false);
    setSelectedModule(fx.module_name);
    setCobolSource(fx.cobol_source);
    setCustomInputsRaw("");
    setErrorBanner(null);
    resetLiveState(
      `Loaded ${fx.module_name} (${fx.numbered_lines.length} lines). Click Verify & Translate Live to run step-by-step.`
    );
  };

  const handleLoadSaved = () => {
    const matching =
      passportsHistory.find((p) => p.module_name === selectedModule) ?? null;
    if (!matching) return;
    abortRef.current?.abort();
    abortRef.current = null;
    setRunning(false);
    setPassport(matching);
    setStageStates(["done", "done", "done", "done", "done", "done"]);
    setStageMessage(
      `Loaded archived Behavior Passport ${matching.passport_id} (${matching.passed_count}/${matching.total_count}). Click Verify & Translate Live for a fresh run.`
    );
    setLiveLedger(matching.rule_ledger);
    setLiveJavaCode(matching.final_java_code);
    setLiveTraceMatrix(matching.traceability_matrix);
    setLiveUnsupported(matching.unsupported_constructs);
    setLiveTestProgress({
      attempt: matching.repairs_applied,
      completed: matching.total_count,
      total: matching.total_count,
      passed: matching.passed_count,
      failed: matching.total_count - matching.passed_count,
    });
    setLiveTestRows(
      matching.test_results.map((r) => ({
        case_id: r.case_id,
        input_data: r.input_data,
        category: r.category,
        cobol_output: r.cobol_output,
        java_output: r.java_output,
        matched: r.matched,
        mismatch_reason: r.mismatch_reason,
      }))
    );
    const savedLogId = ++logSeqRef.current;
    setStreamLogs([
      {
        id: savedLogId,
        timestamp: nowTime(),
        level: "info",
        text: `Loaded archived run ${matching.passport_id} from passports store.`,
      },
    ]);
  };

  const handleOpenModuleFromWorkspace = (item: WorkspaceFileItem) => {
    abortRef.current?.abort();
    abortRef.current = null;
    setRunning(false);
    setSelectedModule(item.module_name);
    setCobolSource(item.content);
    setCustomInputsRaw(
      item.baseline_inputs.length > 0 ? item.baseline_inputs.join("\n") : ""
    );
    setErrorBanner(null);
    resetLiveState(
      `Loaded ${item.module_name} (${item.loc} lines) from Whole Workspace. Click Verify & Translate Live to stream verification.`
    );
    setTab("workspace");
  };

  const handleCancelRun = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    setRunning(false);
    setStageMessage("Live stream stopped by user.");
    appendLog("warn", "Live verification stream cancelled by user.");
  };

  const handleRun = async () => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setRunning(true);
    setErrorBanner(null);
    resetLiveState("Initializing live SSE verification stream...");
    appendLog(
      "info",
      `Starting live ParityPass stream for ${selectedModule} (${
        mockLlm ? "Mock CI" : "Live Gemini"
      })...`
    );

    const handleEvent = (ev: PipelineStreamEvent) => {
      if (ev.type === "stage") {
        const idx = Number(ev.step ?? -1);
        const status = ev.status as StageState;
        const msg = String(ev.message ?? "");
        if (idx >= 0 && idx < 6) {
          setStageStates((prev) =>
            prev.map((s, i) => (i === idx ? status : s))
          );
        }
        if (msg) {
          setStageMessage(msg);
          if (status === "active") {
            appendLog("info", msg);
          } else if (status === "error") {
            appendLog("error", msg);
          }
        }
      } else if (ev.type === "log") {
        const lvl = (ev.level as StreamLogItem["level"]) || "info";
        const msg = String(ev.message ?? "");
        if (msg) appendLog(lvl, msg);
      } else if (ev.type === "rule_ledger" && ev.rule_ledger) {
        const rl = ev.rule_ledger as RuleLedger;
        setLiveLedger(rl);
        setLiveUnsupported(rl.unsupported_constructs ?? []);
        appendLog(
          "success",
          `Rule Ledger extracted: ${rl.rules.length} rules via ${String(
            ev.active_model ?? "Gemini"
          )} (${Math.round(Number(ev.latency_ms ?? 0))}ms, ${Number(
            ev.tokens ?? 0
          )} tok)`
        );
      } else if (ev.type === "java_code") {
        const attempt = Number(ev.attempt ?? 0);
        setLiveJavaCode(String(ev.java_code ?? ""));
        if (Array.isArray(ev.traceability_matrix)) {
          setLiveTraceMatrix(ev.traceability_matrix as RuleLineMapping[]);
        }
        if (attempt > activeAttemptRef.current) {
          activeAttemptRef.current = attempt;
          setLiveTestRows([]);
          setLiveTestProgress(null);
        }
        appendLog(
          "info",
          attempt === 0
            ? "Initial Java 21 candidate emitted; preparing javac compile & differential runner..."
            : `Repair #${attempt} emitted${
                ev.root_cause ? ` — ${String(ev.root_cause)}` : ""
              }`
        );
      } else if (ev.type === "java_compile") {
        const ok = Boolean(ev.success);
        const ms = Math.round(Number(ev.compile_ms ?? 0));
        appendLog(
          ok ? "success" : "warn",
          ok
            ? `Java 21 compiled cleanly in ${ms}ms (attempt #${Number(
                ev.attempt ?? 0
              )}).`
            : `Java compile error on attempt #${Number(
                ev.attempt ?? 0
              )}: ${String(ev.stderr ?? "").slice(0, 140)}`
        );
      } else if (ev.type === "test_progress") {
        const attempt = Number(ev.attempt ?? 0);
        if (attempt !== activeAttemptRef.current) {
          activeAttemptRef.current = attempt;
          setLiveTestRows([]);
        }
        setLiveTestProgress({
          attempt,
          completed: Number(ev.completed ?? 0),
          total: Number(ev.total ?? 0),
          passed: Number(ev.passed ?? 0),
          failed: Number(ev.failed ?? 0),
        });
        if (Array.isArray(ev.cases) && ev.cases.length > 0) {
          const incoming = ev.cases as LiveTestCaseRow[];
          setLiveTestRows((prev) => {
            const next = [...prev];
            const indexById = new Map(next.map((r, idx) => [r.case_id, idx]));
            for (const row of incoming) {
              const existingIdx = indexById.get(row.case_id);
              if (existingIdx !== undefined) {
                next[existingIdx] = row;
              } else {
                indexById.set(row.case_id, next.length);
                next.push(row);
              }
            }
            return next;
          });
        }
      } else if (ev.type === "repair_started") {
        appendLog(
          "warn",
          `Mismatch found (attempt #${Number(
            ev.attempt ?? 1
          )}): input="${String(ev.counterexample_input ?? "")}" COBOL="${String(
            ev.cobol_output ?? ""
          )}" vs Java="${String(ev.java_output_before ?? "")}"`
        );
      } else if (ev.type === "repair_done") {
        appendLog(
          ev.status === "PASSED" ? "success" : "warn",
          `Repair #${Number(ev.attempt ?? 1)} re-test: ${Number(
            ev.passed ?? 0
          )}/${Number(ev.total ?? 0)} passing (${String(ev.status ?? "")})`
        );
      } else if (ev.type === "complete" && ev.passport) {
        const result = ev.passport as BehaviorPassport;
        setPassport(result);
        setLiveJavaCode(result.final_java_code);
        setLiveLedger(result.rule_ledger);
        setLiveTraceMatrix(result.traceability_matrix);
        setLiveUnsupported(result.unsupported_constructs);
        setLiveTestProgress({
          attempt: result.repairs_applied,
          completed: result.total_count,
          total: result.total_count,
          passed: result.passed_count,
          failed: result.total_count - result.passed_count,
        });
        setLiveTestRows(
          result.test_results.map((r) => ({
            case_id: r.case_id,
            input_data: r.input_data,
            category: r.category,
            cobol_output: r.cobol_output,
            java_output: r.java_output,
            matched: r.matched,
            mismatch_reason: r.mismatch_reason,
          }))
        );
        const failedRun =
          result.status === "API_ERROR" ||
          result.status === "COBOL_COMPILE_FAILED";

        if (failedRun) {
          const errText =
            result.error_detail ||
            `${result.status}: pipeline did not complete.`;
          setErrorBanner(errText);
          setStageMessage(`Failed (${result.status}): ${errText}`);
          if (result.status === "COBOL_COMPILE_FAILED") {
            setStageStates([
              "error",
              "pending",
              "pending",
              "pending",
              "pending",
              "pending",
            ]);
          }
          appendLog("error", errText);
        } else {
          setStageStates(["done", "done", "done", "done", "done", "done"]);
          setStageMessage(
            `Completed: ${result.status} — ${result.passed_count}/${result.total_count} parity, ${result.coverage.branch_coverage_pct}% branch coverage`
          );
          appendLog(
            result.status === "PARITY_VERIFIED_OVER_TESTED_INPUTS"
              ? "success"
              : "warn",
            `Passport ${result.passport_id} issued: ${result.passed_count}/${result.total_count} passed.`
          );
        }
        setPassportsHistory((prev) => [
          result,
          ...prev.filter((p) => p.passport_id !== result.passport_id),
        ]);
      } else if (ev.type === "error") {
        const msg = String(ev.message ?? "Streaming pipeline error");
        setErrorBanner(msg);
        setStageMessage(msg);
        appendLog("error", msg);
      }
    };

    try {
      await api.streamRunPipeline(
        {
          module_name: selectedModule,
          cobol_source: cobolSource,
          custom_inputs: parseCustomInputs(customInputsRaw),
          run_fuzz: runFuzz,
          mock_llm: mockLlm,
        },
        handleEvent,
        controller.signal
      );
    } catch (err) {
      if ((err as { name?: string })?.name !== "AbortError") {
        const msg = err instanceof Error ? err.message : String(err);
        setErrorBanner(msg);
        setStageMessage(msg);
        appendLog("error", msg);
      }
    } finally {
      setRunning(false);
      abortRef.current = null;
    }
  };

  const handleSubmitReview = async (payload: {
    action: "APPROVE" | "EDIT" | "REJECT";
    reviewer_name: string;
    notes: string;
    edited_java_code?: string;
  }) => {
    if (!passport) return;
    setReviewSubmitting(true);
    setErrorBanner(null);
    try {
      const updated = await api.reviewPassport(passport.passport_id, payload);
      setPassport(updated);
      setPassportsHistory((prev) =>
        prev.map((p) => (p.passport_id === updated.passport_id ? updated : p))
      );
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    } finally {
      setReviewSubmitting(false);
    }
  };

  const handleRunEval = async () => {
    setEvalLoading(true);
    setErrorBanner(null);
    try {
      const rep = await api.runEval(mockLlm);
      setEvalReport(rep);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    } finally {
      setEvalLoading(false);
    }
  };

  const handleRefreshEval = async () => {
    setEvalLoading(true);
    setErrorBanner(null);
    try {
      const rep = await api.getLatestEval();
      setEvalReport(rep);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    } finally {
      setEvalLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#FAF6EF] text-[#1F1A17] flex flex-col">
      {/* Top Navigation Bar */}
      <header className="sticky top-0 z-30 border-b border-[#E5DDD0] bg-[#FAF6EF]/95 backdrop-blur">
        <div className="max-w-[1600px] mx-auto px-4 sm:px-6 min-h-16 py-2 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="w-8 h-8 rounded-lg bg-[#B87B1E]/15 border border-[#B87B1E]/50 flex items-center justify-center shrink-0">
              <ShieldCheck className="w-4 h-4 text-[#B87B1E]" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="font-bold tracking-tight text-base text-[#1F1A17]">
                  ParityPass
                </span>
                <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-[#FFFDF9] border border-[#E5DDD0] text-[#B87B1E]">
                  {selectedModule}
                </span>
              </div>
              <div className="text-[10px] text-[#7A6C5F]">
                Team Nexus · Verified AI Modernization of Legacy COBOL
              </div>
            </div>
          </div>

          <nav className="flex flex-wrap items-center gap-1 bg-[#FFFDF9] border border-[#E5DDD0] p-1 rounded-xl">
            {(
              [
                ["workspace", "Workspace"],
                ["whole", "Whole Workspace"],
                ["passport", "Parity & Passport"],
                ["eval", "Baseline Eval"],
              ] as const
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                onClick={() => setTab(id)}
                className={`px-3 py-1.5 rounded-lg text-xs font-medium transition cursor-pointer ${
                  tab === id
                    ? "bg-[#B87B1E] text-[#FFFDF9] font-semibold"
                    : "text-[#5C5045] hover:text-[#1F1A17]"
                }`}
              >
                {label}
              </button>
            ))}
          </nav>

          <div className="hidden xl:flex items-center gap-2">
            {health && (
              <div className="flex items-center gap-1.5 text-[11px] font-mono px-2.5 py-1 rounded-lg bg-[#FFFDF9] border border-[#E5DDD0] text-[#5C5045]">
                <Terminal className="w-3.5 h-3.5 text-[#2D7A4D]" />
                <span>cobc:{health.cobol_ready ? "OK" : "NO"}</span>
                <span>·</span>
                <span>jdk21:{health.java_ready ? "OK" : "NO"}</span>
                <span>·</span>
                <span>jacoco:{health.jacoco_ready ? "OK" : "NO"}</span>
              </div>
            )}
            <span className="text-[11px] font-medium px-2.5 py-1 rounded-lg bg-[#B87B1E]/10 border border-[#B87B1E]/40 text-[#B87B1E]">
              Finite Differential Verification ≠ Formal Proof
            </span>
          </div>
        </div>
      </header>

      {/* Main Content */}
      <main className="flex-1 max-w-[1600px] w-full mx-auto px-4 sm:px-6 py-5 space-y-4">
        {errorBanner && (
          <div className="rounded-xl bg-[#C92A2A]/10 border border-[#C92A2A]/50 px-4 py-3 flex items-start justify-between gap-3 text-xs text-[#1F1A17]">
            <div className="flex items-start gap-2">
              <AlertCircle className="w-4 h-4 text-[#C92A2A] shrink-0 mt-0.5" />
              <div className="font-mono break-all">{errorBanner}</div>
            </div>
            <button
              type="button"
              onClick={() => setErrorBanner(null)}
              className="text-[#5C5045] hover:text-[#1F1A17] text-xs"
            >
              Dismiss
            </button>
          </div>
        )}

        {tab === "workspace" && (
          <WorkspaceView
            fixtures={fixtures}
            selectedModule={selectedModule}
            cobolSource={cobolSource}
            customInputsRaw={customInputsRaw}
            runFuzz={runFuzz}
            mockLlm={mockLlm}
            geminiConfigured={health?.gemini_configured ?? false}
            running={running}
            stageStates={stageStates}
            stageMessage={stageMessage}
            passport={passport}
            liveLedger={liveLedger}
            liveJavaCode={liveJavaCode}
            liveTraceMatrix={liveTraceMatrix}
            liveUnsupported={liveUnsupported}
            liveTestProgress={liveTestProgress}
            liveTestRows={liveTestRows}
            streamLogs={streamLogs}
            hasSavedForModule={hasSavedForModule}
            onSelectFixture={handleSelectFixture}
            onChangeModuleName={setSelectedModule}
            onChangeCobolSource={setCobolSource}
            onChangeCustomInputs={setCustomInputsRaw}
            onToggleFuzz={setRunFuzz}
            onToggleMockLlm={setMockLlm}
            onRun={handleRun}
            onCancelRun={handleCancelRun}
            onLoadSaved={handleLoadSaved}
            onOpenPassportTab={() => setTab("passport")}
          />
        )}

        {tab === "whole" && (
          <WholeWorkspaceView
            mockLlm={mockLlm}
            geminiConfigured={health?.gemini_configured ?? false}
            onOpenModuleInWorkbench={handleOpenModuleFromWorkspace}
            onViewPassport={(p) => {
              setPassport(p);
              setTab("passport");
            }}
            onPassportCreated={(p) =>
              setPassportsHistory((prev) => [
                p,
                ...prev.filter((item) => item.passport_id !== p.passport_id),
              ])
            }
          />
        )}

        {tab === "passport" && (
          <PassportView
            passport={passport}
            passportsHistory={passportsHistory}
            onSelectPassport={(p) => setPassport(p)}
            onSubmitReview={handleSubmitReview}
            reviewSubmitting={reviewSubmitting}
          />
        )}

        {tab === "eval" && (
          <BaselineEvalView
            report={evalReport}
            loading={evalLoading}
            mockLlm={mockLlm}
            onRunEval={handleRunEval}
            onRefresh={handleRefreshEval}
          />
        )}
      </main>
    </div>
  );
}

export default App;
