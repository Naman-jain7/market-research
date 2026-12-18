import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api.router import api_router
from app.db.manager import db_manager
from configs.core import settings
from src.utils.exception import AppException
from src.utils.logger import APP_LOGGER


async def cleanup_expired_records():
    while True:
        try:
            await db_manager.delete_expired_records()
        except Exception:
            APP_LOGGER.exception("Expired session and rate limit cleanup failed")
        await asyncio.sleep(3600)


@asynccontextmanager  # type: ignore
async def lifespan(app: FastAPI):
    """Handles FastAPI application startup and shutdown events."""
    await db_manager.connect()
    try:
        async with db_manager.get_connection() as conn, conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock(452557001)")
            await conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id SERIAL PRIMARY KEY,
                full_name VARCHAR(100) NOT NULL,
                age INT,
                email VARCHAR(255) UNIQUE NOT NULL,
                hashed_password VARCHAR(255) NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS users_lower_email_idx ON users (lower(email));
            CREATE TABLE IF NOT EXISTS api_rate_limits (
                scope TEXT NOT NULL,
                subject TEXT NOT NULL,
                hits INTEGER NOT NULL,
                expires_at TIMESTAMPTZ NOT NULL,
                PRIMARY KEY (scope, subject)
            );
            CREATE TABLE IF NOT EXISTS auth_sessions (
                token_id UUID PRIMARY KEY,
                expires_at TIMESTAMPTZ NOT NULL
            );
            CREATE INDEX IF NOT EXISTS auth_sessions_expiry_idx ON auth_sessions (expires_at);
            CREATE INDEX IF NOT EXISTS api_rate_limits_expiry_idx ON api_rate_limits (expires_at);
            """)
        APP_LOGGER.info("Base database tables verified.")
        cleanup = asyncio.create_task(cleanup_expired_records())
        try:
            yield
        finally:
            cleanup.cancel()
            with suppress(asyncio.CancelledError):
                await cleanup
    finally:
        await db_manager.disconnect()


app = FastAPI(
    title=settings.app.APP_NAME,
    version=settings.app.APP_VERSION,
    lifespan=lifespan,
)

@app.exception_handler(AppException)
async def app_exception_handler(request: Request, exc: AppException):
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "detail": exc.message,
            **exc.to_dict(),
        },
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    errors = exc.errors()
    first = errors[0] if errors else {}
    field = (
        ".".join(str(loc) for loc in first.get("loc", []))
        if first.get("loc")
        else "body"
    )
    msg = first.get("msg", "Invalid input")
    return JSONResponse(
        status_code=422,
        content={"detail": f"'{field}': {msg}"},
    )

app.include_router(api_router, prefix="/api/v1")
