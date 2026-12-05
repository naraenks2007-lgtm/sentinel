"""Professional Incident Report Generator (Markdown + ReportLab PDF)."""

import os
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


async def generate_incident_report(
    db: AsyncSession,
    *,
    incident: Incident,
    report_format: str = "markdown",
    generated_by: str | None = None,
) -> GeneratedReport:
    """Compile all grounded database records into a 20-section Markdown/PDF incident report."""
    settings = get_settings()

    events = list(
        (await db.execute(select(IncidentEvent).where(IncidentEvent.incident_id == incident.id).order_by(IncidentEvent.created_at.asc()))).scalars().all()
    )
    alerts = list(
        (await db.execute(select(Alert).where(Alert.incident_id == incident.id).order_by(Alert.detected_at.asc()))).scalars().all()
    )
    sessions = list(
        (await db.execute(select(InvestigationSession).where(InvestigationSession.incident_id == incident.id).order_by(desc(InvestigationSession.created_at)))).scalars().all()
    )
    latest_session = sessions[0] if sessions else None
    findings = list(
        (await db.execute(select(AgentFinding).where(AgentFinding.incident_id == incident.id))).scalars().all()
    )
    hypotheses = list(
        (await db.execute(select(RootCauseHypothesis).where(RootCauseHypothesis.incident_id == incident.id).order_by(RootCauseHypothesis.rank.asc()))).scalars().all()
    )
    evidence = list(
        (await db.execute(select(EvidenceReference).where(EvidenceReference.incident_id == incident.id))).scalars().all()
    )
    recoveries = list(
        (await db.execute(select(RecoveryExecution).where(RecoveryExecution.incident_id == incident.id).order_by(RecoveryExecution.created_at.asc()))).scalars().all()
    )
    approvals = list(
        (await db.execute(select(ApprovalRecord).where(ApprovalRecord.incident_id == incident.id).order_by(ApprovalRecord.decided_at.asc()))).scalars().all()
    )
    verifications = list(
        (await db.execute(select(VerificationResult).where(VerificationResult.incident_id == incident.id).order_by(desc(VerificationResult.verified_at)))).scalars().all()
    )

    top_hyp = hypotheses[0] if hypotheses else None
    latest_ver = verifications[0] if verifications else None

    lines = [
        f"# Incident Report: {incident.incident_code} — {incident.title}",
        "",
        f"_Generated at {datetime.now(timezone.utc).isoformat()} | Data Provenance: `{incident.provenance}`_",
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
                f"- `{a.metric_name}` observed `{a.observed_value}` (baseline `{a.baseline_value}`, threshold `{a.threshold_value}`, method `{a.detection_method}`, provenance `{a.provenance}`)"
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

    lines.extend(["", "## 10. Root-Cause Hypothesis"])
    if top_hyp:
        lines.append(f"- **Hypothesis** (status: `{top_hyp.status}`, suspected service: `{top_hyp.suspected_service}`): {top_hyp.hypothesis}")
    elif latest_session and latest_session.abstained:
        lines.append("- **Abstained**: Insufficient evidence to determine the root cause.")
    else:
        lines.append("- No root-cause hypothesis generated yet.")

    lines.extend(["", "## 11. Supporting Evidence"])
    if evidence:
        for e in evidence:
            lines.append(f"- [{e.source}] `{e.reference_key}` ({e.provenance}): {e.observation}")
    else:
        lines.append("- No supporting evidence references recorded.")

    lines.extend(["", "## 12. Contradictory Evidence"])
    if top_hyp and top_hyp.contradictory_evidence:
        for ce in top_hyp.contradictory_evidence:
            lines.append(f"- {ce}")
    else:
        lines.append("- None recorded.")

    lines.extend(["", "## 13. Confidence and Calibration Status"])
    if top_hyp:
        lines.append(f"- **Confidence Label**: `{top_hyp.confidence_label}` | **Calibration Status**: `{top_hyp.calibration_status}`")
    else:
        lines.append("- Not applicable (no hypothesis).")

    lines.extend(["", "## 14. Remediation Options"])
    if recoveries:
        for r in recoveries:
            lines.append(f"- `{r.action_key}` on `{r.target_service}` (risk `{r.risk_level}`): {r.rationale}")
    else:
        lines.append("- No remediation proposals recorded.")

    lines.extend(["", "## 15. Approved Recovery Action"])
    if approvals:
        for ap in approvals:
            lines.append(f"- Decision `{ap.decision}` at `{ap.decided_at.isoformat()}` by user `{ap.approver_user_id}` (comment: {ap.comment or 'none'})")
    else:
        lines.append("- No human approval recorded.")

    lines.extend(["", "## 16. Recovery Execution Details"])
    if recoveries:
        for r in recoveries:
            lines.append(f"- `{r.action_key}` status=`{r.status}` started=`{r.started_at}` completed=`{r.completed_at}`")
    else:
        lines.append("- No recovery executed.")

    lines.extend(["", "## 17. Verification Results"])
    if latest_ver:
        lines.append(f"- **Outcome**: `{latest_ver.outcome}` | **Health Check Passed**: `{latest_ver.health_check_passed}`")
        lines.append(f"- **Summary**: {latest_ver.summary}")
    else:
        lines.append("- Verification has not been executed yet.")

    lines.extend(["", "## 18. Final Incident Status"])
    lines.append(f"- **Status**: `{incident.status}` | **Resolved At**: `{incident.resolved_at.isoformat() if incident.resolved_at else 'Unresolved'}`")

    lines.extend([
        "",
        "## 19. Lessons Learned",
        "- Validate dependency health and threshold alerts before executing automated remediation.",
        "",
        "## 20. Preventive Recommendations",
        "- Maintain active Prometheus/Loki/OTel coverage and verify recovery with automated post-action health checks.",
    ])

    md_content = "\n".join(lines)
    report_title = f"Incident Report {incident.incident_code}"
    file_path: str | None = None

    out_dir = Path(settings.REPORTS_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    ts_slug = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")

    if report_format == "pdf":
        pdf_path = out_dir / f"{incident.incident_code}_{ts_slug}.pdf"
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
        file_path = str(pdf_path)
    else:
        md_path = out_dir / f"{incident.incident_code}_{ts_slug}.md"
        md_path.write_text(md_content, encoding="utf-8")
        file_path = str(md_path)

    report = GeneratedReport(
        workspace_id=incident.workspace_id,
        incident_id=incident.id,
        title=report_title,
        report_format=report_format,
        markdown_content=md_content,
        file_path=file_path,
        generated_by=generated_by,
    )
    db.add(report)
    await db.flush()
    return report
