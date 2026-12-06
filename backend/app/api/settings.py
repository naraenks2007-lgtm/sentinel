"""Settings, provider availability, telemetry source health, and system health endpoints."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_active_workspace
from app.core.config import get_settings
from app.database.session import get_db
from app.integrations.llm_gateway import LLMGateway
from app.memory.service import MemoryService
from app.models.core import Workspace
from app.monitoring.collector import refresh_telemetry_sources_status

router = APIRouter(tags=["Settings & Health"])


@router.get("/health")
async def health_check(db: AsyncSession = Depends(get_db)):
    db_ok = False
    try:
        await db.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False
    return {
        "status": "healthy" if db_ok else "degraded",
        "database": "connected" if db_ok else "unavailable",
        "ollama_enabled": get_settings().OLLAMA_ENABLED,
    }


@router.get("/api/settings/status")
async def get_settings_status(
    probe_providers: bool = Query(default=False),
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    """Return safe configuration, provider, memory, and telemetry status (NEVER returns secrets)."""
    settings = get_settings()
    sources = await refresh_telemetry_sources_status(db, workspace.id)
    mem_status = await MemoryService().get_status(db, workspace)

    if probe_providers:
        provider_health = await LLMGateway(settings).check_providers_health()
    else:
        provider_health = settings.safe_provider_summary()

    return {
        "workspace": {
            "id": workspace.id,
            "slug": workspace.slug,
            "name": workspace.name,
            "environment": workspace.environment,
            "hindsight_bank_id": workspace.hindsight_bank_id,
        },
        "providers": provider_health,
        "memory": mem_status,
        "telemetry_sources": [
            {
                "name": s.name,
                "source_type": s.source_type,
                "endpoint_url": s.endpoint_url,
                "status": s.status,
                "last_error": s.last_error,
            }
            for s in sources
        ],
        "security": {
            "secrets_exposed_to_browser": False,
            "ollama_dependency": settings.OLLAMA_ENABLED,
            "recovery_requires_human_approval": True,
        },
    }
