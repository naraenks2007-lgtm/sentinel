"""Sentinel AI Copilot and Hindsight persistent memory endpoints."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_active_workspace
from app.core.security import get_current_user
from app.copilot.service import handle_copilot_chat
from app.database.session import get_db
from app.memory.service import MemoryService
from app.models.assistant import ChatConversation, ChatMessage
from app.models.core import User, Workspace
from app.schemas.recovery import CopilotChatRequest, CopilotChatResponse

router = APIRouter(tags=["Copilot & Memory"])


@router.post("/api/copilot/chat", response_model=CopilotChatResponse)
async def copilot_chat(
    payload: CopilotChatRequest,
    workspace: Workspace = Depends(get_active_workspace),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await handle_copilot_chat(
        db,
        workspace=workspace,
        user=user,
        message=payload.message,
        conversation_id=payload.conversation_id,
        incident_id=payload.incident_id,
    )
    return CopilotChatResponse(**res)


@router.get("/api/copilot/conversations")
async def list_conversations(
    workspace: Workspace = Depends(get_active_workspace),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    res = await db.execute(
        select(ChatConversation)
        .where(ChatConversation.workspace_id == workspace.id, ChatConversation.user_id == user.id)
        .order_by(desc(ChatConversation.updated_at))
        .limit(25)
    )
    return [
        {
            "id": c.id,
            "title": c.title,
            "incident_id": c.incident_id,
            "created_at": c.created_at.isoformat(),
            "updated_at": c.updated_at.isoformat(),
        }
        for c in res.scalars().all()
    ]


@router.get("/api/copilot/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: str,
    workspace: Workspace = Depends(get_active_workspace),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    conv = (
        await db.execute(
            select(ChatConversation).where(
                ChatConversation.id == conversation_id,
                ChatConversation.workspace_id == workspace.id,
                ChatConversation.user_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")

    msgs = (
        await db.execute(
            select(ChatMessage)
            .where(ChatMessage.conversation_id == conv.id)
            .order_by(ChatMessage.created_at.asc())
        )
    ).scalars().all()
    return {
        "conversation": {"id": conv.id, "title": conv.title, "incident_id": conv.incident_id},
        "messages": [
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "provider_used": m.provider_used,
                "model_used": m.model_used,
                "memory_status": m.memory_status,
                "citations": m.citations,
                "created_at": m.created_at.isoformat(),
            }
            for m in msgs
        ],
    }


@router.get("/api/memory/status")
async def get_memory_status(
    workspace: Workspace = Depends(get_active_workspace),
    db: AsyncSession = Depends(get_db),
):
    return await MemoryService().get_status(db, workspace)
