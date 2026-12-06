"""Controlled recovery catalog, proposals, human approvals, execution, and emergency stop."""

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_active_workspace
from app.core.security import require_role
from app.database.session import get_db
from app.models.core import User, Workspace
from app.models.recovery import RecoveryExecution
from app.recovery.engine import (
    decide_recovery_approval,
    emergency_stop_recovery,
    execute_approved_recovery,
    list_remediation_actions,
    propose_recovery_action,
)
from app.schemas.recovery import (
    ApprovalDecisionRequest,
    ExecuteRecoveryRequest,
    RecoveryExecutionResponse,
    RecoveryProposalRequest,
    RemediationActionResponse,
)

router = APIRouter(prefix="/api/recovery", tags=["Recovery"])


@router.get("/actions", response_model=list[RemediationActionResponse])
async def get_actions(db: AsyncSession = Depends(get_db)):
    actions = await list_remediation_actions(db)
    return [RemediationActionResponse.model_validate(a) for a in actions]


@router.get("/executions", response_model=list[RecoveryExecutionResponse])
async def list_executions(
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(RecoveryExecution)
        .where(RecoveryExecution.workspace_id == workspace.id)
        .order_by(desc(RecoveryExecution.created_at))
    )
    return [RecoveryExecutionResponse.model_validate(e) for e in res.scalars().all()]


@router.post("/proposals", response_model=RecoveryExecutionResponse, status_code=201)
async def create_proposal(
    payload: RecoveryProposalRequest,
    workspace: Workspace = Depends(get_active_workspace),
    user: User = Depends(require_role("operator")),
    db: AsyncSession = Depends(get_db),
):
    execution = await propose_recovery_action(
        db,
        workspace_id=workspace.id,
        incident_id=payload.incident_id,
        action_key=payload.action_key,
        target_service=payload.target_service,
        proposed_by=user.email,
        rationale=payload.rationale,
        expected_impact=payload.expected_impact,
    )
    return RecoveryExecutionResponse.model_validate(execution)


@router.post("/{execution_id}/approve", response_model=RecoveryExecutionResponse)
async def approve_recovery(
    execution_id: str,
    payload: ApprovalDecisionRequest,
    workspace: Workspace = Depends(get_active_workspace),
    user: User = Depends(require_role("operator")),
    db: AsyncSession = Depends(get_db),
):
    execution = await decide_recovery_approval(
        db,
        execution_id=execution_id,
        workspace_id=workspace.id,
        approver=user,
        decision="approved",
        comment=payload.comment,
    )
    return RecoveryExecutionResponse.model_validate(execution)


@router.post("/{execution_id}/reject", response_model=RecoveryExecutionResponse)
async def reject_recovery(
    execution_id: str,
    payload: ApprovalDecisionRequest,
    workspace: Workspace = Depends(get_active_workspace),
    user: User = Depends(require_role("operator")),
    db: AsyncSession = Depends(get_db),
):
    execution = await decide_recovery_approval(
        db,
        execution_id=execution_id,
        workspace_id=workspace.id,
        approver=user,
        decision="rejected",
        comment=payload.comment,
    )
    return RecoveryExecutionResponse.model_validate(execution)


@router.post("/{execution_id}/execute", response_model=RecoveryExecutionResponse)
async def execute_recovery(
    execution_id: str,
    payload: ExecuteRecoveryRequest | None = Body(default=None),
    workspace: Workspace = Depends(get_active_workspace),
    user: User = Depends(require_role("operator")),
    db: AsyncSession = Depends(get_db),
):
    execution = await execute_approved_recovery(
        db,
        execution_id=execution_id,
        workspace_id=workspace.id,
        executor_user=user,
        developer_password=payload.developer_password if payload else None,
        developer_concern_acknowledged=payload.developer_concern_acknowledged if payload else False,
    )
    return RecoveryExecutionResponse.model_validate(execution)


@router.post("/{execution_id}/stop", response_model=RecoveryExecutionResponse)
async def stop_recovery(
    execution_id: str,
    workspace: Workspace = Depends(get_active_workspace),
    user: User = Depends(require_role("operator")),
    db: AsyncSession = Depends(get_db),
):
    execution = await emergency_stop_recovery(
        db,
        execution_id=execution_id,
        workspace_id=workspace.id,
        user=user,
    )
    return RecoveryExecutionResponse.model_validate(execution)


@router.get("/{execution_id}/status", response_model=RecoveryExecutionResponse)
async def get_recovery_status(
    execution_id: str,
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(RecoveryExecution).where(
            RecoveryExecution.id == execution_id,
            RecoveryExecution.workspace_id == workspace.id,
        )
    )
    execution = res.scalar_one_or_none()
    if not execution:
        raise HTTPException(status_code=404, detail="Recovery execution not found")
    return RecoveryExecutionResponse.model_validate(execution)
