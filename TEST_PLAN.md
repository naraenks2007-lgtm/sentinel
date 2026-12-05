# Project Sentinel — Test Plan

## 1. Objectives & Scope
Validate the existing Project Sentinel implementation end-to-end across Docker infrastructure, frontend UI/network behavior, observability ingestion, fault injection, multi-agent investigation, Groq/OpenRouter failover, Hindsight memory, Copilot, controlled recovery, verification, reporting, and automated suites—without modifying feature code or exposing secrets.

## 2. Test Environment
- **Host OS:** Windows (`D:\SENTINEL`)
- **Stack:** Docker Compose (`sentinel-net`, 13 containers)
- **Live Credentials in `.env`:** `GROQ_API_KEY` (present), `OPENROUTER_API_KEY` (present), `HINDSIGHT_API_KEY` (present) — values never logged.
- **Automated Suites:** Isolated async SQLite + `respx` HTTP mocks (backend `pytest`); `jsdom` + mocked `fetch` (frontend `vitest`).

## 3. Test Cases by Phase

| Phase | Test ID | Test Case | Expected Outcome |
| :--- | :--- | :--- | :--- |
| **P2: Env & Frontend** | `T-ENV-01` | Inspect `docker ps -a`, port mappings, `/health` endpoints | All 13 containers running cleanly, `/health` 200 OK |
| **P2: Env & Frontend** | `T-ENV-02` | Diagnose `ws://localhost:5174/` `ERR_CONNECTION_REFUSED` & CORS | Identify root cause of WebSocket refusal and port collision |
| **P2: Env & Frontend** | `T-FE-01` | Inspect Auth, Dashboard, Responsive Layout, Error/Retry UI | Clean desktop + mobile layout, meaningful error & retry controls |
| **P3: Observability** | `T-OBS-01` | Query Prometheus `/api/v1/targets` | Both `demo-api` and `demo-worker` scraped `up` |
| **P3: Observability** | `T-OBS-02` | Verify Prometheus alert forwarding to Sentinel incidents | Down target or firing alert auto-creates Sentinel incident |
| **P3: Observability** | `T-OBS-03` | Query Loki using Sentinel's `{job=~".+"}` vs actual labels | Log entries returned for demo containers |
| **P3: Observability** | `T-OBS-04` | Query Tempo `/api/search` & Grafana `/api/search` | Real spans retrieved; Grafana datasources & dashboards present |
| **P4: Fault Lab** | `T-FLT-01` | `demo-api` downtime (container exited) | Detected, investigated, verification fails while down |
| **P4: Fault Lab** | `T-FLT-02` | `http_5xx_spike` | Error rate breach detected, incident opened & investigated |
| **P4: Fault Lab** | `T-FLT-03` | `database_unavailable` | DB failure detected, root cause identified, recovery proposed |
| **P4: Fault Lab** | `T-FLT-04` | `network_degradation` (Toxiproxy) | Toxiproxy toxic slows traffic, latency anomaly detected |
| **P4: Fault Lab** | `T-FLT-05` | `cpu_overload` | CPU >= 80% detected, incident opened |
| **P4: Fault Lab** | `T-FLT-06` | `traffic_spike` (`k6` / load) | k6 runs load, traffic/latency anomaly observed |
| **P4: Fault Lab** | `T-FLT-07` | `api_latency_spike` (buggy feature flag) | Latency anomaly detected, feature-flag fix recommended |
| **P4: Fault Lab** | `T-FLT-08` | `memory_pressure` | Memory >= 82% detected, `simulated` provenance tagged |
| **P5: Multi-Agent** | `T-AGT-01..07` | Verify all 7 agents, evidence grounding, abstention, calibration | Structured outputs pass validation; root cause supported by evidence |
| **P6: LLM Gateway** | `T-LLM-01..08` | Live Groq, OpenRouter fallback, invalid key, model validity, retry latency | Primary Groq works or fails over cleanly to OpenRouter |
| **P7: Copilot & Mem** | `T-COP-01..07` | Chat, persistence, Hindsight health/recall/retain, PG fallback, isolation, CRUD | Conversations persist, isolated per user; New/Delete/Rename audited |
| **P8: Recovery** | `T-REC-01..06` | Invalid target, invalid action, unapproved execute, duplicate execute, full E2E | Unsafe actions blocked (`403`); approved->execute->verify resolves |
| **P9: Reporting** | `T-REP-01..04` | MD/PDF generation, download, missing incident 404, auto-report & JSON check | Reports persist and download; gaps documented |
| **P10: Automation** | `T-AUT-01..02` | Run `pytest -v` and `npm test` | All existing automated tests pass |
