"""Operational dashboard, metrics timeseries, recent activity, and evaluation metrics."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_active_workspace
from app.core.config import get_settings
from app.database.session import get_db
from app.memory.service import MemoryService
from app.models.core import AuditLog, Workspace
from app.models.incidents import Incident, InvestigationSession
from app.models.recovery import RecoveryExecution, VerificationResult
from app.models.telemetry import Alert, Service
from app.monitoring.collector import (
    check_services_health,
    fetch_live_metrics_snapshot,
    fetch_timeseries,
    refresh_telemetry_sources_status,
)

router = APIRouter(prefix="/api/dashboard", tags=["Dashboard"])


@router.get("/summary")
async def dashboard_summary(
    refresh_health: bool = Query(default=False),
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    if refresh_health:
        await refresh_telemetry_sources_status(db, workspace.id)
        await check_services_health(db, workspace.id)

    services = list((await db.execute(select(Service).where(Service.workspace_id == workspace.id))).scalars().all())
    healthy_count = sum(1 for s in services if s.status == "healthy")
    down_count = sum(1 for s in services if s.status == "down")
    degraded_count = sum(1 for s in services if s.status == "degraded")
    availability_pct = round((healthy_count / len(services)) * 100.0, 2) if services else None

    incidents = list((await db.execute(select(Incident).where(Incident.workspace_id == workspace.id))).scalars().all())
    active_incidents = [i for i in incidents if i.status != "resolved"]
    resolved_incidents = [i for i in incidents if i.status == "resolved"]

    firing_alerts = list(
        (
            await db.execute(
                select(Alert).where(Alert.workspace_id == workspace.id, Alert.status == "firing")
            )
        ).scalars().all()
    )
    critical_alerts = [a for a in firing_alerts if a.severity == "critical"]

    live_snapshot = await fetch_live_metrics_snapshot(db, workspace.id)
    mem_status = await MemoryService().get_status(db, workspace)
    settings = get_settings()

    latest_inv = (
        await db.execute(
            select(InvestigationSession)
            .where(InvestigationSession.workspace_id == workspace.id)
            .order_by(desc(InvestigationSession.created_at))
            .limit(1)
        )
    ).scalar_one_or_none()
    latest_rec = (
        await db.execute(
            select(RecoveryExecution)
            .where(RecoveryExecution.workspace_id == workspace.id)
            .order_by(desc(RecoveryExecution.created_at))
            .limit(1)
        )
    ).scalar_one_or_none()

    overall_health = "unknown"
    if services:
        if down_count > 0 or len(critical_alerts) > 0:
            overall_health = "critical"
        elif degraded_count > 0 or len(active_incidents) > 0:
            overall_health = "degraded"
        elif healthy_count == len(services):
            overall_health = "healthy"

    return {
        "workspace": {"id": workspace.id, "slug": workspace.slug, "name": workspace.name},
        "overall_health": overall_health,
        "monitored_services": len(services),
        "healthy_services": healthy_count,
        "service_availability_pct": availability_pct,
        "active_incidents": len(active_incidents),
        "resolved_incidents": len(resolved_incidents),
        "firing_alerts": len(firing_alerts),
        "critical_alerts": len(critical_alerts),
        "telemetry": live_snapshot,
        "ai_investigation_status": latest_inv.status if latest_inv else "idle",
        "recovery_status": latest_rec.status if latest_rec else "idle",
        "memory_status": mem_status["status"],
        "llm_provider_status": settings.safe_provider_summary(),
    }


@router.get("/metrics")
async def dashboard_metrics(
    minutes: int = Query(default=30, ge=5, le=360),
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    return await fetch_timeseries(minutes=minutes, db=db, workspace_id=workspace.id)


@router.get("/activity")
async def dashboard_activity(
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    incidents = list(
        (
            await db.execute(
                select(Incident)
                .where(Incident.workspace_id == workspace.id)
                .order_by(desc(Incident.updated_at))
                .limit(10)
            )
        ).scalars().all()
    )
    audits = list(
        (
            await db.execute(
                select(AuditLog)
                .where(AuditLog.workspace_id == workspace.id)
                .order_by(desc(AuditLog.created_at))
                .limit(15)
            )
        ).scalars().all()
    )
    return {
        "recent_incidents": [
            {
                "id": i.id,
                "incident_code": i.incident_code,
                "title": i.title,
                "severity": i.severity,
                "status": i.status,
                "provenance": i.provenance,
                "updated_at": i.updated_at.isoformat(),
            }
            for i in incidents
        ],
        "recent_audit_events": [
            {
                "id": a.id,
                "action": a.action,
                "resource_type": a.resource_type,
                "outcome": a.outcome,
                "created_at": a.created_at.isoformat(),
            }
            for a in audits
        ],
    }


@router.get("/evaluation")
async def dashboard_evaluation(
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    """Return real measurable evaluation statistics from PostgreSQL records."""
    sessions = list(
        (
            await db.execute(
                select(InvestigationSession).where(InvestigationSession.workspace_id == workspace.id)
            )
        ).scalars().all()
    )
    recoveries = list(
        (
            await db.execute(
                select(RecoveryExecution).where(RecoveryExecution.workspace_id == workspace.id)
            )
        ).scalars().all()
    )
    verifications = list(
        (
            await db.execute(
                select(VerificationResult)
                .join(Incident, VerificationResult.incident_id == Incident.id)
                .where(Incident.workspace_id == workspace.id)
            )
        ).scalars().all()
    )
    resolved_incidents = list(
        (
            await db.execute(
                select(Incident).where(
                    Incident.workspace_id == workspace.id,
                    Incident.resolved_at.is_not(None),
                )
            )
        ).scalars().all()
    )

    avg_inv_ms = (
        round(sum(s.duration_ms for s in sessions if s.duration_ms is not None) / len(sessions), 1)
        if any(s.duration_ms is not None for s in sessions)
        else None
    )
    executed_rec = [r for r in recoveries if r.status in ("executed", "failed")]
    rec_success_rate = (
        round((sum(1 for r in executed_rec if r.status == "executed") / len(executed_rec)) * 100.0, 2)
        if executed_rec
        else None
    )
    ver_success_rate = (
        round((sum(1 for v in verifications if v.outcome == "successful") / len(verifications)) * 100.0, 2)
        if verifications
        else None
    )
    mttr_seconds = (
        round(
            sum((i.resolved_at - i.first_observed_at).total_seconds() for i in resolved_incidents if i.resolved_at)
            / len(resolved_incidents),
            1,
        )
        if resolved_incidents
        else None
    )

    return {
        "total_investigations": len(sessions),
        "avg_investigation_duration_ms": avg_inv_ms,
        "recovery_success_rate_pct": rec_success_rate,
        "verification_success_rate_pct": ver_success_rate,
        "mean_time_to_recovery_seconds": mttr_seconds,
        "root_cause_accuracy_note": "Uncalibrated: requires a labeled benchmark incident dataset to compute ground-truth accuracy.",
    }
