"""Shared API dependencies for workspace isolation and authentication."""

from fastapi import Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user
from app.database.session import get_db
from app.models.core import User, Workspace


async def get_active_workspace(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Workspace:
    """Resolve the active workspace for the authenticated user."""
    if user.default_workspace_id:
        res = await db.execute(select(Workspace).where(Workspace.id == user.default_workspace_id))
        ws = res.scalar_one_or_none()
        if ws:
            return ws

    res = await db.execute(select(Workspace).where(Workspace.is_active.is_(True)).limit(1))
    ws = res.scalar_one_or_none()
    if not ws:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No active workspace found",
        )
    return ws
