# Project Sentinel — Recovery and Verification Documentation

## 1. Three-Level Risk Policy (`evaluate_risk_policy` in `backend/app/recovery/engine.py`)

| Tier | Risk Level | Policy Behavior | Examples |
| :--- | :--- | :--- | :--- |
| **LEVEL 1** | `low` (`risk_tier = 1`) | Automatic execution allowed **only** for explicitly pre-approved allowlisted demo actions (`auto_approve_policy = True`). | `run_demo_health_check`, `disable_faulty_feature_flag`, `restore_demo_config` |
| **LEVEL 2** | `medium` (`risk_tier = 2`) | Requires human approval by default (`requires_human_approval_level2`). Automation permitted only if `ALLOW_LEVEL2_AUTO_RECOVERY=true`. | `revert_seeded_config_change`, `restart_demo_worker`, `restart_demo_api` |
| **LEVEL 3** | `high` (`risk_tier = 3`) | Mandatory human approval (`mandatory_human_approval_level3`). **Never autonomous.** | `recycle_demo_db_connections` |

## 2. Deterministic Safety Controls

- **Target Allowlist**: Strictly limited to `{"demo-api", "demo-worker", "demo-postgres", "toxiproxy-gateway"}`.
- **Action Allowlist**: Only actions enabled in `remediation_actions` table may be proposed or executed.
- **Approval Ownership & Enforcement**: Level 2/3 executions require a persisted `ApprovalRecord` created by an authenticated human `operator` or `admin`.
- **Restricted Container Control**: `restart_demo_api` / `restart_demo_worker` communicate only with internal `docker-proxy` (`CONTAINERS=1, POST=1, EXEC=0, VOLUMES=0, IMAGES=0`) against `DOCKER_ALLOWED_CONTAINERS`. No shell or unrestricted Docker socket access is exposed.
- **Duplicate Execution Guard & Audit Trail**: Rejects concurrent `running` executions (`409`) and logs every proposal, approval, rejection, execution, failure, and emergency stop in `audit_logs` and `incident_events`.

## 3. Independent Verification Engine (`backend/app/verification/engine.py`)

Verification is strictly decoupled from recovery execution and tracks states:
`NOT_STARTED` → `PENDING` → `VERIFYING` → `VERIFIED` | `FAILED` | `TIMED_OUT`

Checks executed:
1. Independent HTTP & TCP service health probes (`check_services_health`).
2. Demo API `/health` active fault flags verification.
3. Fresh Prometheus metrics (`error_rate_pct < 5%`, `avg_latency_ms < 500ms`).
4. Recent Loki error logs (`{service=~".+"}`).

- Only `status == "VERIFIED"` (`outcome == "successful"`) transitions an incident to `resolved` and retains validated knowledge to Hindsight.
- On `FAILED` or `TIMED_OUT`, evidence is preserved, `next_recommendation` is populated, the incident moves to `failed_recovery` or `escalated`, and reports are refreshed.
