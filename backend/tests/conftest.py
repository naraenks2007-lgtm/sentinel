"""Shared pytest fixtures using an isolated async SQLite database per test module."""

import os
import tempfile
from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# Ensure test environment variables before importing app settings
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-sentinel-unit-tests-123456")
os.environ.setdefault("GROQ_API_KEY", "")
os.environ.setdefault("OPENROUTER_API_KEY", "")
os.environ.setdefault("HINDSIGHT_API_KEY", "")
os.environ.setdefault("OLLAMA_ENABLED", "false")
os.environ.setdefault("LLM_PRIMARY_PROVIDER", "groq")
os.environ.setdefault("AUTO_HEAL_ON_INCIDENT", "false")
os.environ.setdefault("DB_RECOVERY_PASSWORD_ENABLED", "false")

from app.core.security import create_access_token, hash_password
from app.database.base import Base
from app.database.seed import ensure_seed_data
from app.database.session import get_db
from app.main import app
from app.models.core import User, Workspace


@pytest_asyncio.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        await ensure_seed_data(session)
        await session.commit()
        yield session

    await engine.dispose()
    if os.path.exists(db_path):
        os.remove(db_path)


@pytest_asyncio.fixture
async def client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    async def _override_get_db():
        try:
            yield db_session
            await db_session.commit()
        except Exception:
            await db_session.rollback()
            raise

    app.dependency_overrides[get_db] = _override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def operator_headers(db_session: AsyncSession) -> dict[str, str]:
    from sqlalchemy import select

    user = (await db_session.execute(select(User).where(User.email == "operator@sentinel.local"))).scalar_one()
    token = create_access_token(user.id, user.role, user.default_workspace_id or "")
    return {"Authorization": f"Bearer {token}"}


@pytest_asyncio.fixture
async def viewer_headers(db_session: AsyncSession) -> dict[str, str]:
    from sqlalchemy import select

    ws = (await db_session.execute(select(Workspace).limit(1))).scalar_one()
    viewer = User(
        email="viewer@sentinel.local",
        full_name="Read Only Viewer",
        hashed_password=hash_password("ViewerPass!2026"),
        role="viewer",
        default_workspace_id=ws.id,
    )
    db_session.add(viewer)
    await db_session.commit()
    token = create_access_token(viewer.id, viewer.role, ws.id)
    return {"Authorization": f"Bearer {token}"}
