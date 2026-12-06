# Project Sentinel — Final Test Results (Post-Repair)

**Verification Date:** 2026-12-05  
**Summary Counts:**
- **Total Tests Executed:** 32 (12 live integration/E2E checks + 14 backend `pytest` + 6 frontend `vitest`)
- **Passed:** 30 (10 live + 14 backend `pytest` + 6 frontend `vitest`)
- **Failed:** 1 (Immediate `http_5xx_spike` instant check at `t=0.2s` returned `0` anomalies before Prometheus's 5s scrape window elapsed)
- **Blocked:** 1 (Live Groq primary completion — `.env` `GROQ_API_KEY` returned `401 Invalid API Key`; OpenRouter fallback verified live)

---

## 1. Live End-to-End Scenarios (Docker Compose Stack)

| Scenario | Check | Type | Result | Observed Evidence |
| :--- | :--- | :--- | :--- | :--- |
| **A** | Stop `demo-api` -> auto-detection via Prometheus/Alertmanager + poller | Live | **PASS** | `INC-011` auto-created in `14.1s` (`source=prometheus_alertmanager`, `affected=['demo-api']`). Acknowledge `200 OK`. |
| **B** | Multi-agent investigation on `INC-011` + Hindsight bank auto-provisioning | Live | **PASS** | `HINDSIGHT_STATUS: success`; Investigation `COMPLETED`, `abstained=False`, `provider=openrouter`, hypothesis + `restart_demo_api` proposed. (`historical_memory_analyst` used deterministic fallback on that run while `metrics_analyst`, `trace_dependency_investigator`, `log_investigator` ran on OpenRouter.) |
| **D** | Fault Lab `network_degradation` (Toxiproxy 750ms) | Live | **PASS** | `INC-012` opened (`anomalies_detected=1`), `proxy_probes=[200..200]` routed through Toxiproxy. |
| **D2** | Fault Lab `http_5xx_spike` instant detection (`t=0.2s`) | Live | **FAIL** | Returned `anomalies_detected=0` immediately before Prometheus scraped the new 5xx counter (requires >=5s–10s scrape interval). |
| **F** | Controlled recovery (`approve` -> `execute` `restart_demo_api` via `docker-proxy`) | Live | **PASS** | `Approved: 200`, `Executed: 200 executed` (`docker_socket_proxy_restart`, `status_code=204`). |
| **G** | Independent Verification (`FAILED` while down -> `VERIFIED` after restart) | Live | **PASS** | Before restart: `status=FAILED`, `health_passed=False` (not resolved). After restart: `status=VERIFIED`, `outcome=successful`, `incident.status=resolved`, `verification_status=VERIFIED`. |
| **H** | Live Monitoring Overview (`/api/monitoring/overview`) | Live | **PASS** | Returned `last_updated` UTC timestamp, `logs=50` via `{service=~".+"}`, `firing_alerts=9`, live targets & service statuses. |
| **I** | Auto-updated Markdown, PDF, and JSON Reports | Live | **PASS** | Auto-updated across lifecycle (`version=6`, `last_trigger_event=incident_resolved`), PDF `7359` bytes, JSON `status=resolved`, `verification.status=VERIFIED`. |
| **J** | Copilot Chat Deletion & User Isolation | Live | **PASS** | Cross-user delete by `admin` -> `404`; owner delete -> `200 {'deleted': True}`; second conversation preserved. |
| **LLM** | Live Groq vs OpenRouter Fallback | Live / Blocked | **BLOCKED (Groq) / PASS (OpenRouter)** | Groq returned `401 Invalid API Key`; OpenRouter `openai/gpt-4o-mini` returned `200 OK` via automatic failover. |

---

## 2. Automated Test Suites (Mocked & Isolated)

### Backend (`D:\SENTINEL\.venv\Scripts\python.exe -m pytest -v`) — **14 passed, 0 failed** (`27.22s`)
1. `test_register_login_and_me` — **PASSED**
2. `test_viewer_cannot_trigger_fault_or_approve_recovery` — **PASSED**
3. `test_settings_never_expose_api_keys` — **PASSED**
4. `test_secret_redaction_and_untrusted_wrapping` — **PASSED**
5. `test_metric_calculations_and_zero_guards` — **PASSED**
6. `test_isolation_forest_requires_sufficient_history` — **PASSED**
7. `test_alertmanager_webhook_and_mocked_investigation_and_failed_verification` — **PASSED** (Scenario B, C, G mocked)
8. `test_investigation_abstains_when_no_evidence_present` — **PASSED**
9. `test_investigation_reports_failure_when_llm_unavailable` — **PASSED** (Scenario C: `status="FAILED"`, no fabricated root cause)
10. `test_dependency_graph_backtrack_copilot_and_chat_deletion` — **PASSED** (Scenario J: chat delete + isolation)
11. `test_groq_to_openrouter_fallback` — **PASSED**
12. `test_invalid_structured_output_rejected` — **PASSED**
13. `test_hindsight_retain_recall_and_degradation` — **PASSED**
14. `test_three_level_risk_policy_recovery_and_reports` — **PASSED** (Scenario E, F, G, I: Level 1/2/3 risk tiers, approval gate, MD/PDF/JSON export)

### Frontend (`npm test` in `D:\SENTINEL\frontend`) — **6 passed, 0 failed** (`8.08s`)
1. `StatusBadge` & `EmptyState` rendering — **PASSED**
2. `LoginPage` rendering & form toggle — **PASSED**
3. `FaultLabPage` scenarios & simulated badge — **PASSED**
4. `RecoveryPage` action catalog & approval controls — **PASSED**
5. `CopilotPage` delete conversation & confirmation modal — **PASSED**
6. `MonitoringPage` `monitoring_unavailable` state without fabricated metrics — **PASSED**

### Production Build (`npm run build` in `D:\SENTINEL\frontend`)
- `tsc -b && vite build` — **PASSED** (`dist/` built cleanly).
