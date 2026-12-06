# Incident Report: INC-001 — Demo API simulated latency

_Updated at 2026-12-05T23:11:59.196595+00:00 | Data Provenance: `simulated` | Verification Status: `VERIFIED`_

## 1. Incident Summary
One-click AI recover test

## 2. Incident ID
- **Code**: `INC-001` (`70128fda-262f-423a-b111-5f47cf2c2f42`)

## 3. Severity
- **Severity**: `high`

## 4. Affected Services
- demo-api

## 5. Detection Details
- **Detection Source**: `manual_operator`
- **First Observed**: `2026-12-05T23:11:50.008944`
- **Acknowledged**: `False` (unacknowledged)

## 6. Incident Timeline
- `2026-12-05T23:11:50.012604` **[incident_created]** (operator@sentinel.local): Incident INC-001 created manually: Demo API simulated latency
- `2026-12-05T23:11:52.743194` **[recovery_proposed]** (operator@sentinel.local): Proposed Level-1 (low) action 'restore_demo_config' on 'demo-api' [auto_approved_level1_demo_allowlist].
- `2026-12-05T23:11:55.659722` **[recovery_executed]** (operator@sentinel.local): Executed recovery 'restore_demo_config' on 'demo-api'. Verification is now PENDING.
- `2026-12-05T23:11:59.184289` **[verification_completed]** (verification_analyst): Verification VERIFIED (outcome=successful). Health check passed=True, active_faults_present=False. Loki unavailable; log verification skipped.

## 7. Relevant Metrics & Alerts
- No metric alerts attached to this incident.

## 8. Relevant Log Findings
- No Loki log investigation findings recorded.

## 9. Trace and Dependency Findings
- No trace/dependency findings recorded.

## 10. AI Agent Findings
- No specialist agent findings recorded.

## 11. Root-Cause Hypothesis & Assessment
- **Hypothesis** (status: `proposed`, suspected service: `demo-postgres`): demo-postgres: One-click AI recover test — applying 'restore_demo_config'.

## 12. Supporting Evidence
- No supporting evidence references recorded.

## 13. Contradictory Evidence & Confidence Limitations
- **Confidence Label**: `moderate` | **Calibration Status**: `uncalibrated`

## 14. Remediation Recommendations & Risk Classification
- `restore_demo_config` on `demo-api` (Level 1 / `low`, policy: `auto_approved_level1_demo_allowlist`): demo-postgres: One-click AI recover test — applying 'restore_demo_config'.

## 15. Approval History
- No human approval recorded.

## 16. Recovery Execution Details
- `restore_demo_config` status=`executed` started=`2026-12-05 23:11:52.778918+00:00` completed=`2026-12-05 23:11:52.959587+00:00`

## 17. Verification Results
- **Verification Status**: `VERIFIED` | **Outcome**: `successful` | **Health Check Passed**: `True`
- **Summary**: Verification VERIFIED (outcome=successful). Health check passed=True, active_faults_present=False. Loki unavailable; log verification skipped.

## 18. Final Incident Status
- **Status**: `resolved` | **Resolved At**: `2026-12-05T23:11:59.177557+00:00`