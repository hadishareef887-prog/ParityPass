import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Download,
  FileCode2,
  FolderGit2,
  FolderOpen,
  FolderUp,
  GitBranch,
  Loader2,
  Play,
  ShieldAlert,
  Sparkles,
  Square,
} from "lucide-react";
import { api } from "../api";
import type {
  BehaviorPassport,
  PipelineStreamEvent,
  StreamLogItem,
  WorkspaceBrief,
  WorkspaceFileItem,
  WorkspaceScanReport,
} from "../types";
import { CodePane } from "./CodePane";

interface WholeWorkspaceViewProps {
  mockLlm: boolean;
  geminiConfigured: boolean;
  onOpenModuleInWorkbench: (file: WorkspaceFileItem) => void;
  onViewPassport: (passport: BehaviorPassport) => void;
  onPassportCreated: (passport: BehaviorPassport) => void;
}

interface ModuleBatchStatus {
  state: "queued" | "running" | "done" | "guarded";
  message: string;
  passed?: number;
  total?: number;
  completed?: number;
  passport?: BehaviorPassport;
  unsupported?: string[];
}

interface WorkspaceBatchSummary {
  workspace_name: string;
  total_modules: number;
  verified_count: number;
  partial_count: number;
  guarded_count: number;
  passports: BehaviorPassport[];
  guarded_modules: Array<{
    module_name: string;
    relative_path: string;
    status: string;
    unsupported_constructs: string[];
  }>;
}

const ALLOWED_UPLOAD_EXTS = [
  ".cbl",
  ".cob",
  ".cpy",
  ".copy",
  ".json",
  ".txt",
  ".md",
];

const IGNORED_PATH_SEGMENTS = new Set([
  ".git",
  "node_modules",
  ".venv",
  "venv",
  "dist",
  "build",
  "passports",
  "__pycache__",
]);

function nowTime(): string {
  return new Date().toLocaleTimeString([], {
    hour12: false,
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

export const WholeWorkspaceView: React.FC<WholeWorkspaceViewProps> = ({
  mockLlm,
  geminiConfigured,
  onOpenModuleInWorkbench,
  onViewPassport,
  onPassportCreated,
}) => {
  const [report, setReport] = useState<WorkspaceScanReport | null>(null);
  const [directoryInput, setDirectoryInput] = useState<string>("");
  const [scanning, setScanning] = useState<boolean>(false);
  const [analyzingBrief, setAnalyzingBrief] = useState<boolean>(false);
  const [brief, setBrief] = useState<WorkspaceBrief | null>(null);
  const [selectedPaths, setSelectedPaths] = useState<string[]>([]);
  const [inspectedFile, setInspectedFile] = useState<WorkspaceFileItem | null>(
    null
  );
  const [runFuzz, setRunFuzz] = useState<boolean>(true);
  const [batchRunning, setBatchRunning] = useState<boolean>(false);
  const [moduleStatuses, setModuleStatuses] = useState<
    Record<string, ModuleBatchStatus>
  >({});
  const [batchSummary, setBatchSummary] =
    useState<WorkspaceBatchSummary | null>(null);
  const [batchLogs, setBatchLogs] = useState<StreamLogItem[]>([]);
  const [errorText, setErrorText] = useState<string | null>(null);

  const folderInputRef = useRef<HTMLInputElement | null>(null);
  const batchAbortRef = useRef<AbortController | null>(null);
  const logSeqRef = useRef<number>(0);

  const appendLog = (
    level: StreamLogItem["level"],
    text: string
  ) => {
    const nextId = ++logSeqRef.current;
    const entry: StreamLogItem = {
      id: nextId,
      timestamp: nowTime(),
      level,
      text,
    };
    setBatchLogs((prev) =>
      prev.some((item) => item.id === nextId)
        ? prev
        : [...prev.slice(-79), entry]
    );
  };

  useEffect(() => {
    if (folderInputRef.current) {
      folderInputRef.current.setAttribute("webkitdirectory", "");
      folderInputRef.current.setAttribute("directory", "");
    }
  }, []);

  const applyReport = (rep: WorkspaceScanReport) => {
    setReport(rep);
    setBrief(rep.brief ?? null);
    setErrorText(null);
    setBatchSummary(null);
    setModuleStatuses({});
    const programs = rep.files.filter((f) => f.kind === "program");
    const defaultSelected = programs
      .filter((f) => f.runnable_locally)
      .map((f) => f.relative_path);
    setSelectedPaths(defaultSelected);
    setInspectedFile(programs[0] ?? rep.files[0] ?? null);
  };

  const handleLoadBuiltIn = async () => {
    setScanning(true);
    setErrorText(null);
    try {
      const rep = await api.getDefaultWorkspace();
      applyReport(rep);
    } catch (err) {
      setErrorText(err instanceof Error ? err.message : String(err));
    } finally {
      setScanning(false);
    }
  };

  useEffect(() => {
    void handleLoadBuiltIn();
    return () => {
      batchAbortRef.current?.abort();
    };
  }, []);

  const programs = useMemo(
    () => (report?.files ?? []).filter((f) => f.kind === "program"),
    [report]
  );

  const copybooks = useMemo(
    () => (report?.files ?? []).filter((f) => f.kind === "copybook"),
    [report]
  );

  const handleScanLocalPath = async (e: React.FormEvent) => {
    e.preventDefault();
    const target = directoryInput.trim();
    if (!target) return;
    setScanning(true);
    setErrorText(null);
    try {
      const rep = await api.scanWorkspacePath(target);
      applyReport(rep);
    } catch (err) {
      setErrorText(err instanceof Error ? err.message : String(err));
    } finally {
      setScanning(false);
    }
  };

  const handleFolderPicked = async (
    e: React.ChangeEvent<HTMLInputElement>
  ) => {
    const fileList = e.target.files;
    if (!fileList || fileList.length === 0) return;
    setScanning(true);
    setErrorText(null);
    try {
      const filesArr = Array.from(fileList);
      const firstRel = filesArr[0].webkitRelativePath || filesArr[0].name;
      const rootFolder = firstRel.includes("/")
        ? firstRel.split("/")[0]
        : "Uploaded Workspace";

      const uploaded: Array<{ relative_path: string; content: string }> = [];
      for (const file of filesArr) {
        const rel = (file.webkitRelativePath || file.name).replace(/\\/g, "/");
        const parts = rel.split("/");
        if (parts.some((seg) => IGNORED_PATH_SEGMENTS.has(seg))) {
          continue;
        }
        const lower = rel.toLowerCase();
        if (!ALLOWED_UPLOAD_EXTS.some((ext) => lower.endsWith(ext))) {
          continue;
        }
        if (file.size > 512 * 1024) {
          continue;
        }
        const content = await file.text();
        uploaded.push({ relative_path: rel, content });
        if (uploaded.length >= 200) break;
      }

      if (uploaded.length === 0) {
        setErrorText(
          "No COBOL (.cbl, .cob, .cpy) or companion input files found in selected folder."
        );
        return;
      }

      const rep = await api.scanWorkspaceUpload(rootFolder, uploaded);
      applyReport(rep);
    } catch (err) {
      setErrorText(err instanceof Error ? err.message : String(err));
    } finally {
      setScanning(false);
      e.target.value = "";
    }
  };

  const handleAnalyzeBrief = async () => {
    if (!report) return;
    setAnalyzingBrief(true);
    setErrorText(null);
    try {
      const nextBrief = await api.getWorkspaceBrief(report, mockLlm);
      setBrief(nextBrief);
    } catch (err) {
      setErrorText(err instanceof Error ? err.message : String(err));
    } finally {
      setAnalyzingBrief(false);
    }
  };

  const toggleSelected = (relativePath: string) => {
    setSelectedPaths((prev) =>
      prev.includes(relativePath)
        ? prev.filter((p) => p !== relativePath)
        : [...prev, relativePath]
    );
  };

  const handleCancelBatch = () => {
    batchAbortRef.current?.abort();
    batchAbortRef.current = null;
    setBatchRunning(false);
    appendLog("warn", "Workspace batch verification aborted by user.");
  };

  const handleRunBatch = async () => {
    if (!report || batchRunning) return;
    const chosen = programs.filter((f) =>
      selectedPaths.includes(f.relative_path)
    );
    if (chosen.length === 0) {
      setErrorText("Select at least one COBOL program to verify.");
      return;
    }

    batchAbortRef.current?.abort();
    const controller = new AbortController();
    batchAbortRef.current = controller;

    setBatchRunning(true);
    setBatchSummary(null);
    setErrorText(null);
    setBatchLogs([]);

    const initMap: Record<string, ModuleBatchStatus> = {};
    for (const m of chosen) {
      initMap[m.module_name] = {
        state: "queued",
        message: "Queued for verification",
      };
    }
    setModuleStatuses(initMap);
    appendLog(
      "info",
      `Starting batch verification across ${chosen.length} workspace module(s) (${
        mockLlm ? "Mock CI" : "Live Gemini"
      }).`
    );

    const handleStreamEvent = (ev: PipelineStreamEvent) => {
      const modName =
        typeof ev.module_name === "string" ? ev.module_name : "";

      if (ev.type === "workspace_start") {
        appendLog(
          "info",
          `Workspace '${String(ev.workspace_name)}' queued (${Number(
            ev.total_modules ?? chosen.length
          )} modules).`
        );
      } else if (ev.type === "module_start" && modName) {
        setModuleStatuses((prev) => ({
          ...prev,
          [modName]: {
            state: "running",
            message: `Loaded ${Number(ev.loc ?? 0)} lines · Compiling COBOL`,
          },
        }));
        appendLog(
          "info",
          `[${Number(ev.index ?? 0)}/${Number(
            ev.total ?? chosen.length
          )}] Starting ${modName} (${String(ev.relative_path ?? "")})`
        );
      } else if (ev.type === "module_guarded" && modName) {
        const unsupported = Array.isArray(ev.unsupported_constructs)
          ? ev.unsupported_constructs.map(String)
          : [];
        setModuleStatuses((prev) => ({
          ...prev,
          [modName]: {
            state: "guarded",
            message: `Halted safely: external I/O (${unsupported.join(", ")})`,
            unsupported,
          },
        }));
        appendLog(
          "warn",
          `${modName} skipped local differential run — guarded external I/O: ${unsupported.join(
            ", "
          )}`
        );
      } else if (ev.type === "stage" && modName) {
        const msg = String(ev.message ?? "");
        setModuleStatuses((prev) => ({
          ...prev,
          [modName]: {
            ...(prev[modName] ?? { state: "running" }),
            state: "running",
            message: msg,
          },
        }));
      } else if (ev.type === "test_progress" && modName) {
        const completed = Number(ev.completed ?? 0);
        const total = Number(ev.total ?? 0);
        const passed = Number(ev.passed ?? 0);
        const failed = Number(ev.failed ?? 0);
        setModuleStatuses((prev) => ({
          ...prev,
          [modName]: {
            ...(prev[modName] ?? { state: "running" }),
            state: "running",
            message: `Comparing COBOL vs Java: ${completed}/${total} (${passed} pass, ${failed} diff)`,
            completed,
            total,
            passed,
          },
        }));
      } else if (ev.type === "repair_done" && modName) {
        appendLog(
          ev.status === "PASSED" ? "success" : "warn",
          `${modName} repair #${Number(ev.attempt ?? 1)}: ${Number(
            ev.passed ?? 0
          )}/${Number(ev.total ?? 0)} passing`
        );
      } else if (ev.type === "module_done" && modName && ev.passport) {
        const p = ev.passport as BehaviorPassport;
        onPassportCreated(p);
        setModuleStatuses((prev) => ({
          ...prev,
          [modName]: {
            state: "done",
            message: `${p.status} · ${p.passed_count}/${p.total_count} (${p.parity_rate_pct}%)`,
            passed: p.passed_count,
            total: p.total_count,
            completed: p.total_count,
            passport: p,
          },
        }));
        appendLog(
          p.status === "PARITY_VERIFIED_OVER_TESTED_INPUTS" ? "success" : "warn",
          `Completed ${modName}: ${p.passed_count}/${p.total_count} passed (${p.coverage.branch_coverage_pct}% branch cov)`
        );
      } else if (ev.type === "workspace_complete") {
        const summary: WorkspaceBatchSummary = {
          workspace_name: String(ev.workspace_name ?? "Workspace"),
          total_modules: Number(ev.total_modules ?? chosen.length),
          verified_count: Number(ev.verified_count ?? 0),
          partial_count: Number(ev.partial_count ?? 0),
          guarded_count: Number(ev.guarded_count ?? 0),
          passports: Array.isArray(ev.passports)
            ? (ev.passports as BehaviorPassport[])
            : [],
          guarded_modules: Array.isArray(ev.guarded_modules)
            ? (ev.guarded_modules as WorkspaceBatchSummary["guarded_modules"])
            : [],
        };
        setBatchSummary(summary);
        appendLog(
          "success",
          `Workspace run finished: ${summary.verified_count} verified, ${summary.partial_count} partial, ${summary.guarded_count} guarded.`
        );
      } else if (ev.type === "error") {
        const detail = String(ev.message ?? "Workspace stream error");
        setErrorText(detail);
        appendLog("error", detail);
      }
    };

    try {
      await api.streamWorkspaceRun(
        {
          workspace_name: report.workspace_root || "Workspace",
          modules: chosen.map((m) => ({
            module_name: m.module_name,
            relative_path: m.relative_path,
            cobol_source: m.content,
            baseline_inputs: m.baseline_inputs,
            invalid_inputs: m.invalid_inputs,
          })),
          run_fuzz: runFuzz,
          mock_llm: mockLlm,
        },
        handleStreamEvent,
        controller.signal
      );
    } catch (err) {
      if ((err as { name?: string })?.name !== "AbortError") {
        const msg = err instanceof Error ? err.message : String(err);
        setErrorText(msg);
        appendLog("error", msg);
      }
    } finally {
      setBatchRunning(false);
      batchAbortRef.current = null;
    }
  };

  const handleDownloadBatchReport = () => {
    if (!batchSummary) return;
    const blob = new Blob(
      [JSON.stringify({ scan_report: report, brief, batchSummary }, null, 2)],
      { type: "application/json" }
    );
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "paritypass-workspace-report.json";
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-4">
      {/* Scanner & Folder Picker Control Bar */}
      <div className="rounded-xl border border-[#E5DDD0] bg-[#FFFDF9] p-4 shadow-sm space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="text-sm font-semibold text-[#1F1A17] flex items-center gap-2">
              <FolderGit2 className="w-4 h-4 text-[#B87B1E]" />
              Whole-Workspace Scanner & Multi-Module Verifier
            </div>
            <p className="text-xs text-[#7A6C5F] mt-0.5">
              Reads an entire COBOL directory, maps{" "}
              <code className="font-mono text-[#1F1A17]">COPY</code>/
              <code className="font-mono text-[#1F1A17]">CALL</code>{" "}
              dependencies, quarantines modules with external CICS/SQL/File I/O,
              and verifies standalone modules live.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={handleLoadBuiltIn}
              disabled={scanning || batchRunning}
              className="px-3 py-1.5 rounded-lg border border-[#E5DDD0] bg-[#FAF6EF] hover:border-[#B87B1E] text-xs font-medium text-[#1F1A17] flex items-center gap-1.5 transition cursor-pointer disabled:opacity-50"
            >
              <FolderOpen className="w-3.5 h-3.5 text-[#B87B1E]" />
              Load Built-In Fixtures Workspace
            </button>

            <input
              ref={folderInputRef}
              type="file"
              multiple
              onChange={handleFolderPicked}
              className="hidden"
              aria-label="Pick local COBOL workspace folder"
            />
            <button
              type="button"
              onClick={() => folderInputRef.current?.click()}
              disabled={scanning || batchRunning}
              className="px-3 py-1.5 rounded-lg border border-[#B87B1E]/50 bg-[#B87B1E]/10 hover:bg-[#B87B1E]/20 text-xs font-semibold text-[#B87B1E] flex items-center gap-1.5 transition cursor-pointer disabled:opacity-50"
            >
              <FolderUp className="w-3.5 h-3.5" />
              Open Local Folder…
            </button>
          </div>
        </div>

        <form
          onSubmit={handleScanLocalPath}
          className="flex flex-wrap items-center gap-2 pt-2 border-t border-[#E5DDD0]"
        >
          <input
            type="text"
            value={directoryInput}
            onChange={(e) => setDirectoryInput(e.target.value)}
            placeholder="Or enter a local filesystem directory path (e.g. C:\path\to\cobol-repo)..."
            className="flex-1 min-w-[260px] rounded-lg border border-[#E5DDD0] bg-[#FAF6EF] px-3 py-1.5 text-xs font-mono text-[#1F1A17] focus:outline-none focus:border-[#B87B1E]"
          />
          <button
            type="submit"
            disabled={scanning || !directoryInput.trim()}
            className="px-3.5 py-1.5 rounded-lg bg-[#1F1A17] hover:bg-[#3A312B] text-xs font-semibold text-[#FFFDF9] disabled:opacity-40 transition cursor-pointer flex items-center gap-1.5"
          >
            {scanning && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
            Scan Directory
          </button>
        </form>

        {errorText && (
          <div className="rounded-lg border border-[#C92A2A]/40 bg-[#C92A2A]/10 px-3 py-2 text-xs text-[#C92A2A] flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            <span className="font-mono break-all">{errorText}</span>
          </div>
        )}
      </div>

      {report && (
        <>
          {/* Workspace KPI Cards */}
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
            {[
              {
                label: "COBOL Programs",
                value: String(report.program_count),
                tone: "text-[#1F1A17]",
              },
              {
                label: "Copybooks (.cpy)",
                value: String(report.copybook_count),
                tone: "text-[#B87B1E]",
              },
              {
                label: "Total Lines (LOC)",
                value: report.total_loc.toLocaleString(),
                tone: "text-[#1F1A17]",
              },
              {
                label: "Locally Runnable",
                value: String(report.runnable_count),
                tone: "text-[#2D7A4D]",
              },
              {
                label: "Guarded External I/O",
                value: String(report.guarded_count),
                tone: "text-[#C92A2A]",
              },
            ].map((kpi) => (
              <div
                key={kpi.label}
                className="rounded-xl border border-[#E5DDD0] bg-[#FFFDF9] px-4 py-3 shadow-sm"
              >
                <div className="text-[11px] uppercase tracking-wider text-[#7A6C5F]">
                  {kpi.label}
                </div>
                <div className={`text-2xl font-bold font-mono mt-1 ${kpi.tone}`}>
                  {kpi.value}
                </div>
              </div>
            ))}
          </div>

          {/* Inventory + Dependency & Gemini Brief */}
          <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
            {/* Left: Program & Copybook Inventory */}
            <div className="xl:col-span-7 space-y-4">
              <div className="rounded-xl border border-[#E5DDD0] bg-[#FFFDF9] shadow-sm overflow-hidden">
                <div className="px-4 py-3 border-b border-[#E5DDD0] bg-[#FAF6EF]/60 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="text-sm font-semibold text-[#1F1A17]">
                      Workspace Modules ({programs.length})
                    </div>
                    <div className="text-[11px] font-mono text-[#7A6C5F] truncate max-w-[380px]">
                      Root: {report.workspace_root}
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() =>
                        setSelectedPaths(programs.map((p) => p.relative_path))
                      }
                      className="text-[11px] px-2 py-1 rounded border border-[#E5DDD0] bg-[#FAF6EF] text-[#5C5045] hover:border-[#B87B1E]"
                    >
                      Select All
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        setSelectedPaths(
                          programs
                            .filter((p) => p.runnable_locally)
                            .map((p) => p.relative_path)
                        )
                      }
                      className="text-[11px] px-2 py-1 rounded border border-[#E5DDD0] bg-[#FAF6EF] text-[#5C5045] hover:border-[#B87B1E]"
                    >
                      Runnable Only
                    </button>
                    <label className="flex items-center gap-1.5 text-[11px] text-[#5C5045] px-2 py-1 rounded border border-[#E5DDD0] bg-[#FAF6EF] cursor-pointer">
                      <input
                        type="checkbox"
                        checked={runFuzz}
                        onChange={(e) => setRunFuzz(e.target.checked)}
                        className="accent-[#B87B1E]"
                      />
                      Boundary + Fuzz
                    </label>

                    {batchRunning ? (
                      <button
                        type="button"
                        onClick={handleCancelBatch}
                        className="px-3 py-1.5 rounded-lg bg-[#C92A2A] hover:bg-[#A61E1E] text-xs font-semibold text-[#FFFDF9] flex items-center gap-1.5 cursor-pointer"
                      >
                        <Square className="w-3.5 h-3.5" />
                        Stop Batch
                      </button>
                    ) : (
                      <button
                        type="button"
                        onClick={handleRunBatch}
                        disabled={selectedPaths.length === 0}
                        className="px-3.5 py-1.5 rounded-lg bg-[#B87B1E] hover:bg-[#9C6514] text-xs font-semibold text-[#FFFDF9] disabled:opacity-40 flex items-center gap-1.5 cursor-pointer shadow-sm"
                      >
                        <Play className="w-3.5 h-3.5" />
                        Verify Selected Live ({selectedPaths.length})
                      </button>
                    )}
                  </div>
                </div>

                <div className="divide-y divide-[#E5DDD0]">
                  {programs.map((prog) => {
                    const checked = selectedPaths.includes(prog.relative_path);
                    const batchState = moduleStatuses[prog.module_name];
                    const isInspected =
                      inspectedFile?.relative_path === prog.relative_path;

                    return (
                      <div
                        key={prog.relative_path}
                        className={`p-3.5 transition ${
                          isInspected ? "bg-[#FAF6EF]/85" : "hover:bg-[#FAF6EF]/50"
                        }`}
                      >
                        <div className="flex flex-wrap items-start justify-between gap-3">
                          <div className="flex items-start gap-2.5 min-w-0">
                            <input
                              type="checkbox"
                              checked={checked}
                              disabled={batchRunning}
                              onChange={() => toggleSelected(prog.relative_path)}
                              className="mt-1 accent-[#B87B1E] cursor-pointer"
                              aria-label={`Select ${prog.module_name}`}
                            />
                            <div className="min-w-0">
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="font-mono font-semibold text-xs text-[#1F1A17]">
                                  {prog.module_name}
                                </span>
                                <span className="text-[11px] font-mono px-1.5 py-0.5 rounded bg-[#FAF6EF] border border-[#E5DDD0] text-[#5C5045]">
                                  {prog.loc} lines
                                </span>
                                {prog.runnable_locally ? (
                                  <span className="text-[10px] font-medium px-2 py-0.5 rounded-full bg-[#2D7A4D]/10 text-[#2D7A4D] border border-[#2D7A4D]/30">
                                    Runnable Locally
                                  </span>
                                ) : (
                                  <span className="text-[10px] font-medium px-2 py-0.5 rounded-full bg-[#C92A2A]/10 text-[#C92A2A] border border-[#C92A2A]/30">
                                    Guarded External I/O
                                  </span>
                                )}
                                {prog.baseline_inputs.length > 0 && (
                                  <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-[#B87B1E]/10 text-[#B87B1E]">
                                    {prog.baseline_inputs.length} inputs JSON
                                  </span>
                                )}
                              </div>
                              <div className="text-[11px] font-mono text-[#7A6C5F] mt-0.5 truncate">
                                {prog.relative_path}
                              </div>

                              <div className="flex flex-wrap items-center gap-1.5 mt-1.5 text-[10px]">
                                {prog.copy_refs.map((c) => (
                                  <span
                                    key={`copy-${c}`}
                                    className="font-mono px-1.5 py-0.5 rounded bg-[#FAF6EF] border border-[#E5DDD0] text-[#7A6C5F]"
                                  >
                                    COPY {c}
                                  </span>
                                ))}
                                {prog.call_refs.map((c) => (
                                  <span
                                    key={`call-${c}`}
                                    className="font-mono px-1.5 py-0.5 rounded bg-[#FAF6EF] border border-[#E5DDD0] text-[#7A6C5F]"
                                  >
                                    CALL {c}
                                  </span>
                                ))}
                                {prog.unsupported_constructs.map((u) => (
                                  <span
                                    key={`unsup-${u}`}
                                    className="font-mono px-1.5 py-0.5 rounded bg-[#C92A2A]/10 text-[#C92A2A]"
                                  >
                                    {u}
                                  </span>
                                ))}
                              </div>

                              {batchState && (
                                <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px]">
                                  {batchState.state === "running" && (
                                    <Loader2 className="w-3.5 h-3.5 animate-spin text-[#B87B1E]" />
                                  )}
                                  {batchState.state === "done" && (
                                    <CheckCircle2 className="w-3.5 h-3.5 text-[#2D7A4D]" />
                                  )}
                                  {batchState.state === "guarded" && (
                                    <ShieldAlert className="w-3.5 h-3.5 text-[#C92A2A]" />
                                  )}
                                  <span className="font-mono text-[#1F1A17]">
                                    {batchState.message}
                                  </span>
                                  {batchState.passport && (
                                    <button
                                      type="button"
                                      onClick={() =>
                                        onViewPassport(batchState.passport!)
                                      }
                                      className="text-[11px] font-semibold text-[#B87B1E] hover:underline flex items-center gap-0.5"
                                    >
                                      View Passport
                                      <ArrowRight className="w-3 h-3" />
                                    </button>
                                  )}
                                </div>
                              )}
                            </div>
                          </div>

                          <div className="flex items-center gap-1.5 shrink-0">
                            <button
                              type="button"
                              onClick={() => setInspectedFile(prog)}
                              className="px-2.5 py-1 rounded-lg border border-[#E5DDD0] bg-[#FAF6EF] hover:border-[#B87B1E] text-[11px] font-medium text-[#5C5045] hover:text-[#1F1A17]"
                            >
                              Inspect Source
                            </button>
                            <button
                              type="button"
                              onClick={() => onOpenModuleInWorkbench(prog)}
                              className="px-2.5 py-1 rounded-lg border border-[#B87B1E]/40 bg-[#B87B1E]/10 hover:bg-[#B87B1E]/20 text-[11px] font-semibold text-[#B87B1E]"
                            >
                              Open in Workbench
                            </button>
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>

                {copybooks.length > 0 && (
                  <div className="px-4 py-3 border-t border-[#E5DDD0] bg-[#FAF6EF]/40">
                    <div className="text-[11px] font-semibold text-[#7A6C5F] uppercase tracking-wider mb-1.5">
                      Shared Copybooks ({copybooks.length})
                    </div>
                    <div className="flex flex-wrap gap-2">
                      {copybooks.map((cb) => (
                        <button
                          key={cb.relative_path}
                          type="button"
                          onClick={() => setInspectedFile(cb)}
                          className={`px-2.5 py-1 rounded-lg border text-xs font-mono flex items-center gap-1.5 transition ${
                            inspectedFile?.relative_path === cb.relative_path
                              ? "border-[#B87B1E] bg-[#B87B1E]/10 text-[#1F1A17]"
                              : "border-[#E5DDD0] bg-[#FFFDF9] text-[#5C5045] hover:border-[#B87B1E]"
                          }`}
                        >
                          <FileCode2 className="w-3.5 h-3.5 text-[#B87B1E]" />
                          {cb.relative_path} ({cb.loc}L)
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </div>

              {/* Live Batch Telemetry Console */}
              {(batchLogs.length > 0 || batchSummary) && (
                <div className="rounded-xl border border-[#E5DDD0] bg-[#FFFDF9] p-4 shadow-sm space-y-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="text-xs font-semibold text-[#1F1A17]">
                      Live Batch Stream Log
                    </div>
                    {batchSummary && (
                      <div className="flex items-center gap-2">
                        <span className="text-[11px] font-mono text-[#2D7A4D]">
                          {batchSummary.verified_count} verified ·{" "}
                          {batchSummary.partial_count} partial ·{" "}
                          {batchSummary.guarded_count} guarded
                        </span>
                        <button
                          type="button"
                          onClick={handleDownloadBatchReport}
                          className="px-2.5 py-1 rounded-lg border border-[#E5DDD0] bg-[#FAF6EF] hover:border-[#B87B1E] text-[11px] font-medium text-[#1F1A17] flex items-center gap-1"
                        >
                          <Download className="w-3 h-3 text-[#B87B1E]" />
                          Export Workspace JSON
                        </button>
                      </div>
                    )}
                  </div>

                  <div className="max-h-48 overflow-auto rounded-lg border border-[#E5DDD0] bg-[#FAF6EF] p-2.5 font-mono text-[11px] space-y-1">
                    {batchLogs.map((log) => (
                      <div key={log.id} className="flex items-start gap-2">
                        <span className="text-[#7A6C5F] shrink-0">
                          {log.timestamp}
                        </span>
                        <span
                          className={
                            log.level === "success"
                              ? "text-[#2D7A4D]"
                              : log.level === "warn"
                              ? "text-[#B87B1E]"
                              : log.level === "error"
                              ? "text-[#C92A2A]"
                              : "text-[#1F1A17]"
                          }
                        >
                          {log.text}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>

            {/* Right: Dependency Graph + Gemini Workspace Brief + Source Preview */}
            <div className="xl:col-span-5 space-y-4">
              {/* Dependency Edges Card */}
              <div className="rounded-xl border border-[#E5DDD0] bg-[#FFFDF9] p-4 shadow-sm space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <div className="text-xs font-semibold text-[#1F1A17] flex items-center gap-1.5">
                    <GitBranch className="w-4 h-4 text-[#B87B1E]" />
                    COPY / CALL Dependency Graph ({report.edges.length})
                  </div>
                  <button
                    type="button"
                    onClick={handleAnalyzeBrief}
                    disabled={analyzingBrief || (!geminiConfigured && !mockLlm)}
                    className="px-3 py-1.5 rounded-lg border border-[#B87B1E]/50 bg-[#B87B1E]/10 hover:bg-[#B87B1E]/20 text-[11px] font-semibold text-[#B87B1E] flex items-center gap-1.5 disabled:opacity-40 cursor-pointer"
                  >
                    {analyzingBrief ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    ) : (
                      <Sparkles className="w-3.5 h-3.5" />
                    )}
                    {analyzingBrief
                      ? "Analyzing Workspace..."
                      : "Analyze Workspace with Gemini"}
                  </button>
                </div>

                {report.edges.length === 0 ? (
                  <div className="text-xs text-[#7A6C5F] bg-[#FAF6EF] border border-[#E5DDD0] rounded-lg px-3 py-2">
                    No cross-module <code className="font-mono">COPY</code> or{" "}
                    <code className="font-mono">CALL</code> references detected
                    in scanned files.
                  </div>
                ) : (
                  <div className="space-y-1.5">
                    {report.edges.map((edge, idx) => (
                      <div
                        key={`${edge.source}-${edge.target}-${idx}`}
                        className="flex items-center justify-between gap-2 rounded-lg border border-[#E5DDD0] bg-[#FAF6EF] px-3 py-2 text-xs font-mono"
                      >
                        <span className="font-semibold text-[#1F1A17]">
                          {edge.source}
                        </span>
                        <span className="text-[10px] px-2 py-0.5 rounded bg-[#B87B1E]/15 text-[#B87B1E] font-semibold">
                          {edge.kind} →
                        </span>
                        <span className="text-[#5C5045]">{edge.target}</span>
                      </div>
                    ))}
                  </div>
                )}

                {brief && (
                  <div className="rounded-lg border border-[#B87B1E]/35 bg-[#FAF6EF] p-3 space-y-2.5">
                    <div className="flex items-center justify-between text-[11px]">
                      <span className="font-semibold text-[#B87B1E]">
                        Gemini Architecture Brief
                      </span>
                      <span className="font-mono text-[#7A6C5F]">
                        {brief.model} · {brief.total_tokens} tok
                      </span>
                    </div>
                    <p className="text-xs text-[#1F1A17] leading-relaxed">
                      {brief.executive_summary}
                    </p>

                    {brief.recommended_order.length > 0 && (
                      <div>
                        <div className="text-[10px] uppercase tracking-wider text-[#7A6C5F] font-semibold mb-1">
                          Recommended Migration Sequence
                        </div>
                        <div className="flex flex-wrap items-center gap-1.5">
                          {brief.recommended_order.map((m, i) => (
                            <span
                              key={`${m}-${i}`}
                              className="text-[11px] font-mono px-2 py-0.5 rounded bg-[#FFFDF9] border border-[#E5DDD0] text-[#1F1A17]"
                            >
                              {i + 1}. {m}
                            </span>
                          ))}
                        </div>
                      </div>
                    )}

                    {brief.shared_copybook_notes.length > 0 && (
                      <div>
                        <div className="text-[10px] uppercase tracking-wider text-[#7A6C5F] font-semibold mb-1">
                          Copybook & Interface Notes
                        </div>
                        <ul className="space-y-1 text-[11px] text-[#5C5045] list-disc pl-4">
                          {brief.shared_copybook_notes.map((n, i) => (
                            <li key={i}>{n}</li>
                          ))}
                        </ul>
                      </div>
                    )}

                    {brief.external_runtime_risks.length > 0 && (
                      <div>
                        <div className="text-[10px] uppercase tracking-wider text-[#C92A2A] font-semibold mb-1">
                          External Runtime Risks
                        </div>
                        <ul className="space-y-1 text-[11px] text-[#C92A2A] list-disc pl-4">
                          {brief.external_runtime_risks.map((r, i) => (
                            <li key={i}>{r}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </div>
                )}
              </div>

              {/* Inspected File Source Preview */}
              {inspectedFile && (
                <div className="space-y-2">
                  <div className="rounded-xl border border-[#E5DDD0] bg-[#FFFDF9] px-3.5 py-2.5 text-xs flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <span className="font-semibold text-[#1F1A17] font-mono">
                        {inspectedFile.module_name}
                      </span>
                      <span className="text-[#7A6C5F] ml-2 font-mono">
                        {inspectedFile.relative_path}
                      </span>
                    </div>
                    {inspectedFile.paragraphs.length > 0 && (
                      <span className="text-[10px] font-mono text-[#7A6C5F]">
                        {inspectedFile.paragraphs.length} paragraphs
                      </span>
                    )}
                  </div>
                  <CodePane
                    title="Workspace Source Inspector"
                    subtitle={`${inspectedFile.loc} lines · ${inspectedFile.io_contract_hint}`}
                    code={inspectedFile.content}
                    badgeText={inspectedFile.kind.toUpperCase()}
                  />
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
};
