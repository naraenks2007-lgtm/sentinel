# Project Sentinel

**Project Sentinel** is an AI-assisted incident investigation and controlled self-healing platform for software applications and infrastructure.

Monitoring detects anomalies deterministically. Specialized AI agents investigate evidence across metrics, logs, traces, service dependencies, and persistent Hindsight memory. Deterministic backend policy enforces human-in-the-loop approval and allowlisted recovery actions. Real verification probes confirm whether recovery actually succeeded before marking an incident resolved.

## Core Capabilities

- **Operational Dashboard**: Live health, service availability, firing alerts, Prometheus KPIs & charts, and empty states (no fabricated telemetry).
- **Observability Stack**: Prometheus (metrics), Loki + Promtail (logs), OpenTelemetry Collector + Grafana Tempo (traces), Grafana dashboards.
- **Deterministic Anomaly Detection**: Backend-calculated error rates, latency deviation %, moving averages, rate-of-change, threshold breaches, and optional Isolation Forest (`>= 20` points, explicitly non-probabilistic).
- **Dependency Mapping & Backtracking**: Traverses upstream callers and downstream dependencies (`demo-frontend → toxiproxy-gateway → demo-api → demo-postgres / demo-worker`) using real timestamps, alerts, and trace spans.
- **7-Agent Investigation System**: Metrics Analyst, Log Investigator, Trace & Dependency Investigator, Historical Memory Analyst, Root Cause Coordinator, Remediation Planner, Verification Analyst—with Pydantic schema validation and abstention (`"Insufficient evidence to determine the root cause."`) when evidence is missing.
- **LLM Gateway & Persistent Memory**: Groq API primary provider with automatic OpenRouter fallback (Ollama explicitly excluded); Hindsight API persistent contextual memory with PostgreSQL fallback and secret scrubbing.
- **Controlled Self-Healing & Verification**: Allowlisted action catalog, RBAC + human approval gates, target validation, audit logs, emergency stop, and post-recovery health/telemetry verification.
- **Fault Injection Lab**: Isolated Demo API, Demo Worker, Demo PostgreSQL, Toxiproxy, and k6 scenarios tagged explicitly as `simulated`.
- **Professional Reporting**: 20-section Markdown and PDF incident reports.

## Quick Start

1. Copy `.env.example` to `.env` and set `SECRET_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`, and `HINDSIGHT_API_KEY`.
2. Start the full stack with Docker Compose:
   ```bash
   docker compose up --build -d
   ```
3. Open the UI at `http://localhost:5173` (default demo operator: `operator@sentinel.local` / `SentinelOps!2026`).

See [Setup Guide](docs/setup.md), [Architecture](docs/architecture.md), [API Reference](docs/api.md), [Security](docs/security.md), [Evaluation](docs/evaluation.md), and [Judge Demo Guide](docs/demo_guide.md).
