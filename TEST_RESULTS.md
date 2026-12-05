# Project Sentinel — Test Results

**Execution Date:** 2026-12-05  
**Summary Counts:**
- **Total Tests Executed:** 41 (24 live integration/system checks + 17 automated mocked unit/API/UI tests)
- **Passed:** 28 (11 live + 17 automated mocked)
- **Failed:** 12 (live failures exposing real bugs/gaps)
- **Blocked:** 1 (Live Groq primary completion — `GROQ_API_KEY` in `.env` rejected with `401 Invalid API Key`)

---

## 1. Phase 2 — Environment & Frontend Results

| Test ID | Type | Result | Evidence / Observation |
| :--- | :--- | :--- | :--- |
| `T-ENV-01` | Live | **FAIL** | 12/13 containers running; `sentinel-demo-api` was `Exited (0) 25 minutes ago` with no `restart` policy. Started manually via `docker compose start demo-api` for Phase 4. Backend `/health` returned `200 OK` (`database: connected`, `ollama_enabled: false`). |
| `T-ENV-02` | Live | **PASS (Diagnosed)** | Confirmed nothing listens on `:5174`; `sentinel-frontend` holds `:5173`. Local `npm run dev` falls back to `:5174`; stopping local Vite leaves open `:5174` browser tabs hitting `ERR_CONNECTION_REFUSED` on `ws://localhost:5174/`. |
| `T-FE-01` | Inspection + Live | **FAIL** | `:5173` serves production bundle (`200 OK`). Code inspection confirms fixed `w-64` sidebar in `AppLayout.tsx` breaks mobile layouts (`<768px`), and `CopilotPage`, `FaultLabPage`, `IncidentsPage`, `ReportsPage`, `ServicesPage` lack `catch`/retry error UIs. |

---

## 2. Phase 3 — Observability Results

| Test ID | Type | Result | Evidence / Observation |
| :--- | :--- | :--- | :--- |
| `T-OBS-01` | Live | **PASS (after start)** | Prometheus `/api/v1/targets` accurately showed `demo-api` `down` while exited, and `up` after start; `demo-worker` `up` (`5s` scrape). |
| `T-OBS-02` | Live | **FAIL** | Even with `demo-api` down for 25 minutes in Prometheus, **0 Sentinel incidents** existed (`GET /api/incidents` -> `[]`). No background poller or Prometheus Alertmanager webhook exists. |
| `T-OBS-03` | Live | **FAIL** | Loki `/loki/api/v1/query_range?query={job=~".+"}` returned `result: []` (0 entries). Loki's actual indexed labels are `["container","service","service_name"]`; `{service=~".+"}` returned real streams. |
| `T-OBS-04` | Live | **PASS (Partial)** | Tempo `/api/search` returned 20+ real spans (noisy `GET /metrics` scrapes). Grafana `/api/datasources` has 3 datasources; `/api/search` returned `[]` (no dashboards provisioned). |

---

## 3. Phase 4 — Fault Injection Results (All Isolated to Demo Environment)

| Test ID | Fault Injected | Target | Expected | Actual Result | Detection Time | Incident | Investigation | Recovery / Verify |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `T-FLT-01` | `demo-api` downtime (Exited) | `demo-api` | Detect down, investigate, verify fails while down | Detected `demo-api` & false-down `demo-postgres` | `7155 ms` (manual `/detection/run`) | `INC-001` (`real`) | **ABSTAINED** (`insufficient_evidence`, `39496 ms`) | `0` proposals; verify while down -> `failed` (`health_passed=False`) |
| `T-FLT-02` | `http_5xx_spike` (25s, med) | `demo-api` | Detect HTTP 5xx > 5% | Fault activated; `0` anomalies at start & `+6s` re-scan | Not detected | None | N/A | Experiment stopped cleanly (`200`) |
| `T-FLT-03` | `database_unavailable` (25s, med) | `demo-postgres` | Detect DB down, root cause DB pool, propose reset | Detected `service_health_status=0.5` x2 | `280 ms` | `INC-002` (`simulated`) | **ABSTAINED** (`insufficient_evidence`, `56208 ms`) | `0` proposals; stopped cleanly (`200`) |
| `T-FLT-04` | `network_degradation` (Toxiproxy 750ms) | `toxiproxy-gateway` | Detect latency > 500ms | Toxic added to Toxiproxy; `0` anomalies at start & `+6s` | Not detected | None | N/A | Stopped & toxic cleared (`200`) |
| `T-FLT-05` | `cpu_overload` (25s, high) | `demo-api` | Detect CPU >= 80% | `0` at start; `cpu_utilization_pct=95.2` at `+6s` re-scan | `~6000 ms` | `INC-003` (`simulated`) | **ABSTAINED** (`insufficient_evidence`, `70445 ms`) | `0` proposals; stopped cleanly (`200`) |
| `T-FLT-06` | `traffic_spike` (25s, med) | `demo-api` | k6 spike detected | `k6` absent; async burst 25 reqs; `0` anomalies at start & `+6s` | Not detected | None | N/A | Stopped cleanly (`200`) |
| `T-FLT-07` | `api_latency_spike` (25s, high) | `demo-api` | Detect latency spike, propose feature flag disable/reset | `avg_latency_ms=261.0153` via baseline deviation | `9279 ms` | `INC-004` (`simulated`) | **ABSTAINED** (`insufficient_evidence`, `33110 ms`) | `0` proposals; stopped cleanly (`200`) |
| `T-FLT-08` | `memory_pressure` (25s, high) | `demo-api` | Detect memory >= 82% | `memory_utilization_pct=93.8` at `+6s` re-scan | `~6000 ms` | Attached to `INC-004` | Not re-run | Manual `restore_demo_config` proposed -> approved -> executed -> verified `successful` -> `resolved` |

---

## 4. Phase 5 & 6 — Multi-Agent & LLM Provider Results

| Test ID | Type | Result | Evidence / Observation |
| :--- | :--- | :--- | :--- |
| `T-AGT-01` | Live (`metrics_analyst`) | **PASS** | Ran on OpenRouter (`openai/gpt-4o-mini`), cited real Prometheus/health alerts (`2–5` findings). |
| `T-AGT-02` | Live (`log_investigator`) | **FAIL** | Always received `0` logs because Loki query used `{job=~".+"}` instead of `{service=~".+"}`. |
| `T-AGT-03` | Live (`trace_dependency_investigator`) | **FAIL** | OpenRouter output rejected by `SpecialistAgentOutput` (`provenance` got `'tempo'` or `'otel_and_dependencies'` instead of `'real' \| 'simulated' \| 'hypothesis'`). Fell back to deterministic `None`. |
| `T-AGT-04` | Live (`historical_memory_analyst`) | **FAIL** | OpenRouter output rejected by `SpecialistAgentOutput` (`provenance` got `'historical_memory'`), AND Hindsight returned `404 Bank 'sentinel-default' not found`. |
| `T-AGT-05..06` | Live (`coordinator`, `remediation_planner`) | **FAIL** | Abstained with `insufficient_evidence` on all 4 real/simulated incidents (`INC-001`–`INC-004`), generating **0 hypotheses** and **0 recovery proposals**. |
| `T-AGT-07` | Live (`verification_analyst`) | **PASS** | Correctly returned `failed` on `INC-001` (down) and `successful` on `INC-004` (after `restore_demo_config`). |
| `T-LLM-01..03` | Live (Groq) | **BLOCKED** | `POST https://api.groq.com/openai/v1/chat/completions` returned `401 Invalid API Key` for current `.env` key. |
| `T-LLM-04` | Live (Groq -> OpenRouter fallback) | **PASS** | Groq `401` automatically fell back to OpenRouter `openai/gpt-4o-mini` (`200 OK`) in both Copilot and Investigation (though `401` wasted 3 retry attempts + `1.5s` sleep per call). |
| `T-LLM-05..07` | Mocked (`pytest`) | **PASS** | Mocked Groq->OpenRouter 503 fallback, invalid structured output rejection, and timeout/retry paths passed. |

---

## 5. Phase 7, 8, 9 — Copilot, Memory, Recovery & Reporting Results

| Test ID | Type | Result | Evidence / Observation |
| :--- | :--- | :--- | :--- |
| `T-COP-01..04` | Live | **PASS** | Copilot chat (`200`), PostgreSQL conversation list/history (`200`), and cross-user isolation (`admin` accessing `operator` conv -> `404`) all passed. |
| `T-COP-05` | Live (Hindsight) | **FAIL** | Hindsight `GET /health` is `200`, `GET /v1/default/banks` is `200`, but `sentinel-default` bank returns `404 Bank not found`; all live recall/retain operations marked `degraded`. |
| `T-COP-06` | Audit (CRUD/UI) | **FAIL (Missing)** | Missing: `DELETE` chat, `PATCH` rename chat, `POST` new empty chat, mobile chat layout, and error/retry UI. |
| `T-REC-01..05` | Live | **PASS** | Invalid target `sentinel-postgres` (`403`), invalid action `exec_bash` (`403`), unapproved execution (`403`), duplicate execution (`403`), and full `approve -> execute -> verify -> resolved` (`200`, `resolved`) all passed. |
| `T-REP-01..03` | Live | **PASS** | Markdown (`3098` chars, `201`), PDF (`5168` bytes, `application/pdf`, `200`), and missing incident (`404`) passed. |
| `T-REP-04` | Audit | **FAIL (Missing)** | Automatic report generation upon incident resolution and JSON report export are not implemented. |

---

## 6. Phase 10 — Automated Test Suites

| Suite | Command | Scope | Result |
| :--- | :--- | :--- | :--- |
| Backend `pytest` | `D:\SENTINEL\.venv\Scripts\python.exe -m pytest -v` | 13 tests (isolated SQLite + `respx` mocks) | **13 passed, 0 failed** (`15.44s`) |
| Frontend `vitest` | `npm test` (in `D:\SENTINEL\frontend`) | 4 component/page tests (`jsdom` + mocked `fetch`) | **4 passed, 0 failed** (`2.17s`) |
