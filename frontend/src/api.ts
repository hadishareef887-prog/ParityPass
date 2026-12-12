import type {
  BaselineComparisonReport,
  BehaviorPassport,
  FixtureInfo,
  HealthResponse,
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
};
