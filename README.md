# ParityPass — Verified AI Modernization of Legacy COBOL

**Team Nexus** | **CODERED'26 — Niveus Solutions Problem Statement 01: Verified AI Modernization of Legacy Code**

ParityPass uses **Google Gemini** (`google-genai`) to extract a plain-language **Rule Ledger** and translate a legacy COBOL module into **Java 21 (`BigDecimal`)**, then compiles and executes **both the original COBOL binary (via GnuCOBOL `cobc`) and the generated Java code** on identical baseline, boundary, rounding, seeded property/fuzzed, and invalid inputs to issue an auditable **Behavior Passport** for human review.

> **Golden Architectural Rule:** **Gemini is the translator and explainer — never the judge.** The compiled original COBOL binary is the behavioral reference oracle.

> **Epistemic Honesty Notice:** Finite differential tests provide behavioral evidence **only over the tested inputs** shown in the Behavior Passport. They do **not** formally prove equivalence across all possible inputs. Human review (`APPROVE` / `EDIT` / `REJECT`) is required prior to deployment.

---

## Verified Toolchain & Environment (Windows)

- **Python:** `3.12.10` inside `paritypass/.venv`
- **Java:** Microsoft Build of OpenJDK `21.0.13` (`javac` & `java`)
- **COBOL Oracle:** `cobc (GnuCOBOL) 3.2.0` (Windows MinGW NODB build at `C:\Users\hadis\GnuCOBOL\bin\cobc.exe`, auto-detected by `backend/config.py`)
- **Coverage Tooling:** Official **JaCoCo 0.8.12** (`org.jacoco.agent-0.8.12-runtime.jar` and `org.jacoco.cli-0.8.12-nodeps.jar`, EPL-2.0) in `backend/tools/jacoco/`
- **Frontend:** Node.js + Vite + React + TypeScript + Tailwind CSS

---

## Setup Instructions (Windows PowerShell 5.1)

1. **Create your server-side `.env` file** (never commit `.env` to git):
   ```powershell
   cd "c:\Users\hadis\Desktop\New Folder\Hackathon\paritypass"
   Copy-Item .env.example .env
   ```
   Edit `.env` and set `GEMINI_API_KEY=<your-google-ai-studio-key>`.
   Leave `GEMINI_MODEL=` blank to auto-discover an available `generateContent` model via `client.models.list()`, or set a specific verified model ID.

2. **Install / Verify Python dependencies** (already created in `.venv`):
   ```powershell
   .\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
   ```

3. **Install Frontend dependencies**:
   ```powershell
   cd frontend
   npm.cmd install
   ```

---

## Where Google Gemini Is Used

All Gemini calls go through `backend/gemini_client.py` using the official `google-genai` SDK (`from google import genai`) with structured JSON outputs (`response_mime_type="application/json"`), bounded retries (`MAX_RETRIES = 3`, exponential backoff `2s -> 4s -> 8s` + jitter on `HTTP 429` / `503` / timeouts / invalid JSON), and strict server-side key isolation:

| Feature | Method in `backend/gemini_client.py` | Purpose | Model Selection |
|---------|--------------------------------------|---------|-----------------|
| **Rule Ledger Extraction** | `extract_rule_ledger()` | Extracts rules (`R-01`..`R-05`), exact COBOL `[start_line, end_line]`, thresholds, input schema, and `unsupported_constructs` | `GEMINI_MODEL` if set, else auto-discovered via `client.models.list()` |
| **Java 21 Translation** | `translate_to_java()` | Generates standalone `ParityTarget.java` (`BigDecimal`, `HALF_UP` / `DOWN` matching `ROUNDED` vs truncation) with `// @rule R-XX` traceability tags | Same discovered model |
| **Counterexample-Guided Bounded Repair** | `repair_java()` | Receives one minimal failing counterexample (COBOL vs Java output or `javac` error) and repairs Java (capped at `MAX_REPAIRS = 3`) | Same discovered model |
| **Fair Baseline (Eval Only)** | `translate_baseline_single_shot()` | Direct single-shot COBOL→Java translation without Rule Ledger, boundary generation, or repair loop | Same discovered model |

*(For offline CI unit testing without network/API billing, `--mock-llm` / `mock_llm=True` activates `MockGeminiClient`, and every resulting passport/report explicitly tags `"execution_mode": "mock_offline_ci"`.)*

---

## Legacy Fixtures & Licenses

All COBOL modules and test datasets are **100% synthetic, self-written works** by Team Nexus under the **MIT License** — see [`fixtures/LICENSES.md`](fixtures/LICENSES.md):
- `fixtures/inv_fee/INV-FEE.cbl` — Synthetic Invoice Late-Fee Calculator (`R-01`..`R-05`)
- `fixtures/tier_disc/TIER-DISC.cbl` — Synthetic Tiered Order Discount & Rounding module (COBOL truncation without `ROUNDED` vs `ROUNDED` tax)

---

## Running Tests, Evaluation & Live Web App

### 1. Run Unit & Integration Tests
```powershell
cd "c:\Users\hadis\Desktop\New Folder\Hackathon\paritypass"
.\.venv\Scripts\pytest.exe -v
```

### 2. Run Fair Baseline vs ParityPass Evaluation
- **Live Gemini mode** (requires `GEMINI_API_KEY` in `.env`):
  ```powershell
  .\.venv\Scripts\python.exe eval\run_eval.py
  ```
- **Offline CI mock mode**:
  ```powershell
  .\.venv\Scripts\python.exe eval\run_eval.py --mock-llm
  ```
Reports are written to `eval/reports/eval_latest.json` and `eval/reports/EVAL_REPORT.md`.

### 3. Launch Live Web UI & Backend API
Terminal 1 (FastAPI backend on port `8000`):
```powershell
cd "c:\Users\hadis\Desktop\New Folder\Hackathon\paritypass"
.\.venv\Scripts\uvicorn.exe backend.main:app --host 127.0.0.1 --port 8000
```
Terminal 2 (Vite React frontend on port `5173`):
```powershell
cd "c:\Users\hadis\Desktop\New Folder\Hackathon\paritypass\frontend"
npm.cmd run dev
```
Open `http://localhost:5173`.

---

## Known Limitations & Failure Modes

- **Finite Differential Testing ≠ Formal Proof:** Passing all tested baseline, boundary, rounding, and seeded property cases does not prove equivalence over untested inputs.
- **Batch STDIN/STDOUT Scope:** Local differential execution targets self-contained COBOL batch calculation modules. External `EXEC SQL`, `EXEC CICS`, `CALL`, and dataset `ASSIGN` I/O are flagged under `unsupported_constructs` rather than executed.
- **Bounded Repair Cap (`MAX_REPAIRS = 3`):** If mismatches remain after 3 repair iterations, ParityPass halts and marks the passport `PARTIAL_OR_UNRESOLVED`, surfacing failing counterexamples in `residual_risks`.
- **Rate Limits (`HTTP 429`):** Free-tier Gemini quotas can throttle bursty runs; bounded retries (`2s -> 4s -> 8s` + jitter) handle transient limits and surface clear non-crashing diagnostics if exhausted.
