"""Automatic & on-demand Incident Report Generator (Markdown, ReportLab PDF, and JSON export)."""

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.assistant import GeneratedReport
from app.models.incidents import (
    AgentFinding,
    EvidenceReference,
    Incident,
    IncidentEvent,
    InvestigationSession,
    RootCauseHypothesis,
)
from app.models.recovery import ApprovalRecord, RecoveryExecution, VerificationResult
from app.models.telemetry import Alert


def _esc(text: Any) -> str:
    return str(text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


async def build_report_payload(db: AsyncSession, incident: Incident) -> tuple[str, dict[str, Any]]:
    """Compile live database records into both Markdown and structured JSON without fabricating data."""
    events = list(
        (
            await db.execute(
                select(IncidentEvent)
                .where(IncidentEvent.incident_id == incident.id)
                .order_by(IncidentEvent.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    alerts = list(
        (
            await db.execute(
                select(Alert).where(Alert.incident_id == incident.id).order_by(Alert.detected_at.asc())
            )
        )
        .scalars()
        .all()
    )
    sessions = list(
        (
            await db.execute(
                select(InvestigationSession)
                .where(InvestigationSession.incident_id == incident.id)
                .order_by(desc(InvestigationSession.created_at))
            )
        )
        .scalars()
        .all()
    )
    latest_session = sessions[0] if sessions else None
    findings = list(
        (
            await db.execute(
                select(AgentFinding).where(AgentFinding.incident_id == incident.id)
            )
        )
        .scalars()
        .all()
    )
    hypotheses = list(
        (
            await db.execute(
                select(RootCauseHypothesis)
                .where(RootCauseHypothesis.incident_id == incident.id)
                .order_by(RootCauseHypothesis.rank.asc())
            )
        )
        .scalars()
        .all()
    )
    evidence = list(
        (
            await db.execute(
                select(EvidenceReference).where(EvidenceReference.incident_id == incident.id)
            )
        )
        .scalars()
        .all()
    )
    recoveries = list(
        (
            await db.execute(
                select(RecoveryExecution)
                .where(RecoveryExecution.incident_id == incident.id)
                .order_by(RecoveryExecution.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
    approvals = list(
        (
            await db.execute(
                select(ApprovalRecord)
                .where(ApprovalRecord.incident_id == incident.id)
                .order_by(ApprovalRecord.decided_at.asc())
            )
        )
        .scalars()
        .all()
    )
    verifications = list(
        (
            await db.execute(
                select(VerificationResult)
                .where(VerificationResult.incident_id == incident.id)
                .order_by(desc(VerificationResult.verified_at))
            )
        )
        .scalars()
        .all()
    )

    top_hyp = hypotheses[0] if hypotheses else None
    latest_ver = verifications[0] if verifications else None
    now_iso = datetime.now(timezone.utc).isoformat()

    json_payload: dict[str, Any] = {
        "generated_at": now_iso,
        "incident": {
            "id": incident.id,
            "incident_code": incident.incident_code,
            "title": incident.title,
            "description": incident.description,
            "severity": incident.severity,
            "status": incident.status,
            "verification_status": incident.verification_status,
            "affected_services": incident.affected_services or [],
            "provenance": incident.provenance,
            "detection_source": incident.detection_source,
            "acknowledged": incident.acknowledged,
            "acknowledged_by": incident.acknowledged_by,
            "first_observed_at": incident.first_observed_at.isoformat(),
            "resolved_at": incident.resolved_at.isoformat() if incident.resolved_at else None,
        },
        "timeline": [
            {
                "timestamp": ev.created_at.isoformat(),
                "event_type": ev.event_type,
                "actor": ev.actor,
                "summary": ev.summary,
            }
            for ev in events
        ],
        "alerts_and_metrics": [
            {
                "metric_name": a.metric_name,
                "observed_value": a.observed_value,
                "baseline_value": a.baseline_value,
                "threshold_value": a.threshold_value,
                "severity": a.severity,
                "detection_method": a.detection_method,
                "source": a.source,
                "provenance": a.provenance,
                "status": a.status,
                "detected_at": a.detected_at.isoformat(),
            }
            for a in alerts
        ],
        "investigation": {
            "session_id": latest_session.id if latest_session else None,
            "status": latest_session.status if latest_session else "NOT_STARTED",
            "abstained": latest_session.abstained if latest_session else False,
            "provider_used": latest_session.provider_used if latest_session else None,
            "model_used": latest_session.model_used if latest_session else None,
            "error_message": latest_session.error_message if latest_session else None,
            "missing_evidence": latest_session.missing_evidence if latest_session else [],
            "agent_findings": [
                {
                    "agent_name": f.agent_name,
                    "summary": f.summary,
                    "findings": f.findings,
                    "missing_evidence": f.missing_evidence,
                    "provider_used": f.provider_used,
                    "model_used": f.model_used,
                }
                for f in findings
            ],
            "hypotheses": [
                {
                    "rank": h.rank,
                    "hypothesis": h.hypothesis,
                    "suspected_service": h.suspected_service,
                    "confidence_label": h.confidence_label,
                    "calibration_status": h.calibration_status,
                    "supporting_evidence": h.supporting_evidence,
                    "contradictory_evidence": h.contradictory_evidence,
                    "recommended_action_id": h.recommended_action_id,
                }
                for h in hypotheses
            ],
        },
        "evidence_references": [
            {
                "source": e.source,
                "reference_key": e.reference_key,
                "observation": e.observation,
                "provenance": e.provenance,
            }
            for e in evidence
        ],
        "remediation_and_recovery": [
            {
                "id": r.id,
                "action_key": r.action_key,
                "target_service": r.target_service,
                "risk_level": r.risk_level,
                "risk_tier": r.risk_tier,
                "policy_decision": r.policy_decision,
                "status": r.status,
                "rationale": r.rationale,
                "error_message": r.error_message,
                "started_at": r.started_at.isoformat() if r.started_at else None,
                "completed_at": r.completed_at.isoformat() if r.completed_at else None,
            }
            for r in recoveries
        ],
        "approvals": [
            {
                "decision": ap.decision,
                "approver_user_id": ap.approver_user_id,
                "comment": ap.comment,
                "decided_at": ap.decided_at.isoformat(),
            }
            for ap in approvals
        ],
        "verification": {
            "status": latest_ver.status if latest_ver else incident.verification_status,
            "outcome": latest_ver.outcome if latest_ver else None,
            "health_check_passed": latest_ver.health_check_passed if latest_ver else False,
            "summary": latest_ver.summary if latest_ver else "Verification not yet completed.",
            "next_recommendation": latest_ver.next_recommendation if latest_ver else None,
            "verified_at": latest_ver.verified_at.isoformat() if latest_ver else None,
        },
    }

    lines = [
        f"# Incident Report: {incident.incident_code} — {incident.title}",
        "",
        f"_Updated at {now_iso} | Data Provenance: `{incident.provenance}` | Verification Status: `{incident.verification_status}`_",
        "",
        "## 1. Incident Summary",
        incident.description or "No additional description recorded.",
        "",
        "## 2. Incident ID",
        f"- **Code**: `{incident.incident_code}` (`{incident.id}`)",
        "",
        "## 3. Severity",
        f"- **Severity**: `{incident.severity}`",
        "",
        "## 4. Affected Services",
        f"- {', '.join(incident.affected_services or ['None recorded'])}",
        "",
        "## 5. Detection Details",
        f"- **Detection Source**: `{incident.detection_source}`",
        f"- **First Observed**: `{incident.first_observed_at.isoformat()}`",
        f"- **Acknowledged**: `{incident.acknowledged}` ({incident.acknowledged_by or 'unacknowledged'})",
        "",
        "## 6. Incident Timeline",
    ]
    if events:
        for ev in events:
            lines.append(f"- `{ev.created_at.isoformat()}` **[{ev.event_type}]** ({ev.actor}): {ev.summary}")
    else:
        lines.append("- No timeline events recorded.")

    lines.extend(["", "## 7. Relevant Metrics & Alerts"])
    if alerts:
        for a in alerts:
            lines.append(
                f"- `{a.metric_name}` observed `{a.observed_value}` (baseline `{a.baseline_value}`, threshold `{a.threshold_value}`, method `{a.detection_method}`, provenance `{a.provenance}`, status `{a.status}`)"
            )
    else:
        lines.append("- No metric alerts attached to this incident.")

    lines.extend(["", "## 8. Relevant Log Findings"])
    log_findings = [f for f in findings if f.agent_name == "log_investigator"]
    if log_findings:
        for lf in log_findings:
            lines.append(f"- **Log Investigator**: {lf.summary}")
    else:
        lines.append("- No Loki log investigation findings recorded.")

    lines.extend(["", "## 9. Trace and Dependency Findings"])
    trace_findings = [f for f in findings if f.agent_name == "trace_dependency_investigator"]
    if trace_findings:
        for tf in trace_findings:
            lines.append(f"- **Trace & Dependency Investigator**: {tf.summary}")
    else:
        lines.append("- No trace/dependency findings recorded.")

    lines.extend(["", "## 10. AI Agent Findings"])
    if findings:
        for af in findings:
            lines.append(f"- **{af.agent_name}** (`{af.provider_used or 'deterministic'}`): {af.summary}")
    else:
        lines.append("- No specialist agent findings recorded.")

    lines.extend(["", "## 11. Root-Cause Hypothesis & Assessment"])
    if latest_session and latest_session.status == "FAILED":
        lines.append(f"- **Investigation Failed**: {latest_session.error_message or 'Provider error'}")
    elif top_hyp:
        lines.append(f"- **Hypothesis** (status: `{top_hyp.status}`, suspected service: `{top_hyp.suspected_service}`): {top_hyp.hypothesis}")
    elif latest_session and latest_session.abstained:
        lines.append("- **Abstained**: Insufficient evidence to determine the root cause.")
    else:
        lines.append("- No root-cause hypothesis generated yet.")

    lines.extend(["", "## 12. Supporting Evidence"])
    if evidence:
        for e in evidence:
            lines.append(f"- [{e.source}] `{e.reference_key}` ({e.provenance}): {e.observation}")
    else:
        lines.append("- No supporting evidence references recorded.")

    lines.extend(["", "## 13. Contradictory Evidence & Confidence Limitations"])
    if top_hyp:
        lines.append(f"- **Confidence Label**: `{top_hyp.confidence_label}` | **Calibration Status**: `{top_hyp.calibration_status}`")
        if top_hyp.contradictory_evidence:
            for ce in top_hyp.contradictory_evidence:
                lines.append(f"- Contradictory: {ce}")
    else:
        lines.append("- Uncalibrated / no active hypothesis.")

    lines.extend(["", "## 14. Remediation Recommendations & Risk Classification"])
    if recoveries:
        for r in recoveries:
            lines.append(
                f"- `{r.action_key}` on `{r.target_service}` (Level {r.risk_tier} / `{r.risk_level}`, policy: `{r.policy_decision}`): {r.rationale}"
            )
    else:
        lines.append("- No remediation proposals recorded.")

    lines.extend(["", "## 15. Approval History"])
    if approvals:
        for ap in approvals:
            lines.append(f"- Decision `{ap.decision}` at `{ap.decided_at.isoformat()}` by user `{ap.approver_user_id}` (comment: {ap.comment or 'none'})")
    else:
        lines.append("- No human approval recorded.")

    lines.extend(["", "## 16. Recovery Execution Details"])
    if recoveries:
        for r in recoveries:
            err_note = f" error=`{r.error_message}`" if r.error_message else ""
            lines.append(f"- `{r.action_key}` status=`{r.status}` started=`{r.started_at}` completed=`{r.completed_at}`{err_note}")
    else:
        lines.append("- No recovery executed.")

    lines.extend(["", "## 17. Verification Results"])
    if latest_ver:
        lines.append(
            f"- **Verification Status**: `{latest_ver.status}` | **Outcome**: `{latest_ver.outcome}` | **Health Check Passed**: `{latest_ver.health_check_passed}`"
        )
        lines.append(f"- **Summary**: {latest_ver.summary}")
        if latest_ver.next_recommendation:
            lines.append(f"- **Next Recommendation**: {latest_ver.next_recommendation}")
    else:
        lines.append(f"- Verification status: `{incident.verification_status}` (not yet verified).")

    lines.extend(["", "## 18. Final Incident Status"])
    lines.append(
        f"- **Status**: `{incident.status}` | **Resolved At**: `{incident.resolved_at.isoformat() if incident.resolved_at else 'Unresolved'}`"
    )

    return "\n".join(lines), json_payload


def _render_pdf(lines: list[str], pdf_path: Path) -> None:
    doc = SimpleDocTemplate(str(pdf_path), pagesize=letter)
    styles = getSampleStyleSheet()
    story = []
    for line in lines:
        if line.startswith("# "):
            story.append(Paragraph(_esc(line[2:]), styles["Title"]))
        elif line.startswith("## "):
            story.append(Spacer(1, 8))
            story.append(Paragraph(_esc(line[3:]), styles["Heading2"]))
        elif line.strip():
            story.append(Paragraph(_esc(line), styles["BodyText"]))
        else:
            story.append(Spacer(1, 4))
    doc.build(story)


async def upsert_incident_report(
    db: AsyncSession,
    *,
    incident: Incident,
    report_format: str = "markdown",
    trigger_event: str = "manual",
    generated_by: str | None = None,
) -> GeneratedReport:
    """Create or idempotently refresh the latest report for an incident and format."""
    settings = get_settings()
    md_content, json_payload = await build_report_payload(db, incident)

    out_dir = Path(settings.REPORTS_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    file_path: str | None = None

    if report_format == "pdf":
        pdf_path = out_dir / f"{incident.incident_code}_latest.pdf"
        _render_pdf(md_content.splitlines(), pdf_path)
        file_path = str(pdf_path)
    elif report_format == "json":
        import json as _json

        json_path = out_dir / f"{incident.incident_code}_latest.json"
        json_path.write_text(_json.dumps(json_payload, indent=2), encoding="utf-8")
        file_path = str(json_path)
    else:
        md_path = out_dir / f"{incident.incident_code}_latest.md"
        md_path.write_text(md_content, encoding="utf-8")
        file_path = str(md_path)

    existing = (
        await db.execute(
            select(GeneratedReport)
            .where(
                GeneratedReport.incident_id == incident.id,
                GeneratedReport.report_format == report_format,
            )
            .order_by(desc(GeneratedReport.updated_at))
            .limit(1)
        )
    ).scalar_one_or_none()

    if existing:
        existing.markdown_content = md_content
        existing.json_content = json_payload
        existing.file_path = file_path
        existing.version = (existing.version or 1) + 1
        existing.last_trigger_event = trigger_event
        existing.updated_at = datetime.now(timezone.utc)
        await db.flush()
        return existing

    report = GeneratedReport(
        workspace_id=incident.workspace_id,
        incident_id=incident.id,
        title=f"Incident Report {incident.incident_code}",
        report_format=report_format,
        markdown_content=md_content,
        json_content=json_payload,
        file_path=file_path,
        generated_by=generated_by,
        version=1,
        last_trigger_event=trigger_event,
    )
    db.add(report)
    await db.flush()
    return report


async def refresh_all_incident_reports(
    db: AsyncSession,
    *,
    incident: Incident,
    trigger_event: str,
    generated_by: str | None = None,
) -> None:
    """Automatically refresh markdown & PDF reports on lifecycle changes without failing the caller."""
    try:
        await upsert_incident_report(
            db,
            incident=incident,
            report_format="markdown",
            trigger_event=trigger_event,
            generated_by=generated_by,
        )
        await upsert_incident_report(
            db,
            incident=incident,
            report_format="pdf",
            trigger_event=trigger_event,
            generated_by=generated_by,
        )
    except Exception:
        pass
