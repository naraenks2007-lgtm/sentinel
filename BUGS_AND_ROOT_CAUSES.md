# Project Sentinel — Bugs and Root Causes

Every bug below was reproduced and observed directly against the running system or inspected source code during this audit.

---

### BUG-01 [CRITICAL]: Loki Queries Always Return Zero Logs (`{job=~".+"}` Label Mismatch)
- **Observed Symptom:** `GET /api/telemetry/logs` and `log_investigator` / `verification_analyst` consistently report 0 Loki logs (`missing_evidence: ['loki']`), even while containers are actively logging.
- **Reproducible Steps:**
  1. Run `curl -s "http://localhost:3100/loki/api/v1/labels"` -> returns `["container","service","service_name"]` (no `job` label).
  2. Run `curl -s "http://localhost:3100/loki/api/v1/query_range?query=%7Bjob%3D~%22.%2B%22%7D"` -> returns `"result": []`.
  3. Run `curl -s "http://localhost:3100/loki/api/v1/query_range?query=%7Bservice%3D~%22.%2B%22%7D"` -> returns container log streams.
- **Root Cause:** `infrastructure/loki/promtail-config.yml` relabels `container` and `service`, and Loki drops/omits `job` from indexed stream labels, while `backend/app/integrations/telemetry_clients.py`, `backend/app/investigation/orchestrator.py` (line 60), `backend/app/verification/engine.py` (line 66), and `frontend/src/pages/MonitoringPage.tsx` (line 17) all query `{job=~".+"}`.

---

### BUG-02 [CRITICAL]: Specialist Agents Fail Pydantic Validation (`provenance` Literal Error) & Pipeline Abstains
- **Observed Symptom:** In all 4 live investigations (`INC-001`, `INC-002`, `INC-003`, `INC-004`), `trace_dependency_investigator` and `historical_memory_analyst` failed LLM validation and fell back to `None`, causing `RootCauseCoordinator` to abstain (`insufficient_evidence`, 0 recovery proposals).
- **Reproducible Steps & Log Evidence:**
  Run `POST /api/incidents/{id}/investigate` on `INC-002`:
  ```
  2 validation errors for SpecialistAgentOutput
  findings.0.provenance
    Input should be 'real', 'simulated' or 'hypothesis' [type=literal_error, input_value='tempo', input_type=str]
  ```
  and for `historical_memory_analyst`:
  ```
  Input should be 'real', 'simulated' or 'hypothesis' [type=literal_error, input_value='historical_memory', input_type=str]
  ```
- **Root Cause:** `backend/app/investigation/orchestrator.py` (`_run_specialist_llm`, lines 135–147) tells the LLM the allowed values for `source`, and tells it the current provenance mode, but never specifies that each finding's `provenance` field must strictly be `'real'`, `'simulated'`, or `'hypothesis'`, and never coerces/normalizes invalid provenance values against the incident's provenance. Combined with Bug-01 (empty Loki logs), the Coordinator abstains on every real incident.

---

### BUG-03 [CRITICAL]: Hindsight Memory Always Degraded (`404 Bank 'sentinel-default' not found`)
- **Observed Symptom:** `GET /api/memory/status` reports `"status": "degraded", "error": "Hindsight unreachable (HTTPStatusError)"` and every Copilot/Investigation memory operation fails, even though `HINDSIGHT_API_KEY` is valid.
- **Reproducible Steps & Log Evidence:**
  1. `GET https://api.hindsight.vectorize.io/health` -> `200 {"status":"healthy","database":"connected"}`.
  2. `GET https://api.hindsight.vectorize.io/v1/default/banks` -> `200`.
  3. `GET https://api.hindsight.vectorize.io/v1/default/banks/sentinel-default/memories/list` -> `404 {"detail":"Bank 'sentinel-default' not found"}`.
- **Root Cause:** `backend/app/integrations/hindsight_client.py` assumes `HINDSIGHT_BANK_ID` (`sentinel-default`) already exists on Hindsight Cloud and never creates/ensures the bank before querying it. Furthermore, `check_health()` catches `404 HTTPStatusError` and mislabels it `"Hindsight unreachable"`.

---

### BUG-04 [HIGH]: `http_5xx_spike`, `network_degradation` (Toxiproxy), and `traffic_spike` Detect 0 Anomalies
- **Observed Symptom:** Running `POST /api/fault-lab/experiments` for `http_5xx_spike`, `network_degradation`, or `traffic_spike` returns `anomalies_detected: 0, incident_id: null` even after `+6s` re-scan.
- **Root Causes:**
  1. `http_5xx_spike` (`backend/app/fault_lab/service.py` lines 155–160): Fires 5 synchronous requests once, then immediately queries Prometheus `rate(demo_http_requests_total{status=~"5.."}[1m])`. Because `{status="500"}` is a new label series, Prometheus `rate()` requires >=2 scrapes (10–15s apart) with changing counter values to return a non-empty vector.
  2. `network_degradation` (`backend/app/fault_lab/service.py` lines 115–134): Installs a 750ms latency toxic on Toxiproxy (`sentinel-toxiproxy:8666`), then **never routes any HTTP traffic through `toxiproxy:8666`** and `anomaly_engine.py` never probes through Toxiproxy.
  3. `traffic_spike`: `k6` binary is not installed in `sentinel-backend` container or host; async burst sends 25 requests and `anomaly_engine.py` has no `request_rate_rps` anomaly rule.

---

### BUG-05 [HIGH]: No Automatic Incident Ingestion from Prometheus Alerts or Background Health Polling
- **Observed Symptom:** `sentinel-demo-api` remained `Exited (0)` for 25 minutes with Prometheus target `demo-api:8001` marked `health: "down"`, and `GET /api/dashboard/summary` showed `overall_health: "critical"` (`3/5` services healthy), yet `active_incidents` stayed `0`.
- **Root Cause:** No background monitoring task runs in `backend/app/main.py`, `infrastructure/prometheus/prometheus.yml` defines no alerting rules (`rule_files`), and no Alertmanager webhook endpoint exists in `backend/app/api/`. Incidents are only created on manual `POST /api/detection/run` or Fault Lab triggers.

---

### BUG-06 [HIGH]: `demo-postgres` Health Check Masks `demo-api` Outages
- **Observed Symptom:** Stopping `demo-api` caused `INC-001` to open with title `"Demo PostgreSQL Database: service_health_status anomaly detected"` even though `sentinel-demo-postgres` container was `Up (healthy)`.
- **Root Cause:** `backend/app/database/seed.py` (line 64) configures `demo-postgres`'s `health_endpoint` as `{DEMO_API_URL}/health/db`, so any `demo-api` outage is misattributed to `demo-postgres`.

---

### BUG-07 [HIGH]: `LLMGateway` Retries `401 Invalid API Key` 3 Times & Health Probe Does Not Validate Model ID
- **Observed Symptom:** Live `GROQ_API_KEY` returned `401 Invalid API Key`, yet every LLM call retried Groq 3 times (`0.5s + 1.0s` sleep) before failing over to OpenRouter, pushing 5-agent investigation latency to `33s–70s`. Also `check_providers_health()` only lists models without checking whether `GROQ_MODEL` / `OPENROUTER_MODEL` exists in the catalog or reporting `401` clearly.
- **Root Cause:** `backend/app/integrations/llm_gateway.py` (`chat()`, lines 114–150) treats all `httpx.HTTPError` (including non-retryable `401`/`403`/`404`) as retryable, and `check_providers_health()` (lines 253–267) ignores `self.default_model` presence in `models`.

---

### BUG-08 [MEDIUM]: `ws://localhost:5174/` `ERR_CONNECTION_REFUSED` & Missing `demo-api` Restart Policy
- **Observed Symptom:** Browser console reports `WebSocket connection to ws://localhost:5174/ failed: ERR_CONNECTION_REFUSED`; `sentinel-demo-api` was found `Exited (0)`.
- **Root Cause:** `docker-compose.yml` binds `sentinel-frontend` (Nginx) to `5173`. Running local `npm run dev` shifts Vite to `5174`; stopping Vite leaves open `5174` tabs polling Vite's HMR WebSocket. Meanwhile `docker-compose.yml` has no `restart: unless-stopped` on `demo-api` (and `ENABLE_DOCKER_RECOVERY=false` prevents `restart_demo_api` from recovering a stopped container).

---

### BUG-09 [MEDIUM]: Fixed Sidebar (`w-64`) & Unhandled Frontend Fetch Errors
- **Observed Symptom:** On mobile widths (`<768px`), the sidebar permanently consumes 256px of viewport width (`frontend/src/layouts/AppLayout.tsx` line 39). On 8 of 11 pages (including `CopilotPage.tsx`), `apiFetch` rejections have no `catch` block or retry UI.
- **Root Cause:** No responsive drawer breakpoint in `AppLayout.tsx` and missing error state/retry handlers across page components.

---

### BUG-10 [LOW]: Tempo Traces Flooded by `GET /metrics` & Empty Grafana Dashboards
- **Observed Symptom:** `GET /api/search` on Tempo returns predominantly `GET /metrics` 1ms spans every 5s from Prometheus scraping; Grafana `GET /api/search` returns `[]`.
- **Root Cause:** `demo/demo_app/main.py` instruments all FastAPI routes without excluding `/metrics` or `/health`, and `infrastructure/grafana/provisioning/` only provisions datasources without a dashboard JSON.
