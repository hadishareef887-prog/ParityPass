import React, { useEffect, useState } from "react";
import { AlertCircle, ShieldCheck, Terminal } from "lucide-react";
import { api } from "./api";
import type {
  BaselineComparisonReport,
  BehaviorPassport,
  FixtureInfo,
  HealthResponse,
} from "./types";
import { WorkspaceView } from "./components/WorkspaceView";
import { PassportView } from "./components/PassportView";
import { BaselineEvalView } from "./components/BaselineEvalView";

type TabId = "workspace" | "passport" | "eval";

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
  const [activeStep, setActiveStep] = useState<number>(0);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  const [passport, setPassport] = useState<BehaviorPassport | null>(null);
  const [passportsHistory, setPassportsHistory] = useState<BehaviorPassport[]>([]);
  const [reviewSubmitting, setReviewSubmitting] = useState<boolean>(false);

  const [evalReport, setEvalReport] = useState<BaselineComparisonReport | null>(null);
  const [evalLoading, setEvalLoading] = useState<boolean>(false);

  useEffect(() => {
    (async () => {
      let firstModule = "INV-FEE";
      try {
        const [h, fx] = await Promise.all([api.health(), api.fixtures()]);
        setHealth(h);
        if (!h.gemini_configured) {
          setMockLlm(true);
        }
        setFixtures(fx);
        if (fx.length > 0) {
          firstModule = fx[0].module_name;
          setSelectedModule(fx[0].module_name);
          setCobolSource(fx[0].cobol_source);
        }
      } catch (err) {
        setErrorBanner(
          `Backend unreachable: ${err instanceof Error ? err.message : String(err)}`
        );
      }

      try {
        const list = await api.listPassports();
        setPassportsHistory(list);
        const matching = list.find((p) => p.module_name === firstModule) ?? null;
        setPassport(matching);
      } catch {
        // Ignore if empty
      }

      try {
        const latest = await api.getLatestEval();
        setEvalReport(latest);
      } catch {
        // Not generated yet
      }
    })();
  }, []);

  const handleSelectFixture = (moduleName: string) => {
    const fx = fixtures.find((f) => f.module_name === moduleName);
    if (!fx) return;
    setSelectedModule(fx.module_name);
    setCobolSource(fx.cobol_source);
    const matching = passportsHistory.find((p) => p.module_name === fx.module_name) ?? null;
    setPassport(matching);
    setErrorBanner(null);
  };

  const handleRun = async () => {
    setErrorBanner(null);
    setRunning(true);
    setActiveStep(0);
    const timer = window.setInterval(() => {
      setActiveStep((prev) => (prev < 5 ? prev + 1 : prev));
    }, 900);

    try {
      const result = await api.runPipeline({
        module_name: selectedModule,
        cobol_source: cobolSource,
        custom_inputs: parseCustomInputs(customInputsRaw),
        run_fuzz: runFuzz,
        mock_llm: mockLlm,
      });
      setPassport(result);
      setPassportsHistory((prev) => [
        result,
        ...prev.filter((p) => p.passport_id !== result.passport_id),
      ]);
      if (result.status === "COBOL_COMPILE_FAILED" || result.status === "API_ERROR") {
        setErrorBanner(result.error_detail || `Pipeline stopped with status ${result.status}`);
      }
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : String(err));
    } finally {
      window.clearInterval(timer);
      setRunning(false);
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
        <div className="max-w-[1600px] mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="w-8 h-8 rounded-lg bg-[#B87B1E]/15 border border-[#B87B1E]/50 flex items-center justify-center">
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

          <nav className="flex items-center gap-1 bg-[#FFFDF9] border border-[#E5DDD0] p-1 rounded-xl">
            {[
              ["workspace", "Workspace"],
              ["passport", "Parity & Passport"],
              ["eval", "Baseline Eval"],
            ].map(([id, label]) => (
              <button
                key={id}
                type="button"
                onClick={() => setTab(id as TabId)}
                className={`px-3.5 py-1.5 rounded-lg text-xs font-medium transition ${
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
            activeStep={activeStep}
            passport={passport}
            onSelectFixture={handleSelectFixture}
            onChangeModuleName={setSelectedModule}
            onChangeCobolSource={setCobolSource}
            onChangeCustomInputs={setCustomInputsRaw}
            onToggleFuzz={setRunFuzz}
            onToggleMockLlm={setMockLlm}
            onRun={handleRun}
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
