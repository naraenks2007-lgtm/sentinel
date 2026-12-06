# Incident Report: INC-001 — Demo PostgreSQL connection error

_Updated at 2026-12-06T05:05:37.653080+00:00 | Data Provenance: `real` | Verification Status: `VERIFIED`_

## 1. Incident Summary
demo-postgres unreachable

## 2. Incident ID
- **Code**: `INC-001` (`8eed9b6c-b977-40f5-b65c-71e0126a75b6`)

## 3. Severity
- **Severity**: `critical`

## 4. Affected Services
- demo-postgres

## 5. Detection Details
- **Detection Source**: `manual_operator`
- **First Observed**: `2026-12-06T05:05:17.373567`
- **Acknowledged**: `False` (unacknowledged)

## 6. Incident Timeline
- `2026-12-06T05:05:17.378536` **[incident_created]** (operator@sentinel.local): Incident INC-001 created manually: Demo PostgreSQL connection error
- `2026-12-06T05:05:26.496294` **[recovery_proposed]** (operator@sentinel.local): Proposed Level-3 (high) action 'recycle_demo_db_connections' on 'demo-postgres' [mandatory_human_approval_level3].
- `2026-12-06T05:05:26.551141` **[recovery_approved]** (operator@sentinel.local): Recovery 'recycle_demo_db_connections' approved by operator@sentinel.local.
- `2026-12-06T05:05:29.896398` **[recovery_executed]** (operator@sentinel.local): Executed recovery 'recycle_demo_db_connections' on 'demo-postgres'. Verification is now PENDING.
- `2026-12-06T05:05:37.618316` **[verification_completed]** (verification_analyst): Verification VERIFIED (outcome=successful). Health check passed=True, active_faults_present=False. Loki unavailable; log verification skipped.

## 7. Relevant Metrics & Alerts
- No metric alerts attached to this incident.

## 8. Relevant Log Findings
- No Loki log investigation findings recorded.

## 9. Trace and Dependency Findings
- No trace/dependency findings recorded.

## 10. AI Agent Findings
- No specialist agent findings recorded.

## 11. Root-Cause Hypothesis & Assessment
- **Hypothesis** (status: `proposed`, suspected service: `demo-api`): demo-api: demo-postgres unreachable — applying 'recycle_demo_db_connections'.

## 12. Supporting Evidence
- No supporting evidence references recorded.

## 13. Contradictory Evidence & Confidence Limitations
- **Confidence Label**: `moderate` | **Calibration Status**: `uncalibrated`

## 14. Remediation Recommendations & Risk Classification
- `recycle_demo_db_connections` on `demo-postgres` (Level 3 / `high`, policy: `human_approved`): demo-api: demo-postgres unreachable — applying 'recycle_demo_db_connections'.

## 15. Approval History
- Decision `approved` at `2026-12-06T05:05:26.552233` by user `8709a112-af06-4263-bbe6-eb0bb1fdb021` (comment: Approved via AI Recover)

## 16. Recovery Execution Details
- `recycle_demo_db_connections` status=`executed` started=`2026-12-06 05:05:26.613773+00:00` completed=`2026-12-06 05:05:26.979305+00:00`

## 17. Verification Results
- **Verification Status**: `VERIFIED` | **Outcome**: `successful` | **Health Check Passed**: `True`
- **Summary**: Verification VERIFIED (outcome=successful). Health check passed=True, active_faults_present=False. Loki unavailable; log verification skipped.

## 18. Final Incident Status
- **Status**: `resolved` | **Resolved At**: `2026-12-06T05:05:37.605743+00:00`