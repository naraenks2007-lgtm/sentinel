# Project Sentinel — Recommended Implementation Order

This sequence prioritizes fixing foundational data/pipeline blockers first so every subsequent feature (Groq chatbot, AI investigation, self-healing, auto-reporting, responsive UI) is built on verified telemetry and working integrations.

---

## Stage 1 — Fix Observability, Hindsight & LLM Gateway Foundations (Prerequisite)
1. **Loki LogQL Label Fix (`BUG-01`)**: Update `telemetry_clients.py`, `orchestrator.py`, `verification/engine.py`, and `MonitoringPage.tsx` to query `{service=~".+"}` (with service-specific filters where applicable).
2. **Hindsight Bank Auto-Provisioning (`BUG-03`)**: Add idempotent bank creation (`ensure_bank`) in `HindsightClient` (`PUT /v1/{tenant}/banks/{bank_id}`) and surface exact status codes (`404` vs `401` vs network error) in `check_health()`.
3. **LLM Gateway Fail-Fast & Model Validation (`BUG-07`)**: Stop retrying non-retryable `400/401/403/404` responses in `OpenAICompatibleAdapter.chat()`, surface explicit `401` / `invalid_model` status in `check_providers_health()`, and update `GROQ_API_KEY` in `.env` with a valid Groq key.
4. **Demo Health & OTel Noise (`BUG-06`, `BUG-10`)**: Separate `demo-postgres` readiness from `demo-api` outage (direct Postgres/TCP check or dedicated check), add `restart: unless-stopped` on `demo-api` in `docker-compose.yml`, exclude `/metrics` & `/health` in `demo/demo_app/main.py` OTel instrumentation, and add a Grafana dashboard JSON.

## Stage 2 — Reliable Multi-Agent Investigation & Background Detection
5. **Fix Specialist Agent Schema Grounding & Concurrency (`BUG-02`)**:
   - Explicitly specify `provenance` must be `'real' | 'simulated' | 'hypothesis'` in `_run_specialist_llm` and normalize/validate defensively.
   - Run the 4 independent specialist agents concurrently via `asyncio.gather()`.
   - Tune Coordinator abstention criteria so strong health/metric/log evidence produces a grounded hypothesis & allowlisted recovery recommendation, reserving abstention strictly for genuinely missing/contradictory evidence.
6. **Background Anomaly Polling + Alertmanager Webhook (`BUG-05`)**:
   - Add a controlled background loop in `backend/app/main.py` (with safe lock/interval) and/or Prometheus Alertmanager rules + `POST /api/alerts/webhook` so `demo-api` downtime or metric spikes automatically open incidents.
7. **Fix the 3 Broken Fault Lab Scenarios (`BUG-04`)**:
   - `http_5xx_spike`: Sustain periodic fault requests across 2+ Prometheus scrape intervals (e.g., background task for `duration_seconds`) or add direct error-counter delta check.
   - `network_degradation`: Route probe traffic through `toxiproxy:8666` so latency is actually measured by Prometheus & Sentinel.
   - `traffic_spike`: Run `k6` container/runner or sustain async load + add `request_rate_rps` threshold in `anomaly_engine.py`.

## Stage 3 — Complete Groq-Powered Chatbot (New, Delete, Rename, Retry)
8. **Backend Copilot CRUD (`backend/app/api/copilot.py`)**:
   - `POST /api/copilot/conversations` (explicit New Chat creation)
   - `PATCH /api/copilot/conversations/{id}` (Rename Chat)
   - `DELETE /api/copilot/conversations/{id}` (Delete Chat with workspace + owner isolation)
9. **Frontend Copilot UX (`frontend/src/pages/CopilotPage.tsx`)**:
   - Add New Chat, Rename Chat, Delete Chat UI controls, loading skeletons, error banner + Retry button, and mobile-friendly drawer/bubble sizing.

## Stage 4 — Automatic Professional Incident Report Generation & JSON Export
10. **Auto-Report on Resolution (`backend/app/verification/engine.py`)**:
    - Trigger `generate_incident_report()` automatically when `verify_incident_recovery()` transitions an incident to `resolved` (generating Markdown + PDF or storing both, without failing resolution if PDF rendering errors).
11. **JSON Export (`backend/app/reports/generator.py`, `api/reports.py`, `ReportsPage.tsx`)**:
    - Support `json` format export alongside `markdown` and `pdf`, plus UI error/retry feedback.

## Stage 5 — Complete Responsive Frontend & Final E2E Re-Verification
12. **Responsive Shell & Unified Error Handling (`AppLayout.tsx` + All Pages)**:
    - Add responsive mobile drawer navigation in `AppLayout.tsx`, horizontal scroll wrappers for all tables/graphs, and consistent error/loading/retry states across all 11 pages.
13. **End-to-End Verification Campaign**:
    - Re-run all 7 Fault Lab scenarios live, verify live Groq primary + OpenRouter fallback, verify Hindsight recall/retain, test mobile (`375px`) and desktop (`1440px`) viewports, and execute expanded `pytest` + `vitest` suites.
