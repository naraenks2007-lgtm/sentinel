"""FastAPI application entrypoint for Project Sentinel."""

import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api import (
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
import app.models  # noqa: F401

settings = get_settings()
configure_logging("DEBUG" if settings.DEBUG else "INFO")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize schema (when needed) and idempotent seed data on startup."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncSessionLocal() as session:
        await ensure_seed_data(session)
        await session.commit()
    yield


app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    description="AI-assisted incident investigation and controlled self-healing platform.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$" if settings.APP_ENV == "development" else None,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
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


register_exception_handlers(app)

app.include_router(settings_router.router)
app.include_router(auth.router)
app.include_router(dashboard.router)
app.include_router(services.router)
app.include_router(incidents.router)
app.include_router(recovery.router)
app.include_router(copilot.router)
app.include_router(reports.router)
app.include_router(fault_lab.router)
