"""Fault Injection Lab API endpoints for isolated demo experiments."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_active_workspace
from app.core.security import require_role
from app.database.session import get_db
from app.fault_lab.service import (
    SCENARIOS,
    list_experiments,
    start_fault_experiment,
    stop_fault_experiment,
)
from app.models.assistant import FaultExperiment
from app.models.core import User, Workspace
from app.schemas.recovery import FaultExperimentCreateRequest

router = APIRouter(prefix="/api/fault-lab", tags=["Fault Injection Lab"])


@router.get("/scenarios")
async def get_scenarios():
    return SCENARIOS


@router.get("/experiments")
async def get_experiments(
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    exps = await list_experiments(db, workspace.id)
    return [
        {
            "id": e.id,
            "scenario_key": e.scenario_key,
            "target_service": e.target_service,
            "status": e.status,
            "duration_seconds": e.duration_seconds,
            "parameters": e.parameters,
            "is_simulated": e.is_simulated,
            "incident_id": e.incident_id,
            "started_at": e.started_at.isoformat(),
            "ended_at": e.ended_at.isoformat() if e.ended_at else None,
        }
        for e in exps
    ]


@router.post("/experiments", status_code=201)
async def create_experiment(
    payload: FaultExperimentCreateRequest,
    workspace: Workspace = Depends(get_active_workspace),
    user: User = Depends(require_role("operator")),
    db: AsyncSession = Depends(get_db),
):
    return await start_fault_experiment(
        db,
        workspace_id=workspace.id,
        user=user,
        scenario_key=payload.scenario_key,
        duration_seconds=payload.duration_seconds,
        intensity=payload.intensity,
    )


@router.post("/experiments/{experiment_id}/stop")
async def stop_experiment(
    experiment_id: str,
    workspace: Workspace = Depends(get_active_workspace),
    user: User = Depends(require_role("operator")),
    db: AsyncSession = Depends(get_db),
):
    exp = await stop_fault_experiment(
        db, workspace_id=workspace.id, experiment_id=experiment_id, user=user
    )
    return {"id": exp.id, "status": exp.status, "ended_at": exp.ended_at.isoformat() if exp.ended_at else None}


@router.get("/experiments/{experiment_id}")
async def get_experiment(
    experiment_id: str,
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    exp = (
        await db.execute(
            select(FaultExperiment).where(
                FaultExperiment.id == experiment_id, FaultExperiment.workspace_id == workspace.id
            )
        )
    ).scalar_one_or_none()
    if not exp:
        raise HTTPException(status_code=404, detail="Experiment not found")
    return {
        "id": exp.id,
        "scenario_key": exp.scenario_key,
        "target_service": exp.target_service,
        "status": exp.status,
        "duration_seconds": exp.duration_seconds,
        "parameters": exp.parameters,
        "is_simulated": exp.is_simulated,
        "incident_id": exp.incident_id,
        "started_at": exp.started_at.isoformat(),
        "ended_at": exp.ended_at.isoformat() if exp.ended_at else None,
    }
