# Project Sentinel — System Architecture

## 1. Architectural Philosophy

Project Sentinel is built on strict separation of concerns between **observation**, **investigation**, **policy/control**, **execution**, and **verification**:

1. **Monitoring detects problems**: Prometheus (metrics), Loki (logs), and OpenTelemetry/Tempo (traces) collect real telemetry from services. Observations carry explicit provenance (`real`, `simulated`, or `hypothesis`).
2. **Deterministic logic computes numbers & detects anomalies**: Error rates, latency deviations, moving averages, and threshold breaches are calculated deterministically in Python backend code—never estimated by an LLM.
3. **AI agents investigate problems**: Seven specialized agents analyze telemetry, dependency graphs, and Hindsight memory. Outputs are validated via Pydantic v2 schemas, untrusted telemetry is wrapped in data boundaries to mitigate prompt injection, and insufficient evidence triggers explicit abstention.
4. **Deterministic policy controls recovery**: Remediation actions come exclusively from a backend allowlisted action registry. An LLM can recommend an action ID, never invent commands or approve its own actions.
5. **Restricted executor runs approved actions**: Actions target only the isolated demo environment after explicit human approval and precondition checks.
6. **Verification proves recovery**: Post-recovery health checks and fresh telemetry determine `successful`, `partially_successful`, `failed`, or `inconclusive`. Incidents cannot transition to `Resolved` without passing verification.

## 2. Logical Architecture

```
React + TypeScript Frontend (Vite, Tailwind, Recharts)
        │  REST / JSON (JWT Auth, Workspace-scoped)
        ▼
FastAPI Backend (backend/app)
 ├── api/             REST endpoints (auth, dashboard, services, incidents,
 │                    investigation, dependencies, recovery, verification,
 │                    copilot, reports, fault_lab, settings)
 ├── core/            Settings, structured logging, correlation IDs, RBAC
 ├── database/        SQLAlchemy 2.0 async/sync sessions, seed data
 ├── models/          24 normalized PostgreSQL tables + Alembic migrations
 ├── monitoring/      Prometheus, Loki, Tempo/OTLP, Demo health collectors
 ├── detection/       Deterministic anomaly engine (thresholds, baseline, ROC, IF)
 ├── investigation/   Dependency backtracking + 7-agent orchestrator
 ├── integrations/    LLM Gateway (Groq -> OpenRouter fallback) & Hindsight client
 ├── memory/          Hindsight memory workflow + PostgreSQL fallback
 ├── recovery/        Allowlisted action registry, policy engine, audit logger
 ├── verification/    Before/after telemetry & health verification engine
 ├── copilot/         Context-grounded conversational assistant
 ├── reports/         Markdown & PDF (ReportLab) incident report generator
 └── fault_lab/       Isolated demo fault injection & experiment lifecycle
        │
        ├──► PostgreSQL (System of Record)
        ├──► Groq API / OpenRouter API (LLM Providers; Ollama excluded)
        ├──► Hindsight API (Persistent Contextual Memory)
        └──► Observability & Demo Stack (Docker Compose)
              ├── Prometheus (Metrics)
              ├── Loki + Promtail (Logs)
              ├── OTel Collector + Tempo (Distributed Traces)
              ├── Grafana (Dashboards)
              ├── Toxiproxy (Network degradation in demo)
              └── Demo App (demo-api, demo-worker, demo-postgres)
```

## 3. Data Provenance & Epistemic Boundaries

Every observation and conclusion in Sentinel carries an explicit provenance classification:
- `real`: Retrieved directly from live Prometheus/Loki/Tempo/health checks outside an active fault experiment, or from non-faulted infrastructure.
- `simulated`: Produced while an isolated Fault Injection Lab experiment is active on the demo environment.
- `hypothesis`: Synthesized by an AI agent during investigation; always linked to `evidence_references` and tagged `calibration_status: "uncalibrated"`.

## 4. Security Boundaries

- **No LLM infrastructure execution**: Agents only output structured Pydantic JSON referencing allowlisted `action_id` strings.
- **No self-approval**: Approval endpoints require an authenticated human user with `operator` or `admin` role; AI agents cannot invoke approval.
- **Prompt-injection defense**: All retrieved logs, spans, and historical records are sanitized/delimited as untrusted data blocks with explicit system instructions forbidding instruction override.
- **Secret isolation**: API keys (`GROQ_API_KEY`, `OPENROUTER_API_KEY`, `HINDSIGHT_API_KEY`) live only in backend environment variables and are never serialized to frontend responses or persisted in Hindsight memory.
- **Isolated Fault Lab**: Fault injection targets strictly the `demo-api`, `demo-worker`, and `demo-postgres` containers/endpoints on the isolated demo network.
