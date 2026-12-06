# Project Sentinel — Monitoring Status Documentation

## Live Monitoring Endpoint (`GET /api/monitoring/overview`)

Returns a unified real-time operational snapshot with `last_updated` UTC timestamp:
- **Telemetry Sources**: Live readiness probes for Prometheus (`/-/ready`), Loki (`/ready`), Tempo (`/ready`), and Demo API (`/health`).
- **Services**: Live HTTP (`/health`, `/version`) and TCP (`tcp://demo-postgres:5432`) service probes reporting `healthy`, `degraded`, `down`, or `unknown`.
- **Prometheus Metrics & Scrape Targets**: `request_rate_rps`, `error_rate_pct` (with `increase()[2m]` fallback for new 5xx label series), `avg_latency_ms`, `p95_latency_ms`, `p99_latency_ms`, `cpu_utilization_pct`, `memory_utilization_pct`, and active scrape targets from `/api/v1/targets`.
- **Active Firing Alerts**: Open firing alerts from PostgreSQL.
- **Loki Logs**: Live container logs queried via `{service=~".+"}` (matching Promtail labels `container`, `service`, `service_name`).
- **OpenTelemetry Traces**: Spans from Grafana Tempo (excluding noisy `/metrics` and `/health` scrapes in `demo_app`) with fallback to Sentinel's OTLP receiver buffer.

## Frontend Monitoring Page (`frontend/src/pages/MonitoringPage.tsx`)

- **Auto-Refresh**: Polls `/api/monitoring/overview` every `10s` with pause/resume toggle and manual **Refresh Now** button.
- **Explicit States**: Distinguishes `healthy`, `degraded`, `down`, `unknown`, and `monitoring_unavailable`.
- **No Fabricated Data**: When Prometheus or Loki is unavailable, displays `Monitoring Unavailable` empty/error states with a **Retry** button and never renders synthetic fallback numbers.
