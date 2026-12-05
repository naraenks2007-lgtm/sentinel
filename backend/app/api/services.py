"""Services, dependency graph, telemetry exploration, OTLP receiver, and anomaly scan endpoints."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_active_workspace
from app.core.security import require_role
from app.database.session import get_db
from app.detection.anomaly_engine import evaluate_and_detect_anomalies
from app.integrations.telemetry_clients import (
    LokiClient,
    TempoTraceClient,
    record_otlp_spans,
)
from app.investigation.dependency_graph import get_workspace_dependency_graph
from app.models.core import User, Workspace
from app.models.telemetry import Service, TelemetrySource
from app.monitoring.collector import (
    check_services_health,
    fetch_live_metrics_snapshot,
    refresh_telemetry_sources_status,
)
from app.schemas.telemetry import ServiceResponse, TelemetrySourceResponse

router = APIRouter(tags=["Services & Telemetry"])


@router.get("/api/services", response_model=list[ServiceResponse])
async def list_services(
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(select(Service).where(Service.workspace_id == workspace.id).order_by(Service.name))
    return [ServiceResponse.model_validate(s) for s in res.scalars().all()]


@router.get("/api/services/{service_id}", response_model=ServiceResponse)
async def get_service(
    service_id: str,
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(Service).where(Service.id == service_id, Service.workspace_id == workspace.id)
    )
    svc = res.scalar_one_or_none()
    if not svc:
        raise HTTPException(status_code=404, detail="Service not found")
    return ServiceResponse.model_validate(svc)


@router.get("/api/services/{service_id}/dependencies")
async def get_service_dependencies(
    service_id: str,
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    graph = await get_workspace_dependency_graph(db, workspace.id)
    upstream = [e for e in graph["edges"] if e["target_service_id"] == service_id]
    downstream = [e for e in graph["edges"] if e["source_service_id"] == service_id]
    return {"service_id": service_id, "upstream": upstream, "downstream": downstream}


@router.get("/api/services/{service_id}/health")
async def check_single_service_health(
    service_id: str,
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    services = await check_services_health(db, workspace.id)
    svc = next((s for s in services if s.id == service_id), None)
    if not svc:
        raise HTTPException(status_code=404, detail="Service not found")
    return ServiceResponse.model_validate(svc)


@router.get("/api/dependencies/graph")
async def get_dependency_graph(
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    return await get_workspace_dependency_graph(db, workspace.id)


@router.get("/api/telemetry/sources", response_model=list[TelemetrySourceResponse])
async def get_telemetry_sources(
    refresh: bool = Query(default=False),
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    if refresh:
        sources = await refresh_telemetry_sources_status(db, workspace.id)
    else:
        res = await db.execute(select(TelemetrySource).where(TelemetrySource.workspace_id == workspace.id))
        sources = list(res.scalars().all())
    return [TelemetrySourceResponse.model_validate(s) for s in sources]


@router.get("/api/telemetry/live")
async def get_live_telemetry(
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    return await fetch_live_metrics_snapshot(db, workspace.id)


@router.get("/api/telemetry/logs")
async def query_logs(
    logql: str = Query(default='{job=~".+"}'),
    minutes: int = Query(default=30, ge=1, le=240),
    limit: int = Query(default=60, ge=1, le=200),
    _workspace: Workspace = Depends(get_active_workspace),
):
    loki = LokiClient()
    ok, err = await loki.ready()
    if not ok:
        return {"available": False, "source": "loki", "error": err, "logs": []}
    try:
        logs = await loki.query_range(logql=logql, minutes=minutes, limit=limit)
        return {"available": True, "source": "loki", "logs": logs}
    except Exception as exc:
        return {"available": False, "source": "loki", "error": str(exc), "logs": []}


@router.get("/api/telemetry/traces")
async def query_traces(
    service: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    _workspace: Workspace = Depends(get_active_workspace),
):
    client = TempoTraceClient()
    return await client.search_traces(service=service, limit=limit)


@router.post("/api/telemetry/otlp/traces")
async def ingest_otlp_traces(payload: dict[str, Any]):
    """Lightweight OTLP/HTTP JSON span receiver for Demo App & OTel Collector."""
    spans = payload.get("spans", [])
    if isinstance(spans, list):
        count = record_otlp_spans(spans)
        return {"accepted": count}
    return {"accepted": 0}


@router.post("/api/detection/run")
async def trigger_anomaly_detection(
    workspace: Workspace = Depends(get_active_workspace),
    _user: User = Depends(require_role("operator")),
    db: AsyncSession = Depends(get_db),
):
    await check_services_health(db, workspace.id)
    return await evaluate_and_detect_anomalies(db, workspace.id)
