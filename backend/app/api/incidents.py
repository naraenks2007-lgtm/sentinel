"""Incident lifecycle, timeline, multi-agent investigation, backtracking, and verification endpoints."""

from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_active_workspace
from app.core.config import get_settings
from app.core.security import require_role
from app.database.session import get_db
from app.investigation.dependency_graph import backtrack_incident_dependencies
from app.investigation.orchestrator import ai_recover_incident, run_multi_agent_investigation
from app.models.core import AuditLog, User, Workspace
from app.models.incidents import (
    AgentFinding,
    EvidenceReference,
    Incident,
    IncidentEvent,
    InvestigationSession,
    RootCauseHypothesis,
)
from app.models.recovery import RecoveryExecution, VerificationResult
from app.models.telemetry import Alert, Service
from app.schemas.incidents import (
    IncidentCreateRequest,
    IncidentEventResponse,
    IncidentResponse,
    IncidentUpdateRequest,
)
from app.schemas.recovery import (
    AutoSolveToggleRequest,
    RecoverIncidentRequest,
    VerificationResultResponse,
)
from app.verification.engine import verify_incident_recovery

router = APIRouter(prefix="/api/incidents", tags=["Incidents & Investigation"])


@router.get("/auto-solve")
async def get_auto_solve_setting(workspace: Workspace = Depends(get_active_workspace)):
    settings = get_settings()
    enabled = (
        workspace.auto_solve_enabled
        if workspace.auto_solve_enabled is not None
        else settings.AUTO_HEAL_ON_INCIDENT
    )
    return {"enabled": enabled}


@router.put("/auto-solve")
async def set_auto_solve_setting(
    payload: AutoSolveToggleRequest,
    workspace: Workspace = Depends(get_active_workspace),
    user: User = Depends(require_role("operator")),
    db: AsyncSession = Depends(get_db),
):
    workspace.auto_solve_enabled = payload.enabled
    db.add(
        AuditLog(
            workspace_id=workspace.id,
            actor_id=user.id,
            actor_type="user",
            action="incidents.auto_solve_toggle",
            resource_type="workspace",
            resource_id=workspace.id,
            outcome="success",
            details={"enabled": payload.enabled},
        )
    )
    await db.flush()
    return {"enabled": workspace.auto_solve_enabled}


@router.get("", response_model=list[IncidentResponse])
async def list_incidents(
    status: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Incident).where(Incident.workspace_id == workspace.id)
    if status:
        stmt = stmt.where(Incident.status == status)
    if severity:
        stmt = stmt.where(Incident.severity == severity)
    stmt = stmt.order_by(desc(Incident.first_observed_at))
    res = await db.execute(stmt)
    return [IncidentResponse.model_validate(i) for i in res.scalars().all()]


@router.post("", response_model=IncidentResponse, status_code=201)
async def create_incident(
    payload: IncidentCreateRequest,
    workspace: Workspace = Depends(get_active_workspace),
    user: User = Depends(require_role("operator")),
    db: AsyncSession = Depends(get_db),
):
    primary_id = None
    if payload.primary_service_slug:
        svc_res = await db.execute(
            select(Service).where(
                Service.workspace_id == workspace.id,
                Service.slug == payload.primary_service_slug,
            )
        )
        svc = svc_res.scalar_one_or_none()
        if svc:
            primary_id = svc.id

    res = await db.execute(select(Incident.incident_code).order_by(desc(Incident.created_at)).limit(50))
    codes = [c for c in res.scalars().all() if c.startswith("INC-")]
    max_num = max([int(c.split("-")[1]) for c in codes if c.split("-")[1].isdigit()] or [0])
    code = f"INC-{max_num + 1:03d}"

    incident = Incident(
        incident_code=code,
        workspace_id=workspace.id,
        primary_service_id=primary_id,
        title=payload.title,
        description=payload.description,
        severity=payload.severity,
        status="detected",
        affected_services=payload.affected_services or ([payload.primary_service_slug] if payload.primary_service_slug else []),
        provenance=payload.provenance,
        detection_source="manual_operator",
        first_observed_at=datetime.now(timezone.utc),
    )
    db.add(incident)
    await db.flush()
    db.add(
        IncidentEvent(
            incident_id=incident.id,
            event_type="incident_created",
            actor=user.email,
            summary=f"Incident {code} created manually: {payload.title}",
            details={"severity": payload.severity},
        )
    )
    await db.flush()
    return IncidentResponse.model_validate(incident)


@router.get("/{incident_id}")
async def get_incident_detail(
    incident_id: str,
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(Incident).where(Incident.id == incident_id, Incident.workspace_id == workspace.id)
    )
    incident = res.scalar_one_or_none()
    if not incident:
        raise HTTPException(status_code=404, detail="Incident not found")

    alerts = list((await db.execute(select(Alert).where(Alert.incident_id == incident.id))).scalars().all())
    findings = list((await db.execute(select(AgentFinding).where(AgentFinding.incident_id == incident.id))).scalars().all())
    hypotheses = list((await db.execute(select(RootCauseHypothesis).where(RootCauseHypothesis.incident_id == incident.id).order_by(RootCauseHypothesis.rank))).scalars().all())
    evidence = list((await db.execute(select(EvidenceReference).where(EvidenceReference.incident_id == incident.id))).scalars().all())
    recoveries = list((await db.execute(select(RecoveryExecution).where(RecoveryExecution.incident_id == incident.id).order_by(desc(RecoveryExecution.created_at)))).scalars().all())
    verifications = list((await db.execute(select(VerificationResult).where(VerificationResult.incident_id == incident.id).order_by(desc(VerificationResult.verified_at)))).scalars().all())
    latest_session = (
        await db.execute(
            select(InvestigationSession)
            .where(InvestigationSession.incident_id == incident.id)
            .order_by(desc(InvestigationSession.created_at))
            .limit(1)
        )
    ).scalar_one_or_none()

    return {
        "incident": IncidentResponse.model_validate(incident),
        "latest_investigation": (
            {
                "id": latest_session.id,
                "status": latest_session.status,
                "abstained": latest_session.abstained,
                "provider_used": latest_session.provider_used,
                "model_used": latest_session.model_used,
                "error_message": latest_session.error_message,
                "missing_evidence": latest_session.missing_evidence,
                "coordinator_summary": latest_session.coordinator_summary,
                "duration_ms": latest_session.duration_ms,
                "started_at": latest_session.started_at.isoformat() if latest_session.started_at else None,
                "completed_at": latest_session.completed_at.isoformat() if latest_session.completed_at else None,
            }
            if latest_session
            else None
        ),
        "alerts": [
            {
                "id": a.id,
                "metric_name": a.metric_name,
                "observed_value": a.observed_value,
                "baseline_value": a.baseline_value,
                "threshold_value": a.threshold_value,
                "severity": a.severity,
                "detection_method": a.detection_method,
                "source": a.source,
                "provenance": a.provenance,
                "status": a.status,
                "acknowledged": a.acknowledged,
                "acknowledged_by": a.acknowledged_by,
                "message": a.message,
                "detected_at": a.detected_at.isoformat(),
            }
            for a in alerts
        ],
        "agent_findings": [
            {
                "id": f.id,
                "agent_name": f.agent_name,
                "summary": f.summary,
                "findings": f.findings,
                "possible_explanations": f.possible_explanations,
                "missing_evidence": f.missing_evidence,
                "provider_used": f.provider_used,
                "model_used": f.model_used,
                "tokens_used": f.tokens_used,
                "latency_ms": f.latency_ms,
            }
            for f in findings
        ],
        "hypotheses": [
            {
                "id": h.id,
                "rank": h.rank,
                "hypothesis": h.hypothesis,
                "suspected_service": h.suspected_service,
                "confidence_label": h.confidence_label,
                "calibration_status": h.calibration_status,
                "status": h.status,
                "supporting_evidence": h.supporting_evidence,
                "contradictory_evidence": h.contradictory_evidence,
                "unverified_assumptions": h.unverified_assumptions,
                "recommended_action_id": h.recommended_action_id,
            }
            for h in hypotheses
        ],
        "evidence": [
            {
                "id": e.id,
                "source": e.source,
                "reference_key": e.reference_key,
                "observation": e.observation,
                "provenance": e.provenance,
                "verified_by_backend": e.verified_by_backend,
            }
            for e in evidence
        ],
        "recoveries": [
            {
                "id": r.id,
                "action_key": r.action_key,
                "target_service": r.target_service,
                "risk_level": r.risk_level,
                "risk_tier": r.risk_tier,
                "policy_decision": r.policy_decision,
                "supporting_evidence": r.supporting_evidence,
                "status": r.status,
                "rationale": r.rationale,
                "error_message": r.error_message,
                "created_at": r.created_at.isoformat(),
            }
            for r in recoveries
        ],
        "verifications": [VerificationResultResponse.model_validate(v) for v in verifications],
    }


@router.patch("/{incident_id}", response_model=IncidentResponse)
async def update_incident(
    incident_id: str,
    payload: IncidentUpdateRequest,
    workspace: Workspace = Depends(get_active_workspace),
    user: User = Depends(require_role("operator")),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(Incident).where(Incident.id == incident_id, Incident.workspace_id == workspace.id)
    )
    incident = res.scalar_one_or_none()
    if not incident:
        raise HTTPException(status_code=404, detail="Incident not found")

    if payload.title is not None:
        incident.title = payload.title
    if payload.description is not None:
        incident.description = payload.description
    if payload.severity is not None:
        incident.severity = payload.severity
    if payload.status is not None:
        if payload.status == "resolved":
            ver = (
                await db.execute(
                    select(VerificationResult).where(
                        VerificationResult.incident_id == incident.id,
                        VerificationResult.outcome == "successful",
                    )
                )
            ).scalar_one_or_none()
            if not ver:
                raise HTTPException(
                    status_code=409,
                    detail="Cannot mark incident resolved without a passing VerificationResult.",
                )
        incident.status = payload.status

    db.add(
        IncidentEvent(
            incident_id=incident.id,
            event_type="incident_updated",
            actor=user.email,
            summary=f"Incident updated (status={incident.status}, severity={incident.severity}).",
            details=payload.model_dump(exclude_none=True),
        )
    )
    await db.flush()
    return IncidentResponse.model_validate(incident)


@router.get("/{incident_id}/timeline", response_model=list[IncidentEventResponse])
async def get_incident_timeline(
    incident_id: str,
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    inc = (
        await db.execute(select(Incident).where(Incident.id == incident_id, Incident.workspace_id == workspace.id))
    ).scalar_one_or_none()
    if not inc:
        raise HTTPException(status_code=404, detail="Incident not found")
    res = await db.execute(
        select(IncidentEvent).where(IncidentEvent.incident_id == incident_id).order_by(IncidentEvent.created_at.asc())
    )
    return [IncidentEventResponse.model_validate(e) for e in res.scalars().all()]


@router.post("/{incident_id}/investigate")
async def investigate_incident(
    incident_id: str,
    workspace: Workspace = Depends(get_active_workspace),
    user: User = Depends(require_role("operator")),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(Incident).where(Incident.id == incident_id, Incident.workspace_id == workspace.id)
    )
    incident = res.scalar_one_or_none()
    if not incident:
        raise HTTPException(status_code=404, detail="Incident not found")
    return await run_multi_agent_investigation(db, workspace, incident, triggered_by=user.email)


@router.post("/{incident_id}/recover")
async def recover_incident_with_ai(
    incident_id: str,
    payload: RecoverIncidentRequest | None = Body(default=None),
    workspace: Workspace = Depends(get_active_workspace),
    user: User = Depends(require_role("operator")),
    db: AsyncSession = Depends(get_db),
):
    """Run AI diagnosis, execute allowlisted recovery, and verify service health in one action."""
    res = await db.execute(
        select(Incident).where(Incident.id == incident_id, Incident.workspace_id == workspace.id)
    )
    incident = res.scalar_one_or_none()
    if not incident:
        raise HTTPException(status_code=404, detail="Incident not found")
    return await ai_recover_incident(
        db,
        workspace=workspace,
        incident=incident,
        user=user,
        auto_triggered=False,
        developer_password=payload.developer_password if payload else None,
        developer_concern_acknowledged=payload.developer_concern_acknowledged if payload else False,
    )


@router.get("/{incident_id}/findings")
async def get_incident_findings(
    incident_id: str,
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    inc = (
        await db.execute(select(Incident).where(Incident.id == incident_id, Incident.workspace_id == workspace.id))
    ).scalar_one_or_none()
    if not inc:
        raise HTTPException(status_code=404, detail="Incident not found")
    res = await db.execute(select(AgentFinding).where(AgentFinding.incident_id == incident_id))
    return [
        {
            "id": f.id,
            "agent_name": f.agent_name,
            "summary": f.summary,
            "findings": f.findings,
            "possible_explanations": f.possible_explanations,
            "missing_evidence": f.missing_evidence,
            "provider_used": f.provider_used,
            "model_used": f.model_used,
            "tokens_used": f.tokens_used,
            "latency_ms": f.latency_ms,
        }
        for f in res.scalars().all()
    ]


@router.get("/{incident_id}/hypotheses")
async def get_incident_hypotheses(
    incident_id: str,
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    inc = (
        await db.execute(select(Incident).where(Incident.id == incident_id, Incident.workspace_id == workspace.id))
    ).scalar_one_or_none()
    if not inc:
        raise HTTPException(status_code=404, detail="Incident not found")
    res = await db.execute(
        select(RootCauseHypothesis)
        .where(RootCauseHypothesis.incident_id == incident_id)
        .order_by(RootCauseHypothesis.rank)
    )
    return [
        {
            "id": h.id,
            "rank": h.rank,
            "hypothesis": h.hypothesis,
            "suspected_service": h.suspected_service,
            "confidence_label": h.confidence_label,
            "calibration_status": h.calibration_status,
            "supporting_evidence": h.supporting_evidence,
            "contradictory_evidence": h.contradictory_evidence,
            "unverified_assumptions": h.unverified_assumptions,
            "recommended_action_id": h.recommended_action_id,
        }
        for h in res.scalars().all()
    ]


@router.get("/{incident_id}/backtrack")
async def get_incident_backtracking(
    incident_id: str,
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    inc = (
        await db.execute(select(Incident).where(Incident.id == incident_id, Incident.workspace_id == workspace.id))
    ).scalar_one_or_none()
    if not inc:
        raise HTTPException(status_code=404, detail="Incident not found")
    return await backtrack_incident_dependencies(db, workspace.id, inc)


@router.post("/{incident_id}/verify", response_model=VerificationResultResponse)
async def run_verification(
    incident_id: str,
    recovery_execution_id: str | None = Query(default=None),
    workspace: Workspace = Depends(get_active_workspace),
    _user: User = Depends(require_role("operator")),
    db: AsyncSession = Depends(get_db),
):
    inc = (
        await db.execute(select(Incident).where(Incident.id == incident_id, Incident.workspace_id == workspace.id))
    ).scalar_one_or_none()
    if not inc:
        raise HTTPException(status_code=404, detail="Incident not found")
    res = await verify_incident_recovery(
        db,
        workspace=workspace,
        incident=inc,
        recovery_execution_id=recovery_execution_id,
    )
    return VerificationResultResponse.model_validate(res)


@router.get("/{incident_id}/verification", response_model=list[VerificationResultResponse])
async def list_verifications(
    incident_id: str,
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    inc = (
        await db.execute(select(Incident).where(Incident.id == incident_id, Incident.workspace_id == workspace.id))
    ).scalar_one_or_none()
    if not inc:
        raise HTTPException(status_code=404, detail="Incident not found")
    res = await db.execute(
        select(VerificationResult)
        .where(VerificationResult.incident_id == incident_id)
        .order_by(desc(VerificationResult.verified_at))
    )
    return [VerificationResultResponse.model_validate(v) for v in res.scalars().all()]


@router.post("/{incident_id}/acknowledge", response_model=IncidentResponse)
async def acknowledge_incident(
    incident_id: str,
    workspace: Workspace = Depends(get_active_workspace),
    user: User = Depends(require_role("operator")),
    db: AsyncSession = Depends(get_db),
):
    inc = (
        await db.execute(select(Incident).where(Incident.id == incident_id, Incident.workspace_id == workspace.id))
    ).scalar_one_or_none()
    if not inc:
        raise HTTPException(status_code=404, detail="Incident not found")
    now = datetime.now(timezone.utc)
    inc.acknowledged = True
    inc.acknowledged_by = user.email
    inc.acknowledged_at = now
    alerts = (await db.execute(select(Alert).where(Alert.incident_id == inc.id))).scalars().all()
    for a in alerts:
        a.acknowledged = True
        a.acknowledged_by = user.email
        a.acknowledged_at = now
    db.add(
        IncidentEvent(
            incident_id=inc.id,
            event_type="incident_acknowledged",
            actor=user.email,
            summary=f"Incident and firing alerts acknowledged by {user.email}.",
            details={},
        )
    )
    await db.flush()
    return IncidentResponse.model_validate(inc)


@router.post("/{incident_id}/reopen", response_model=IncidentResponse)
async def reopen_incident(
    incident_id: str,
    workspace: Workspace = Depends(get_active_workspace),
    user: User = Depends(require_role("operator")),
    db: AsyncSession = Depends(get_db),
):
    inc = (
        await db.execute(select(Incident).where(Incident.id == incident_id, Incident.workspace_id == workspace.id))
    ).scalar_one_or_none()
    if not inc:
        raise HTTPException(status_code=404, detail="Incident not found")
    inc.status = "reopened"
    inc.resolved_at = None
    inc.verification_status = "NOT_STARTED"
    db.add(
        IncidentEvent(
            incident_id=inc.id,
            event_type="incident_reopened",
            actor=user.email,
            summary=f"Incident reopened by {user.email}.",
            details={},
        )
    )
    await db.flush()
    return IncidentResponse.model_validate(inc)


@router.post("/{incident_id}/escalate", response_model=IncidentResponse)
async def escalate_incident(
    incident_id: str,
    workspace: Workspace = Depends(get_active_workspace),
    user: User = Depends(require_role("operator")),
    db: AsyncSession = Depends(get_db),
):
    from app.reports.generator import refresh_all_incident_reports

    inc = (
        await db.execute(select(Incident).where(Incident.id == incident_id, Incident.workspace_id == workspace.id))
    ).scalar_one_or_none()
    if not inc:
        raise HTTPException(status_code=404, detail="Incident not found")
    inc.status = "escalated"
    db.add(
        IncidentEvent(
            incident_id=inc.id,
            event_type="incident_escalated",
            actor=user.email,
            summary=f"Incident escalated by {user.email}.",
            details={},
        )
    )
    await db.flush()
    await refresh_all_incident_reports(db, incident=inc, trigger_event="incident_escalated", generated_by=user.id)
    return IncidentResponse.model_validate(inc)
