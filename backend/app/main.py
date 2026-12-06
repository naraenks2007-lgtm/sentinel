"""FastAPI application entrypoint for Project Sentinel with background anomaly polling."""

import asyncio
import logging
import uuid
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select, text

from app.api import (
    alerts,
    auth,
    copilot,
    dashboard,
    fault_lab,
    incidents,
    recovery,
    reports,
    services,
    settings as settings_router,
)
from app.core.config import get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging, correlation_id_var
from app.database.base import Base
from app.database.seed import ensure_seed_data
from app.database.session import AsyncSessionLocal, engine
from app.detection.anomaly_engine import evaluate_and_detect_anomalies
from app.investigation.orchestrator import ai_recover_incident
import app.models  # noqa: F401
from app.models.core import Workspace
from app.models.incidents import Incident
from app.monitoring.collector import check_services_health, refresh_telemetry_sources_status

settings = get_settings()
configure_logging("DEBUG" if settings.DEBUG else "INFO")
logger = logging.getLogger(__name__)


async def _background_monitoring_loop() -> None:
    """Periodically probe services & telemetry and auto-open incidents when failures occur."""
    interval = max(10, settings.AUTO_POLLING_INTERVAL_SECONDS)
    while True:
        await asyncio.sleep(interval)
        try:
            async with AsyncSessionLocal() as session:
                is_pg = session.bind is not None and session.bind.dialect.name == "postgresql"
                if is_pg:
                    locked = (await session.execute(text("SELECT pg_try_advisory_lock(88421001)"))).scalar()
                    if not locked:
                        continue
                try:
                    workspaces = (
                        await session.execute(select(Workspace).where(Workspace.is_active.is_(True)).order_by(Workspace.id))
                    ).scalars().all()
                    ws_ids = [ws.id for ws in workspaces]
                    for ws_id in ws_ids:
                        await refresh_telemetry_sources_status(session, ws_id)
                        await check_services_health(session, ws_id)
                    # Release telemetry_sources/services row locks before Prometheus anomaly HTTP queries
                    await session.commit()

                    for ws_id in ws_ids:
                        await evaluate_and_detect_anomalies(session, ws_id)
                    await session.commit()

                    for ws in workspaces:
                        ws_auto_heal = (
                            ws.auto_solve_enabled
                            if ws.auto_solve_enabled is not None
                            else settings.AUTO_HEAL_ON_INCIDENT
                        )
                        if not ws_auto_heal:
                            continue
                        new_incs = (
                            await session.execute(
                                select(Incident)
                                .where(
                                    Incident.workspace_id == ws.id,
                                    Incident.status == "detected",
                                )
                                .order_by(Incident.created_at.asc())
                                .limit(2)
                            )
                        ).scalars().all()
                        for inc in new_incs:
                            await ai_recover_incident(
                                session,
                                workspace=ws,
                                incident=inc,
                                user=None,
                                auto_triggered=True,
                            )
                    await session.commit()
                finally:
                    if is_pg:
                        with suppress(Exception):
                            await session.execute(text("SELECT pg_advisory_unlock(88421001)"))
                            await session.commit()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Background monitoring iteration error: %s", exc)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize schema, seed data, and start background monitoring poller."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        if conn.dialect.name == "postgresql":
            await conn.execute(text("ALTER TABLE workspaces ADD COLUMN IF NOT EXISTS auto_solve_enabled BOOLEAN"))
    async with AsyncSessionLocal() as session:
        await ensure_seed_data(session)
        await session.commit()

    poll_task: asyncio.Task | None = None
    if settings.AUTO_POLLING_ENABLED and settings.APP_ENV != "test":
        poll_task = asyncio.create_task(_background_monitoring_loop())
        logger.info("Started background monitoring poller (interval=%ss)", settings.AUTO_POLLING_INTERVAL_SECONDS)

    try:
        yield
    finally:
        if poll_task:
            poll_task.cancel()
            with suppress(asyncio.CancelledError):
                await poll_task


app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    description="AI-assisted incident investigation and controlled self-healing platform.",
    lifespan=lifespan,
)

@app.middleware("http")
async def correlation_id_middleware(request: Request, call_next):
    cid = request.headers.get("X-Correlation-ID") or str(uuid.uuid4())
    token = correlation_id_var.set(cid)
    try:
        response = await call_next(request)
        response.headers["X-Correlation-ID"] = cid
        return response
    finally:
        correlation_id_var.reset(token)


_cors_regex = settings.CORS_ORIGIN_REGEX or (
    r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$" if settings.APP_ENV == "development" else None
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_origin_regex=_cors_regex,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


register_exception_handlers(app)

app.include_router(settings_router.router)
app.include_router(auth.router)
app.include_router(alerts.router)
app.include_router(dashboard.router)
app.include_router(services.router)
app.include_router(incidents.router)
app.include_router(recovery.router)
app.include_router(copilot.router)
app.include_router(reports.router)
app.include_router(fault_lab.router)
