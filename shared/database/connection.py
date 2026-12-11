from asyncio import timeout
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from asyncpg import InterfaceError, PostgresError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from shared.config.database import postgres_url
from shared.config.settings import Settings


class Database:
    def __init__(self, settings: Settings) -> None:
        if settings.database_mode != "postgresql" or settings.database_url is None:
            raise ValueError("PostgreSQL mode is required to construct a database pool.")
        url = postgres_url(
            settings.database_url.get_secret_value(), username="nexus_app", driver="asyncpg"
        )
        self.engine = create_async_engine(
            url.difference_update_query(["sslmode"]),
            connect_args={
                "timeout": settings.db_connect_timeout_seconds,
                "ssl": url.query.get("sslmode", "prefer"),
            },
            pool_size=settings.db_pool_size,
            max_overflow=0,
            pool_timeout=settings.db_pool_timeout_seconds,
            pool_pre_ping=True,
            hide_parameters=True,
        )
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        self.readiness_timeout = settings.db_readiness_timeout_seconds

    async def is_available(self, *, require_auth: bool = False) -> bool:
        try:
            async with timeout(self.readiness_timeout), self.engine.connect() as connection:
                if require_auth:
                    return bool(
                        await connection.scalar(
                            text(
                                "SELECT to_regclass('nexus_security.sessions') IS NOT NULL "
                                "AND has_function_privilege("
                                "'nexus_security.active_username(uuid)', 'EXECUTE')"
                            )
                        )
                    )
                return await connection.scalar(text("SELECT 1")) == 1
        except (SQLAlchemyError, PostgresError, InterfaceError, OSError):
            return False

    @asynccontextmanager
    async def tenant_session(self, tenant_id: UUID) -> AsyncIterator[AsyncSession]:
        """Own one transaction. The caller supplies a UUID from trusted authorization."""
        if not isinstance(tenant_id, UUID) or tenant_id.int == 0:
            raise ValueError("A valid tenant UUID is required.")
        async with self.sessions.begin() as session:
            await session.execute(
                text("SELECT pg_catalog.set_config('nexus.tenant_id', :tenant_id, true)"),
                {"tenant_id": str(tenant_id)},
            )
            yield session

    async def close(self) -> None:
        await self.engine.dispose()
