"""Incident lifecycle, timeline, multi-agent investigation, backtracking, and verification endpoints."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_active_workspace
from app.core.security import require_role
from app.database.session import get_db
from app.investigation.dependency_graph import backtrack_incident_dependencies
from app.investigation.orchestrator import run_multi_agent_investigation
from app.models.core import User, Workspace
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
from app.schemas.recovery import VerificationResultResponse
from app.verification.engine import verify_incident_recovery

router = APIRouter(prefix="/api/incidents", tags=["Incidents & Investigation"])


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

    return {
        "incident": IncidentResponse.model_validate(incident),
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
                "status": r.status,
                "rationale": r.rationale,
                "expected_impact": r.expected_impact,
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
