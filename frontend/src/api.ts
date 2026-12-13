import type {
  BaselineComparisonReport,
  BehaviorPassport,
  FixtureInfo,
  HealthResponse,
  PipelineStreamEvent,
  WorkspaceBrief,
  WorkspaceScanReport,
} from "./types";

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init,
  });
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const body = await resp.json();
      detail = body.detail || JSON.stringify(body);
    } catch {
      detail = await resp.text();
    }
    throw new Error(detail);
  }
  return (await resp.json()) as T;
}

async function consumeSseStream(
  url: string,
  payload: unknown,
  onEvent: (ev: PipelineStreamEvent) => void,
  signal?: AbortSignal
): Promise<void> {
  const resp = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  });
  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const body = await resp.json();
      detail = body.detail || JSON.stringify(body);
    } catch {
      detail = await resp.text();
    }
    throw new Error(detail);
  }
  if (!resp.body) {
    throw new Error("Streaming response body missing from backend.");
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    const frames = buffer.split("\n\n");
    buffer = frames.pop() ?? "";
    for (const frame of frames) {
      const lines = frame.split(/\r?\n/);
      for (const ln of lines) {
        if (ln.startsWith("data: ")) {
          const jsonStr = ln.slice(6).trim();
          if (!jsonStr) continue;
          try {
            const parsed = JSON.parse(jsonStr) as PipelineStreamEvent;
            onEvent(parsed);
          } catch {
            // Skip malformed SSE frame cleanly
          }
        }
      }
    }
  }

  if (buffer.trim()) {
    for (const ln of buffer.split(/\r?\n/)) {
      if (ln.startsWith("data: ")) {
        try {
          onEvent(JSON.parse(ln.slice(6).trim()) as PipelineStreamEvent);
        } catch {
          // ignore
        }
      }
    }
  }
}

export const api = {
  health: () => requestJson<HealthResponse>("/api/health"),
  fixtures: () => requestJson<FixtureInfo[]>("/api/fixtures"),
  runPipeline: (payload: {
    module_name: string;
    cobol_source: string;
    custom_inputs: string[];
    run_fuzz: boolean;
    mock_llm: boolean;
  }) =>
    requestJson<BehaviorPassport>("/api/run", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  streamRunPipeline: (
    payload: {
      module_name: string;
      cobol_source: string;
      custom_inputs: string[];
      run_fuzz: boolean;
      mock_llm: boolean;
    },
    onEvent: (ev: PipelineStreamEvent) => void,
    signal?: AbortSignal
  ) => consumeSseStream("/api/run/stream", payload, onEvent, signal),
  listPassports: () => requestJson<BehaviorPassport[]>("/api/passports"),
  getPassport: (id: string) => requestJson<BehaviorPassport>(`/api/passports/${encodeURIComponent(id)}`),
  reviewPassport: (
    id: string,
    payload: {
      action: "APPROVE" | "EDIT" | "REJECT";
      reviewer_name: string;
      notes: string;
      edited_java_code?: string;
    }
  ) =>
    requestJson<BehaviorPassport>(`/api/passports/${encodeURIComponent(id)}/review`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getLatestEval: () => requestJson<BaselineComparisonReport>("/api/eval/latest"),
  runEval: (mockLlm: boolean) =>
    requestJson<BaselineComparisonReport>(`/api/eval/run?mock_llm=${mockLlm}`, {
      method: "POST",
    }),
  getDefaultWorkspace: () => requestJson<WorkspaceScanReport>("/api/workspace/default"),
  scanWorkspacePath: (directoryPath: string) =>
    requestJson<WorkspaceScanReport>("/api/workspace/scan", {
      method: "POST",
      body: JSON.stringify({ directory_path: directoryPath }),
    }),
  scanWorkspaceUpload: (
    workspaceName: string,
    files: Array<{ relative_path: string; content: string }>
  ) =>
    requestJson<WorkspaceScanReport>("/api/workspace/scan-upload", {
      method: "POST",
      body: JSON.stringify({ workspace_name: workspaceName, files }),
    }),
  getWorkspaceBrief: (report: WorkspaceScanReport, mockLlm: boolean) =>
    requestJson<WorkspaceBrief>("/api/workspace/brief", {
      method: "POST",
      body: JSON.stringify({ report, mock_llm: mockLlm }),
    }),
  streamWorkspaceRun: (
    payload: {
      workspace_name: string;
      modules: Array<{
        module_name: string;
        relative_path: string;
        cobol_source: string;
        baseline_inputs: string[];
        invalid_inputs: string[];
      }>;
      run_fuzz: boolean;
      mock_llm: boolean;
    },
    onEvent: (ev: PipelineStreamEvent) => void,
    signal?: AbortSignal
  ) => consumeSseStream("/api/workspace/run/stream", payload, onEvent, signal),
};
