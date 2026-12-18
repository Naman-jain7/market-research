from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

import asyncpg  # type: ignore

from src.utils.logger import APP_LOGGER


class DatabaseManager:
    """
    Thread-safe production database manager handling connection pooling.
    Should be initialized once at application startup.
    """

    def __init__(self, dsn: str | None, min_size: int = 4, max_size: int = 6) -> None:
        self.dsn = dsn  # Data Source Name
        self.min_size = min_size  # minimum number of db connections the pool keeps open and ready at all times, even when idle
        self.max_size = max_size
        self._pool: asyncpg.Pool | None = None   # cached collection of pre-warmed database connections

    async def connect(self) -> None:
        """Initializes the connection pool."""

        if self._pool is not None:
            APP_LOGGER.warning("Database pool already initialized")
            return

        try:
            self._pool = await asyncpg.create_pool(
                dsn=self.dsn,
                min_size=self.min_size,
                max_size=self.max_size,
                command_timeout=30.0,
            )
            APP_LOGGER.info("Database connection pool established successfully.")
        except Exception as e:
            APP_LOGGER.critical(f"Failed to create database pool: {e}", exc_info=True)
            raise

    async def disconnect(self) -> None:
        """Closes the connection pool safely during shutdown."""
        if self._pool:
            await self._pool.close()
            self._pool = None
            APP_LOGGER.info("Database connection pool closed.")

    @asynccontextmanager
    async def get_connection(self) -> AsyncGenerator[asyncpg.Connection, None]:  # type:ignore
        """
        Context manager to lease a connection from the pool.
        Automatically handles transaction rollbacks on failure.
        """

        if self._pool is None:
            raise RuntimeError("Database pool is not initialized. Call connect() first.")

        connection = None
        try:
            connection = await self._pool.acquire()
            yield connection  # type: ignore
        except Exception as e:
            APP_LOGGER.error(f"Database operation failed: {e}", exc_info=True)
            raise
        finally:
            if connection and self._pool:
                await self._pool.release(connection)

    async def fetch_rows(self, query: str, *args: Any) -> list[dict[str, Any]]:
        """Executes a SELECT query and returns results as standard dicts."""

        async with self.get_connection() as conn:
            records = await conn.fetch(query, *args)
            return [dict(record) for record in records]

    async def execute_command(self, query: str, *args: Any) -> str:
        """Executes an INSERT, UPDATE, or DELETE query."""
        async with self.get_connection() as conn:
            return await conn.execute(query, *args)
    
    async def execute_many(self, query: str, args_list: list[tuple]) -> None:
        """Executes a batch INSERT, UPDATE, or DELETE query."""
        async with self.get_connection() as conn:
            await conn.executemany(query, args_list)

    async def delete_expired_records(self) -> None:
        async with self.get_connection() as conn, conn.transaction():
            await conn.execute("DELETE FROM auth_sessions WHERE expires_at <= now()")
            await conn.execute("DELETE FROM api_rate_limits WHERE expires_at <= now()")

    async def take_rate_limit_slot(
        self, scope: str, subject: str, limit: int, window_seconds: int
    ) -> bool:
        async with self.get_connection() as conn:
            return await conn.fetchval(
                """
                INSERT INTO api_rate_limits (scope, subject, hits, expires_at)
                VALUES ($1, $2, 1, statement_timestamp() + $4::integer * INTERVAL '1 second')
                ON CONFLICT (scope, subject) DO UPDATE
                SET hits = CASE WHEN api_rate_limits.expires_at <= statement_timestamp()
                                THEN 1 ELSE api_rate_limits.hits + 1 END,
                    expires_at = CASE WHEN api_rate_limits.expires_at <= statement_timestamp()
                                      THEN EXCLUDED.expires_at ELSE api_rate_limits.expires_at END
                WHERE api_rate_limits.expires_at <= statement_timestamp() OR api_rate_limits.hits < $3
                RETURNING TRUE
                """,
                scope, subject, limit, window_seconds,
            ) is True

    async def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        """Fetches a single user record by their unique email."""
        query = """
            SELECT id, full_name, age, email, hashed_password FROM users
            WHERE lower(email) = lower($1)
            ORDER BY (email = $1) DESC LIMIT 2
        """
        rows = await self.fetch_rows(query, email)
        # Legacy accounts differing only by case must use their exact spelling.
        if len(rows) > 1 and rows[0]["email"] != email:
            return None
        return rows[0] if rows else None
    
    async def create_user(self, full_name: str, age: int | None, email: str, hashed_password: str) -> int | None:
        """Inserts a new user and returns their ID."""
        query = """
            INSERT INTO users (full_name, age, email, hashed_password)
            SELECT $1, $2, $3::text, $4
            WHERE NOT EXISTS (SELECT 1 FROM users WHERE lower(email) = lower($3::text))
            ON CONFLICT (email) DO NOTHING
            RETURNING id
        """
        async with self.get_connection() as conn, conn.transaction():
            # Serialize only signups for the same address across API instances.
            await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(lower($1), 0))", email)
            return await conn.fetchval(query, full_name, age, email, hashed_password)
