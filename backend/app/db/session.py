from __future__ import annotations

from collections.abc import AsyncGenerator
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from backend.app.config import get_settings
from backend.app.db.models import Base


def _build_async_engine():
    settings = get_settings()
    kwargs = {"echo": False, "future": True}
    if settings.database_url.startswith("postgresql"):
        kwargs["pool_pre_ping"] = True
    return create_async_engine(settings.database_url, **kwargs)


def _build_sync_engine():
    settings = get_settings()
    kwargs = {"echo": False, "future": True}
    if settings.sync_database_url.startswith("postgresql"):
        kwargs["pool_pre_ping"] = True
    return create_engine(settings.sync_database_url, **kwargs)


async_engine = _build_async_engine()
sync_engine = _build_sync_engine()

AsyncSessionLocal = async_sessionmaker(
    bind=async_engine,
    class_=AsyncSession,
    expire_on_commit=False,
)

SyncSessionLocal = sessionmaker(
    bind=sync_engine,
    expire_on_commit=False,
)


async def init_db_async() -> None:
    async with async_engine.begin() as conn:
        if conn.dialect.name == "postgresql":
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.create_all)


def init_db_sync() -> None:
    with sync_engine.begin() as conn:
        if conn.dialect.name == "postgresql":
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        Base.metadata.create_all(conn)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session
