"""Authentication endpoints: register, login, current user."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from app.database.seed import DEFAULT_WORKSPACE_SLUG
from app.database.session import get_db
from app.models.core import AuditLog, User, Workspace, WorkspaceMember
from app.schemas.auth import LoginRequest, RegisterRequest, TokenResponse, UserResponse

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(payload: RegisterRequest, db: AsyncSession = Depends(get_db)):
    existing = await db.execute(select(User).where(User.email == payload.email))
    if existing.scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Email is already registered")

    ws_res = await db.execute(select(Workspace).where(Workspace.slug == DEFAULT_WORKSPACE_SLUG))
    workspace = ws_res.scalar_one_or_none()
    if not workspace:
        ws_res = await db.execute(select(Workspace).limit(1))
        workspace = ws_res.scalar_one_or_none()
    workspace_id = workspace.id if workspace else ""

    # Public registration defaults to operator/viewer (never self-escalates to admin unless first user)
    assigned_role = "viewer" if payload.role == "admin" else payload.role

    user = User(
        email=payload.email,
        full_name=payload.full_name,
        hashed_password=hash_password(payload.password),
        role=assigned_role,
        default_workspace_id=workspace.id if workspace else None,
    )
    db.add(user)
    await db.flush()

    if workspace:
        db.add(WorkspaceMember(workspace_id=workspace.id, user_id=user.id, role=assigned_role))
        db.add(
            AuditLog(
                workspace_id=workspace.id,
                actor_id=user.id,
                action="auth.register",
                resource_type="user",
                resource_id=user.id,
                details={"email": user.email, "role": assigned_role},
            )
        )
    await db.flush()

    token = create_access_token(subject=user.id, role=user.role, workspace_id=workspace_id)
    return TokenResponse(access_token=token, user=UserResponse.model_validate(user))


@router.post("/login", response_model=TokenResponse)
async def login(payload: LoginRequest, db: AsyncSession = Depends(get_db)):
    res = await db.execute(select(User).where(User.email == payload.email, User.is_active.is_(True)))
    user = res.scalar_one_or_none()
    if not user or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Invalid email or password")

    workspace_id = user.default_workspace_id or ""
    if workspace_id:
        db.add(
            AuditLog(
                workspace_id=workspace_id,
                actor_id=user.id,
                action="auth.login",
                resource_type="user",
                resource_id=user.id,
                details={"email": user.email},
            )
        )
        await db.flush()

    token = create_access_token(subject=user.id, role=user.role, workspace_id=workspace_id)
    return TokenResponse(access_token=token, user=UserResponse.model_validate(user))


@router.get("/me", response_model=UserResponse)
async def get_me(user: User = Depends(get_current_user)):
    return UserResponse.model_validate(user)
