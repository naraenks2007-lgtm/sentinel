# Project Sentinel — AI Investigation Documentation

## State Machine (`InvestigationSession.status`)

`PENDING` → `COLLECTING_EVIDENCE` → `ANALYZING` → `COMPLETED` | `FAILED` | `INSUFFICIENT_EVIDENCE`

- **Concurrency Guard**: `run_multi_agent_investigation()` rejects duplicate simultaneous investigations on the same incident (`409 Conflict`) if a session is active in `PENDING`, `COLLECTING_EVIDENCE`, or `ANALYZING` within the last 3 minutes.
- **Retry Support**: Failed or insufficient-evidence investigations expose a **Retry Investigation** button on `IncidentDetailPage.tsx`.

## Evidence Collection & Non-Blocking Optional Sources

`_collect_ground_truth_bundle()` gathers:
1. Incident & alert records from PostgreSQL.
2. Live Prometheus metrics & targets (`fetch_live_metrics_snapshot`).
3. Loki container logs using `{service=~".+"}` (`LokiClient`).
4. OpenTelemetry traces via Tempo / OTLP buffer (`TempoTraceClient`).
5. Dependency graph backtracking (`backtrack_incident_dependencies`).
6. Historical memories from Hindsight (`HindsightClient` with automatic bank provisioning `PUT /v1/{tenant}/banks/{bank_id}`) + PostgreSQL historical resolved incidents.

If an optional source (e.g., traces or Hindsight) is unavailable, investigation continues with available sources and records the gap in `missing_evidence`.

## Multi-Agent Execution

- **4 Specialist Agents** run concurrently via `asyncio.gather()`:
  - `metrics_analyst`
  - `log_investigator`
  - `trace_dependency_investigator`
  - `historical_memory_analyst`
- **Root Cause Coordinator** synthesizes deduplicated evidence into ranked `RootCauseHypothesis` rows (`calibration_status = "uncalibrated"`).
- **LLM Gateway (`Groq` primary → `OpenRouter` fallback)**:
  - Fails fast on non-retryable `400/401/403/404` responses without wasting retry backoff.
  - When all LLM providers fail or are unconfigured (`has_any_provider() == False`), investigation transitions to `FAILED`, stores `error_message`, updates reports, and **never fabricates a root cause**.
  - When no alerts or degraded service signals exist, investigation abstains with `INSUFFICIENT_EVIDENCE`.
