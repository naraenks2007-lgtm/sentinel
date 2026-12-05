# Project Sentinel — Implementation Gap Report

This report documents every verified functional, reliability, UI/UX, and integration gap against the target capabilities.

---

## 1. Groq-Powered Chatbot (`Copilot`) Gaps

| Gap | Current State | Required State |
| :--- | :--- | :--- |
| **Delete Chat** | No `DELETE /api/copilot/conversations/{id}` endpoint; no UI delete button. | Backend `DELETE` endpoint (workspace & owner scoped, cascading messages) + UI delete control with confirmation. |
| **New Chat Persistence** | `+ New` in `CopilotPage.tsx` only clears local React state (`setConversationId(null)`). | Explicit `POST /api/copilot/conversations` (and clean draft/created UX) so New Chat is immediately selectable/manageable. |
| **Rename Chat** | No `PATCH /api/copilot/conversations/{id}` endpoint or UI inline rename. | Backend `PATCH` title update + UI edit button. |
| **Error Handling & Retry UI** | `CopilotPage.tsx` `sendMessage()` has `try ... finally` with NO `catch` block; `useEffect` fetches ignore errors. | Visible error alert banner with **Retry Last Message** button and optimistic-message rollback/status indicator. |
| **Responsive Chat Layout** | `h-[calc(100vh-5rem)]` with fixed `ml-12`/`mr-12` bubbles and uncollapsed conversation sidebar breaks on mobile (`<768px`). | Collapsible/drawer conversation list on mobile, responsive bubble widths (`max-w-[90%] sm:max-w-[80%]`), wrapping quick-prompt chips. |
| **Live Groq Key** | `.env` `GROQ_API_KEY` returned `401 Invalid API Key` during live probe. | User must provide a valid `GROQ_API_KEY` in `.env` (never committed) and `LLMGateway` must fail-fast on `401` and verify `GROQ_MODEL` exists in `/models`. |

---

## 2. Reliable AI Investigation & Controlled Self-Healing Gaps

| Gap | Current State | Required State |
| :--- | :--- | :--- |
| **Loki Log Query Failure** | Hardcoded `{job=~".+"}` returns 0 logs because Promtail emits `container`, `service`, `service_name`. | Query `{service=~".+"}` (and service-filtered `{service="demo-api"}`) so `log_investigator` and `verification_analyst` read real logs. |
| **Specialist Agent Schema Failures** | `trace_dependency_investigator` & `historical_memory_analyst` fail Pydantic `provenance` validation (`'tempo'`, `'otel_and_dependencies'`, `'historical_memory'`). | Explicitly constrain `provenance` enum in prompt + sanitize/coerce valid source-vs-provenance mapping so specialist agents succeed reliably. |
| **Over-Abstention on Real Incidents** | Coordinator abstains (`insufficient_evidence`, `0` proposals) on `INC-001`–`INC-004` even with clear health/CPU/latency alerts. | Distinguish *partial missing telemetry* (e.g. missing traces) from *zero evidence*; generate grounded hypotheses + recovery proposals when strong alerts/health failures exist. |
| **Hindsight Bank Not Auto-Created** | `sentinel-default` bank returns `404 Bank not found`; every recall/retain fails with `degraded`. | Ensure bank (`PUT /v1/{tenant}/banks/{bank_id}`) on startup or first Hindsight call before `recall`/`retain`/`list`. |
| **False `demo-postgres` Down Cascade** | `demo-postgres` uses `http://demo-api:8001/health/db`, falsely reporting `demo-postgres` as `down` whenever `demo-api` is down. | Probe `demo-postgres` independently (TCP/Postgres check or distinct diagnostic status) so backtracking separates API outage from DB outage. |
| **No Background Alert/Anomaly Loop** | Prometheus `down` targets or firing faults do NOT open Sentinel incidents automatically; requires manual `POST /api/detection/run`. | Add bounded background detection loop (plus optional Prometheus Alertmanager webhook endpoint `POST /api/alerts/webhook`) and Prometheus alert rules. |
| **3 Broken Fault Lab Scenarios** | `http_5xx_spike`, `network_degradation` (Toxiproxy), and `traffic_spike` (`k6` missing) produced `0` anomalies. | Generate multi-scrape traffic (`>=15s` or two scrape intervals) for `http_5xx_spike`, route `network_degradation` probes through `toxiproxy:8666`, add `request_rate_rps` / `k6` container or bounded load anomaly criteria. |
| **Slow Investigation Latency (33–70s)** | Sequential specialist calls + 3x retry on Groq `401` (`1.5s` sleep per call). | Fail-fast on HTTP `401/403/400` in `OpenAICompatibleAdapter.chat()`, and run the 4 independent specialist agents concurrently with `asyncio.gather()`. |
| **Noisy OTel `/metrics` Traces** | Tempo is flooded with `GET /metrics` 5s Prometheus scrapes. | Exclude `/metrics` and `/health` from `FastAPIInstrumentor` in `demo/demo_app/main.py` via `excluded_urls`. |
| **Grafana Dashboards Empty** | `GET /api/search` on Grafana returns `[]`. | Provision a Sentinel Demo Grafana dashboard JSON alongside the 3 datasources. |

---

## 3. Automatic Professional Incident Report Generation Gaps

| Gap | Current State | Required State |
| :--- | :--- | :--- |
| **Automatic Trigger on Resolution** | `verify_incident_recovery()` resolves the incident (`status = "resolved"`) without generating any report. | Automatically call `generate_incident_report()` (Markdown + PDF) inside `verify_incident_recovery()` when `outcome == "successful"` (with non-blocking error capture if PDF fails). |
| **JSON Report Export** | Only `markdown` and `pdf` formats are supported in `ReportGenerateRequest` and `generator.py`. | Add structured `json` report export option (`GET /api/reports/{id}/download?format=json` or `report_format="json"`). |
| **Report Error UI** | `ReportsPage.tsx` has no error banner or retry button if generation/download fails. | Display clear error alerts and retry states. |

---

## 4. Complete Responsive Frontend Gaps

| Gap | Current State | Required State |
| :--- | :--- | :--- |
| **Mobile Navigation Drawer** | `AppLayout.tsx` renders a fixed `w-64` sidebar on all screen sizes, breaking mobile (`375px`) viewports. | Hide sidebar below `md:` and add a top bar with slide-over mobile drawer toggle. |
| **Consistent Error & Retry States** | Only `DashboardPage`, `LoginPage`, and `RecoveryPage` catch/render API errors; `ServicesPage`, `MonitoringPage`, `IncidentsPage`, `IncidentDetailPage`, `InvestigationPage`, `DependencyMapPage`, `FaultLabPage`, `CopilotPage`, `ReportsPage`, `SettingsPage` drop errors as unhandled promise rejections. | Add unified error/retry state handling across every data-fetching page and mutation action. |
| **Responsive Tables & Charts** | Wide tables (`ServicesPage`, `IncidentsPage`, `MonitoringPage`) and SVG (`DependencyMapPage`) need horizontal scroll wrappers and responsive grid/flex wrapping on small screens. | Wrap all tables in `overflow-x-auto` and ensure header toolbars wrap cleanly on mobile. |
