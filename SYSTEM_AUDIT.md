# Project Sentinel — System Audit

**Audit Date:** 2026-12-05  
**Repository:** `https://github.com/naraenks2007-lgtm/sentinel.git` (`D:\SENTINEL`)  
**Scope:** Complete read-only engineering audit and live execution verification across Docker Compose, FastAPI backend, React/Vite frontend, observability pipeline, LLM gateway, Hindsight memory, recovery engine, and reporting. Zero new feature code was implemented during this audit.

---

## 1. Architecture Inventory

| Layer | Key Files | Purpose |
| :--- | :--- | :--- |
| **Orchestration** | `docker-compose.yml`, `.env.example` | 13-service Docker stack (`postgres`, `demo-postgres`, `demo-api`, `demo-worker`, `toxiproxy`, `prometheus`, `loki`, `promtail`, `tempo`, `otel-collector`, `grafana`, `sentinel-backend`, `sentinel-frontend`). |
| **Backend Core & DB** | `backend/app/main.py`, `core/*`, `database/*`, `models/*`, `alembic/*` | FastAPI app, JWT+bcrypt auth, RBAC, 24 normalized SQLAlchemy tables, Alembic migration `0001_initial_schema.py`, idempotent startup seed (`seed.py`). |
| **Telemetry & Detection** | `integrations/telemetry_clients.py`, `monitoring/collector.py`, `detection/anomaly_engine.py` | Prometheus/Loki/Tempo/HTTP health clients, deterministic metric math, thresholds, baseline deviation, Isolation Forest (`>= 20` points). |
| **Investigation & Topology** | `investigation/dependency_graph.py`, `investigation/orchestrator.py` | Dependency BFS backtracking + 7-agent pipeline (`metrics_analyst`, `log_investigator`, `trace_dependency_investigator`, `historical_memory_analyst`, `root_cause_coordinator`, `remediation_planner`, `verification_analyst`). |
| **LLM & Memory** | `integrations/llm_gateway.py`, `integrations/hindsight_client.py`, `memory/service.py`, `copilot/service.py` | Groq primary + OpenRouter fallback (no Ollama), Hindsight REST client with secret scrubbing + PostgreSQL fallback, Copilot service. |
| **Recovery, Verification, Reports, Fault Lab** | `recovery/engine.py`, `verification/engine.py`, `reports/generator.py`, `fault_lab/service.py` | Allowlisted action registry, approval gates, post-recovery verification, Markdown/PDF generator (ReportLab), isolated demo fault scenarios. |
| **Demo App & Infra** | `demo/demo_app/main.py`, `worker.py`, `demo/fault_scenarios/k6_traffic_spike.js`, `infrastructure/*` | Instrumented FastAPI Orders API + Worker, Prometheus scrape config, Loki/Promtail, OTel Collector + Tempo, Grafana datasources, Toxiproxy config. |
| **Frontend** | `frontend/src/App.tsx`, `layouts/AppLayout.tsx`, `pages/*`, `contexts/AuthContext.tsx`, `services/api.ts` | React 18 + TypeScript + Vite + Tailwind + Recharts across 11 nav pages + Login + Incident Detail. |

---

## 2. Feature Classification Matrix

Classification follows strict empirical verification rules (code inspection alone never counts as verified):

| Feature / Subsystem | Status | Evidence & Notes |
| :--- | :--- | :--- |
| **Docker Compose & Core Health** | **Partially implemented / Broken in part** | 12/13 services ran cleanly; `sentinel-demo-api` was found `Exited (0)` with no `restart` policy, and `docker-compose.yml` lacks automated `demo-api` healthcheck. |
| **Backend Auth, RBAC, Workspace Isolation** | **Implemented and verified** | Live `POST /api/auth/login` (`200`), JWT verification, RBAC (`viewer` blocked `403` in pytest), Copilot user isolation (`404` on cross-user access), and secret non-exposure verified. |
| **Vite HMR WebSocket (`ws://localhost:5174/`)** | **Broken / Environment Conflict** | `sentinel-frontend` (Nginx) holds `:5173`; local `npm run dev` falls back to `:5174`; stopping local Vite leaves open `:5174` tabs failing HMR WebSocket reconnect (`ERR_CONNECTION_REFUSED`). |
| **Frontend Core Pages & Error/Retry Handling** | **Partially implemented** | Production build (`:5173`) loads and renders; however, `AppLayout.tsx` lacks mobile drawer/responsive collapse, and `CopilotPage`, `FaultLabPage`, `IncidentsPage`, `ReportsPage`, `ServicesPage` lack `catch`/retry error UIs. |
| **Prometheus Metrics Scraping** | **Implemented and verified** | Scrapes `demo-worker:8002` and `demo-api:8001` (once started) every 5s; real time-series returned. |
| **Prometheus Alert Forwarding** | **Missing** | Zero `rule_files` or Alertmanager webhook receiver; Prometheus `DOWN` targets do NOT auto-create Sentinel incidents without manual `POST /api/detection/run`. |
| **Loki + Promtail Log Pipeline** | **Broken (Query Mismatch)** | Promtail forwards logs with labels `container`, `service`, `service_name`. Sentinel queries `{job=~".+"}` everywhere, returning **0 logs** in live tests. |
| **OpenTelemetry + Tempo Traces** | **Implemented and verified (Noisy)** | Tempo receives real spans from `otel-collector`; however, `GET /metrics` 5s scrapes flood traces with noisy spans. |
| **Grafana Dashboards** | **Partially implemented** | Datasources (`Prometheus`, `Loki`, `Tempo`) provisioned; `GET /api/search` returned `[]` (no dashboards provisioned). |
| **Fault Injection Lab (7 Scenarios)** | **Partially implemented / Broken in 4 of 7 scenarios** | `database_unavailable`, `cpu_overload`, `api_latency_spike`, `memory_pressure` created incidents; `http_5xx_spike`, `network_degradation` (Toxiproxy), and `traffic_spike` (`k6` missing) produced **0 anomalies**. |
| **Multi-Agent Investigation System** | **Broken (Live Pipeline Abstains)** | In all 4 live incident investigations (`INC-001`–`INC-004`), `trace_dependency_investigator` and `historical_memory_analyst` failed Pydantic validation on `provenance`, `log_investigator` got 0 logs, and Coordinator abstained (`insufficient_evidence`, 0 proposals). |
| **Groq Primary LLM** | **Blocked by credentials** | Live probe against `https://api.groq.com/openai/v1/chat/completions` returned `401 Invalid API Key` for the `.env` key; mocked unit tests pass. |
| **OpenRouter Fallback LLM** | **Implemented and verified** | Live completion (`openai/gpt-4o-mini`) returned `200 OK` and successfully served Copilot + Investigation fallback when Groq failed. |
| **Hindsight Persistent Memory** | **Broken (Missing Bank Provisioning)** | `https://api.hindsight.vectorize.io/health` is `200 OK`, but `sentinel-default` bank does not exist (`404 Bank 'sentinel-default' not found`), causing all live recall/retain/health calls to report `degraded`. |
| **Copilot Basic Chat & PG Fallback** | **Implemented and verified** | `POST /api/copilot/chat`, `GET /conversations`, `GET /conversations/{id}`, PostgreSQL fallback, and user isolation verified live. |
| **Copilot Chat Management (New/Delete/Rename/Retry)** | **Missing / Partially implemented** | `+ New` only clears client state (`POST /conversations` missing); `DELETE`, `PATCH` (rename), responsive mobile layout, and error/retry UI are missing. |
| **Controlled Recovery Engine** | **Implemented and verified** | Allowlist validation (`403`), human approval enforcement (`403`), duplicate execution blocking (`403`), and `approve -> execute -> verify -> resolved` verified live on `INC-004`. (`restart_demo_api` cannot restart a stopped container while `ENABLE_DOCKER_RECOVERY=false`). |
| **Verification Engine** | **Implemented and verified** | Correctly returned `failed` when `demo-api` was down (`INC-001`) and `successful` after config reset (`INC-004`). |
| **Incident Reporting (MD/PDF)** | **Partially implemented** | Manual `POST /api/reports/generate` (Markdown & PDF) and `GET /download` (`application/pdf`) verified live; **automatic generation on resolution** and **JSON export** are missing. |
| **Automated Test Suites** | **Implemented and verified** | Backend `pytest`: 13/13 passed (SQLite + `respx` mocks); Frontend `vitest`: 4/4 passed (`fetch` mocks). |
