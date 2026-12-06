# Project Sentinel — Incident Pipeline Documentation

## End-to-End Incident Lifecycle Architecture

```
Prometheus (5s scrape + alert_rules.yml)
    │
    ├─► Alertmanager (/api/alerts/webhook) ──┐
    │                                         ▼
Background Monitoring Poller (15s) ──► upsert_incident_from_alerts()
    │                                    │  (Fingerprint & service deduplication)
    ▼                                    ▼
Service Health Probes (HTTP + TCP) ──► PostgreSQL (incidents, alerts, incident_events)
                                         │
                                         ▼
                              Frontend UI (Incidents, Monitoring, Dashboard)
```

## Components & Data Flow

1. **Prometheus Alert Rules (`infrastructure/prometheus/alert_rules.yml`)**:
   - Evaluates `DemoApiTargetDown` (`up{job="demo-api"} == 0`), `DemoWorkerTargetDown`, `DemoHighErrorRate`, `DemoHighLatency`, `DemoCpuOverload`, and `DemoMemoryPressure` every `5s`.
2. **Alertmanager Integration (`infrastructure/alertmanager/alertmanager.yml`)**:
   - Sends `firing` and `resolved` webhooks to `POST /api/alerts/webhook`.
3. **Alert Ingestion & Deduplication (`backend/app/api/alerts.py`, `backend/app/detection/anomaly_engine.py`)**:
   - `process_alertmanager_webhook()` maps labels (`service`, `severity`, `alertname`, `fingerprint`) and calls `upsert_incident_from_alerts()`.
   - Active alerts are deduplicated by `fingerprint` onto open incidents (`OPEN_INCIDENT_STATUSES`) so repeated scrapes update `observed_value` and `detected_at` without creating duplicate incidents.
   - Resolved Alertmanager notifications mark matching `Alert.status = "resolved"` without bypassing independent verification to resolve the incident.
4. **Background Monitoring Loop (`backend/app/main.py`)**:
   - Runs every `AUTO_POLLING_INTERVAL_SECONDS` (`15s` default, disabled in `APP_ENV=test`), refreshing `telemetry_sources`, probing `services` (HTTP for APIs/worker/Toxiproxy, direct `tcp://` + non-cascading `/health/db` for `demo-postgres`), and running `evaluate_and_detect_anomalies()`.
5. **Incident Management Actions (`backend/app/api/incidents.py`)**:
   - `POST /api/incidents/{id}/acknowledge` — Acknowledges incident and linked alerts with actor email & timestamp.
   - `POST /api/incidents/{id}/reopen` — Reopens a resolved incident and resets `verification_status` to `NOT_STARTED`.
   - `POST /api/incidents/{id}/escalate` — Transitions incident to `escalated` and refreshes reports.
