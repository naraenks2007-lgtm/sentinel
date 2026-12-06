# Project Sentinel — Report Generation Documentation

## Automatic Lifecycle Upsert (`backend/app/reports/generator.py`)

`refresh_all_incident_reports()` automatically refreshes both **Markdown** and **PDF** reports (plus structured `json_content`) whenever an incident transitions through key lifecycle milestones:
- `investigation_completed`
- `investigation_failed`
- `remediation_generated`
- `recovery_approved` / `recovery_rejected`
- `recovery_executed`
- `verification_failed`
- `incident_resolved`
- `incident_escalated`

## Idempotency & Data Integrity

- `upsert_incident_report()` updates the existing `(incident_id, report_format)` row in `generated_reports`, incrementing `version`, updating `last_trigger_event` and `updated_at`, and overwriting `{incident_code}_latest.{md,pdf,json}` without creating duplicate stale report records.
- Reports are compiled directly from PostgreSQL tables (`incidents`, `alerts`, `incident_events`, `investigation_sessions`, `agent_findings`, `root_cause_hypotheses`, `evidence_references`, `recovery_executions`, `approval_records`, `verification_results`).
- Verification status and errors are faithfully recorded: a failed or incomplete recovery is never presented as successful.

## Endpoints & Exports (`backend/app/api/reports.py`)

- `POST /api/reports/generate` (`report_format`: `markdown` | `pdf` | `json`)
- `GET /api/reports` (ordered by `updated_at DESC`, includes `version` and `last_trigger_event`)
- `GET /api/reports/{report_id}` (in-app preview)
- `GET /api/reports/{report_id}/download?format=markdown|pdf|json`
