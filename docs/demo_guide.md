# Project Sentinel — Judge Demonstration Guide

Follow this repeatable 18-step demonstration sequence after starting the stack (`docker compose up --build -d`) and signing in at `http://localhost:5173` (`operator@sentinel.local` / `SentinelOps!2026`):

1. **Overview Dashboard (`/`)**: Verify overall system health is `healthy` (4–5 demo services healthy) and note live Prometheus metrics.
2. **Services (`/services`)**: Inspect `demo-frontend`, `toxiproxy-gateway`, `demo-api`, `demo-worker`, and `demo-postgres` health probes.
3. **Fault Injection Lab (`/fault-lab`)**: Select **API Latency Spike** or **Database Connection Pool / Unavailable** and click **Inject Fault**.
4. **Simulated Provenance**: Observe the experiment tagged `simulated` and note the newly opened incident link (`View Incident →`).
5. **Anomaly Detection**: Open the incident (`INC-001`) and inspect the firing alert(s) with observed vs baseline vs threshold values.
6. **Monitoring (`/monitoring`)**: Inspect Prometheus metrics, Loki error logs, and OpenTelemetry trace spans from `demo-api`.
7. **Multi-Agent Investigation (`/investigation` or Incident Detail)**: Click **Investigate with AI Agents**.
8. **Specialist Findings**: Inspect separate outputs from `metrics_analyst`, `log_investigator`, `trace_dependency_investigator`, and `historical_memory_analyst`.
9. **Dependency Backtracking (`/dependencies`)**: View the service graph highlighting the suspected failure origin and upstream/downstream propagation.
10. **Evidence-Grounded Hypothesis**: Review the Root Cause Coordinator hypothesis (`calibration_status: uncalibrated`) with linked evidence references and recommended allowlisted action (`restore_demo_config`).
11. **Human Approval Gate (`/recovery` or Incident Detail)**: Inspect the proposed action, target service (`demo-api`), risk level, and click **Approve**.
12. **Controlled Execution**: Click **Execute Approved Recovery** to restore Demo API configuration cleanly.
13. **Real Verification**: Click **Verify Recovery** to run live `/health`, DB readiness, fresh Prometheus metrics, and Loki log checks.
14. **Resolution & Knowledge Retention**: Observe the incident transition to `resolved` (and Hindsight memory retention status).
15. **Reports (`/reports`)**: Generate and download the 20-section Markdown or PDF incident report.
16. **Copilot & Historical Recall (`/copilot`)**: Ask *"What caused the latest failure?"* or *"Show similar historical incidents"* to verify contextual retrieval across PostgreSQL + Hindsight.
