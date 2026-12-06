# Project Sentinel — Core Functionality Audit

**Date:** 2026-12-05  
**Scope:** End-to-end pipeline trace of incident creation, AI investigation, remediation/recovery, verification, live monitoring, automatic reporting, and chat deletion.

---

## 1. End-to-End Incident Pipeline Trace

```
Prometheus (scrape 5s) + Service Health Probes
  │  [GAP: No alert rules, no Alertmanager, no background poller, no ingestion webhook]
  ▼
Detection Engine (backend/app/detection/anomaly_engine.py)
  │  [BUG: Only triggered manually; http_5xx/network_degradation/traffic_spike undetected]
  ▼
PostgreSQL (incidents, alerts, incident_events)
  │  [BUG: demo-postgres shares demo-api health URL; no acknowledgement state/endpoint]
  ▼
Investigation Orchestrator (backend/app/investigation/orchestrator.py)
  │  [BUG: Loki {job=~".+"} empty; Pydantic rejects agent provenance; Hindsight 404 bank;
  │        no PENDING/COLLECTING_EVIDENCE/ANALYZING/COMPLETED/FAILED states; no concurrency lock]
  ▼
Remediation & Recovery Engine (backend/app/recovery/engine.py)
  │  [BUG: 0 proposals on abstention; no 3-level risk automation policy; cannot restart exited demo-api]
  ▼
Verification Engine (backend/app/verification/engine.py)
  │  [BUG: Missing NOT_STARTED/PENDING/VERIFYING/VERIFIED/FAILED/TIMED_OUT states; no auto-report]
  ▼
Report Generator (backend/app/reports/generator.py)
  │  [BUG: Manual-only; never refreshed on lifecycle events; creates duplicates; no JSON export]
  ▼
Frontend UI (IncidentDetailPage, MonitoringPage, ReportsPage, CopilotPage)
     [BUG: No auto-refresh/timestamps on MonitoringPage; no retry investigation UI; no delete chat]
```

---

## 2. Detailed Issue-by-Issue Root Cause Analysis

### Issue 1: Incident creation and incident management are not working correctly
- **Relevant Files:**
  - `infrastructure/prometheus/prometheus.yml`
  - `backend/app/main.py`
  - `backend/app/detection/anomaly_engine.py` (`evaluate_and_detect_anomalies`)
  - `backend/app/monitoring/collector.py` (`check_services_health`, `fetch_live_metrics_snapshot`)
  - `backend/app/database/seed.py` (`DEMO_SERVICES`)
  - `backend/app/models/incidents.py` (`Incident`), `backend/app/models/telemetry.py` (`Alert`)
- **Root Causes:**
  1. **Missing Prometheus Alert Pipeline & Background Monitor:** `prometheus.yml` has zero alerting rules (`rule_files`), no Alertmanager service exists, `POST /api/alerts/ingest` (or Alertmanager webhook) does not exist, and `main.py` runs no background anomaly/health monitoring loop. When `sentinel-demo-api` stops, Prometheus marks it `DOWN` but zero incidents are created.
  2. **Broken Fault-to-Alert Signals:** `http_5xx_spike` fires 5 requests once, so Prometheus `rate(...{status=~"5.."}[1m])` returns `[]` (needs >=2 scrapes across 10s+); `network_degradation` configures Toxiproxy port `8666` but never sends traffic through it; `anomaly_engine.py` has no `request_rate_rps` check for `traffic_spike`.
  3. **False Dependency Health Attribution:** `seed.py` sets `demo-postgres` `health_endpoint` to `{DEMO_API_URL}/health/db`, causing `demo-api` outages to falsely mark `demo-postgres` as `down`.
  4. **Missing Acknowledgement & Reopen/Recovery Lifecycle:** `Alert` and `Incident` lack explicit acknowledgement endpoints (`POST /api/incidents/{id}/acknowledge`), and resolved incidents cannot cleanly distinguish resolved alerts vs new regressions without clean deduplication by `(workspace_id, primary_service_id, metric_name)`.
- **Reproduction:** Stop `demo-api` (`docker compose stop demo-api`), wait 30s, call `GET /api/incidents` -> `[]` (no incident created).

### Issue 2 & 3: AI investigation & root cause analysis not working properly inside incidents
- **Relevant Files:**
  - `backend/app/investigation/orchestrator.py` (`_collect_ground_truth_bundle`, `_run_specialist_llm`, `run_multi_agent_investigation`)
  - `backend/app/integrations/telemetry_clients.py` (`LokiClient.query_range`)
  - `backend/app/integrations/hindsight_client.py` (`HindsightClient`)
  - `backend/app/integrations/llm_gateway.py` (`OpenAICompatibleAdapter.chat`)
  - `backend/app/models/incidents.py` (`InvestigationSession`)
  - `frontend/src/pages/IncidentDetailPage.tsx`, `frontend/src/pages/InvestigationPage.tsx`
- **Root Causes:**
  1. **Loki LogQL Mismatch:** Promtail labels logs with `container`, `service`, `service_name` (no `job` label). `orchestrator.py` queries `{job=~".+"}` and gets 0 logs.
  2. **Pydantic Validation Failure on Specialist Agents:** `_run_specialist_llm` does not constrain `provenance` to `'real' | 'simulated' | 'hypothesis'`. Live LLMs returned `'tempo'`, `'otel_and_dependencies'`, and `'historical_memory'`, failing `SpecialistAgentOutput.model_validate()` and dropping `trace_dependency_investigator` & `historical_memory_analyst` findings.
  3. **Hindsight Bank Not Auto-Provisioned:** `sentinel-default` bank returns `404 Bank 'sentinel-default' not found`, failing every `recall`/`retain` call.
  4. **Over-Abstention & Missing States:** `InvestigationSession.status` only has `running`/`completed` (lacks `PENDING`, `COLLECTING_EVIDENCE`, `ANALYZING`, `COMPLETED`, `FAILED`, `INSUFFICIENT_EVIDENCE`). No duplicate-investigation lock exists. Coordinator abstains even when clear deterministic health/metric alerts exist, producing 0 hypotheses and 0 remediation plans.
  5. **Groq 401 Retried 3x:** Invalid/expired `GROQ_API_KEY` triggers 3 retries with backoff per agent call before OpenRouter fallback; sequential agent execution takes 33–70s.
- **Reproduction:** Trigger `database_unavailable` -> `POST /api/incidents/{id}/investigate` -> returns `abstained: true, status: insufficient_evidence`, `hypotheses: []`.

### Issue 4: Remediation and recovery do not work
- **Relevant Files:**
  - `backend/app/recovery/engine.py`, `backend/app/models/recovery.py`, `backend/app/database/seed.py`, `frontend/src/pages/RecoveryPage.tsx`, `docker-compose.yml`
- **Root Causes:**
  1. Investigation abstention leaves `recoveries: []`, so no remediation plan is generated.
  2. No 3-level risk policy (`LEVEL 1 LOW RISK` auto-execution for pre-approved allowlisted demo actions; `LEVEL 2 MEDIUM RISK` approval by default unless explicit org policy permits; `LEVEL 3 HIGH RISK` mandatory human approval + safeguards).
  3. `restart_demo_api` uses `POST http://demo-api:8001/_internal/control/reset` when `ENABLE_DOCKER_RECOVERY=false`, which fails with `ConnectError` whenever `demo-api` container is actually stopped/down.
- **Reproduction:** Stop `demo-api`, propose `restart_demo_api`, approve, execute -> fails with `ConnectError`.

### Issue 5: Recovery verification does not work properly
- **Relevant Files:**
  - `backend/app/verification/engine.py`, `backend/app/models/recovery.py` (`VerificationResult`), `frontend/src/pages/IncidentDetailPage.tsx`
- **Root Causes:**
  1. `execute_approved_recovery` mixes execution and verification state (`incident.status = "verifying"`).
  2. `VerificationResult` lacks explicit `status` lifecycle (`NOT_STARTED`, `PENDING`, `VERIFYING`, `VERIFIED`, `FAILED`, `TIMED_OUT`) and timeout handling.
  3. Failed verification transitions incident to `failed_recovery` without preserving structured re-remediation recommendations or updating incident reports.

### Issue 6: Monitoring section does not display up-to-date information
- **Relevant Files:**
  - `frontend/src/pages/MonitoringPage.tsx`, `backend/app/api/services.py`, `backend/app/monitoring/collector.py`
- **Root Causes:**
  1. `MonitoringPage.tsx` loads once on mount (no polling interval), displays no Prometheus KPIs (CPU, memory, request rate, error rate, latency, targets, active alerts), shows no `last_updated` timestamp, has no error/retry state, and defaults LogQL to `{job=~".+"}` (0 logs).

### Issue 7: Generated reports are not updated with the latest incident information
- **Relevant Files:**
  - `backend/app/reports/generator.py`, `backend/app/api/reports.py`, `backend/app/models/assistant.py` (`GeneratedReport`), `frontend/src/pages/ReportsPage.tsx`
- **Root Causes:**
  1. Reports are only generated on manual button click; investigation, remediation, approval, execution, verification, and resolution never trigger report upsert/refresh.
  2. `GeneratedReport` has no unique/idempotent per-incident report tracking (`updated_at`, `version`, `last_event`), creating duplicate stale snapshots instead of refreshing the incident's report.
  3. JSON export (`format=json`) is missing.

### Issue 8: Chat history does not have a working delete option
- **Relevant Files:**
  - `backend/app/api/copilot.py`, `frontend/src/pages/CopilotPage.tsx`
- **Root Causes:**
  1. `DELETE /api/copilot/conversations/{conversation_id}` does not exist in `copilot.py`.
  2. `CopilotPage.tsx` has no delete icon, no confirmation dialog, no empty state when all chats are deleted, and no error/retry handling.
