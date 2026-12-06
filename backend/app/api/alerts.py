"""Alert ingestion (Prometheus Alertmanager webhook + direct ingest), listing, and acknowledgement endpoints."""

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_active_workspace
from app.core.security import require_role
from app.database.seed import DEFAULT_WORKSPACE_SLUG
from app.database.session import get_db
from app.detection.anomaly_engine import process_alertmanager_webhook
from app.models.core import User, Workspace
from app.models.incidents import Incident
from app.models.telemetry import Alert, Service

router = APIRouter(tags=["Alerts & Notifications"])


@router.post("/api/alerts/webhook")
async def alertmanager_webhook(payload: dict[str, Any], db: AsyncSession = Depends(get_db)):
    """Receive Alertmanager webhook alerts and route them into Sentinel incidents."""
    ws = (await db.execute(select(Workspace).where(Workspace.slug == DEFAULT_WORKSPACE_SLUG))).scalar_one_or_none()
    if not ws:
        ws = (await db.execute(select(Workspace).limit(1))).scalar_one_or_none()
    if not ws:
        raise HTTPException(status_code=404, detail="No active workspace configured")
    return await process_alertmanager_webhook(db, ws.id, payload)


@router.post("/api/alerts/ingest")
async def ingest_alerts(
    payload: dict[str, Any],
    workspace: Workspace = Depends(get_active_workspace),
    _user: User = Depends(require_role("operator")),
    db: AsyncSession = Depends(get_db),
):
    """Authenticated alert ingestion endpoint for workspace-scoped alert payloads."""
    return await process_alertmanager_webhook(db, workspace.id, payload)


@router.get("/api/alerts")
async def list_alerts(
    status: str | None = None,
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(Alert).where(Alert.workspace_id == workspace.id)
    if status:
        stmt = stmt.where(Alert.status == status)
    res = await db.execute(stmt.order_by(desc(Alert.detected_at)).limit(50))
    return [
        {
            "id": a.id,
            "incident_id": a.incident_id,
            "metric_name": a.metric_name,
            "observed_value": a.observed_value,
            "threshold_value": a.threshold_value,
            "severity": a.severity,
            "source": a.source,
            "provenance": a.provenance,
            "status": a.status,
            "acknowledged": a.acknowledged,
            "acknowledged_by": a.acknowledged_by,
            "message": a.message,
            "detected_at": a.detected_at.isoformat(),
        }
        for a in res.scalars().all()
    ]


@router.post("/api/alerts/{alert_id}/acknowledge")
async def acknowledge_alert(
    alert_id: str,
    workspace: Workspace = Depends(get_active_workspace),
    user: User = Depends(require_role("operator")),
    db: AsyncSession = Depends(get_db),
):
    alert = (
        await db.execute(select(Alert).where(Alert.id == alert_id, Alert.workspace_id == workspace.id))
    ).scalar_one_or_none()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")
    alert.acknowledged = True
    alert.acknowledged_by = user.email
    alert.acknowledged_at = datetime.now(timezone.utc)
    await db.flush()
    return {"id": alert.id, "acknowledged": True, "acknowledged_by": alert.acknowledged_by}


@router.get("/api/notifications")
async def list_notifications(
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    """Return active error notifications from unresolved incidents, firing alerts, and down services."""
    incidents = (
        await db.execute(
            select(Incident)
            .where(Incident.workspace_id == workspace.id, Incident.status != "resolved")
            .order_by(desc(Incident.first_observed_at))
            .limit(15)
        )
    ).scalars().all()

    down_services = (
        await db.execute(
            select(Service).where(
                Service.workspace_id == workspace.id,
                Service.status.in_(["down", "degraded"]),
            )
        )
    ).scalars().all()

    items: list[dict[str, Any]] = []
    for inc in incidents:
        affected = inc.affected_services or []
        items.append(
            {
                "id": f"inc:{inc.id}:{inc.status}",
                "kind": "incident",
                "incident_id": inc.id,
                "incident_code": inc.incident_code,
                "title": f"{inc.incident_code}: {inc.title}",
                "message": inc.description,
                "severity": inc.severity,
                "status": inc.status,
                "affected_services": affected,
                "requires_developer_password": "demo-postgres" in affected,
                "created_at": inc.first_observed_at.isoformat(),
            }
        )

    for svc in down_services:
        items.append(
            {
                "id": f"svc:{svc.id}:{svc.status}",
                "kind": "service_outage",
                "incident_id": None,
                "incident_code": None,
                "title": f"Service '{svc.slug}' is {svc.status.upper()}",
                "message": f"{svc.name} ({svc.slug}) reported status '{svc.status}'.",
                "severity": "critical" if svc.status == "down" else "high",
                "status": svc.status,
                "affected_services": [svc.slug],
                "requires_developer_password": svc.slug == "demo-postgres",
                "created_at": (svc.last_checked_at or svc.updated_at).isoformat(),
            }
        )

    return {"count": len(items), "notifications": items}
