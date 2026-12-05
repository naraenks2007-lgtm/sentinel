# Project Sentinel — REST API Reference

Interactive OpenAPI/Swagger documentation is available at `http://localhost:8000/docs`.

All `/api/*` endpoints (except `/api/auth/register`, `/api/auth/login`, `/health`, and `/api/telemetry/otlp/traces`) require `Authorization: Bearer <jwt>`.

## Endpoint Groups

### Authentication
- `POST /api/auth/register` — Register a new user (`viewer` or `operator`; public registration cannot self-escalate to `admin`).
- `POST /api/auth/login` — Authenticate and receive JWT token.
- `GET /api/auth/me` — Return current authenticated user profile.

### Dashboard & Evaluation
- `GET /api/dashboard/summary` — Workspace health, service availability, active/resolved counts, firing alerts, live Prometheus metrics, memory & provider status.
- `GET /api/dashboard/metrics?minutes=30` — Real Prometheus time-series metrics.
- `GET /api/dashboard/activity` — Recent incidents and audit logs.
- `GET /api/dashboard/evaluation` — Measured MTTR, investigation duration, recovery & verification success rates.

### Services, Dependencies & Telemetry
- `GET /api/services` — List monitored services.
- `GET /api/services/{service_id}` — Get service details.
- `GET /api/services/{service_id}/dependencies` — Upstream/downstream edges.
- `GET /api/services/{service_id}/health` — Run live HTTP health probe.
- `GET /api/dependencies/graph` — Full service dependency graph.
- `GET /api/telemetry/sources` — Prometheus, Loki, OTel, Demo API status.
- `GET /api/telemetry/live` — Instant Prometheus metric snapshot.
- `GET /api/telemetry/logs` — Query Loki LogQL range.
- `GET /api/telemetry/traces` — Query Tempo / OTLP trace buffer.
- `POST /api/telemetry/otlp/traces` — OTLP/HTTP JSON span receiver.
- `POST /api/detection/run` — Trigger service health probes + deterministic anomaly scan.

### Incidents, Investigation & Verification
- `GET /api/incidents` — List/filter incidents.
- `POST /api/incidents` — Create incident manually.
- `GET /api/incidents/{incident_id}` — Full incident details, alerts, findings, hypotheses, recoveries, verifications.
- `PATCH /api/incidents/{incident_id}` — Update incident (rejects manual `resolved` without passing `VerificationResult`).
- `GET /api/incidents/{incident_id}/timeline` — Chronological `incident_events`.
- `POST /api/incidents/{incident_id}/investigate` — Run 7-agent investigation orchestrator.
- `GET /api/incidents/{incident_id}/findings` — Per-agent findings.
- `GET /api/incidents/{incident_id}/hypotheses` — Root-cause hypotheses (`calibration_status: uncalibrated`).
- `GET /api/incidents/{incident_id}/backtrack` — Dependency backtracking analysis.
- `POST /api/incidents/{incident_id}/verify` — Execute real verification checks.
- `GET /api/incidents/{incident_id}/verification` — List verification results.

### Controlled Recovery
- `GET /api/recovery/actions` — Allowlisted backend action catalog.
- `GET /api/recovery/executions` — List recovery proposals/executions.
- `POST /api/recovery/proposals` — Propose an allowlisted action on an allowed demo target.
- `POST /api/recovery/{execution_id}/approve` — Human operator/admin approval.
- `POST /api/recovery/{execution_id}/reject` — Human operator/admin rejection.
- `POST /api/recovery/{execution_id}/execute` — Execute pre-approved recovery action.
- `POST /api/recovery/{execution_id}/stop` — Emergency stop.
- `GET /api/recovery/{execution_id}/status` — Poll recovery status.

### Copilot, Memory, Reports, Fault Lab & Settings
- `POST /api/copilot/chat`, `GET /api/copilot/conversations`, `GET /api/copilot/conversations/{id}`
- `GET /api/memory/status`
- `POST /api/reports/generate`, `GET /api/reports`, `GET /api/reports/{id}`, `GET /api/reports/{id}/download`
- `GET /api/fault-lab/scenarios`, `GET /api/fault-lab/experiments`, `POST /api/fault-lab/experiments`, `POST /api/fault-lab/experiments/{id}/stop`
- `GET /api/settings/status`
