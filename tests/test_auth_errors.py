import asyncio
import importlib
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from app.main import app_exception_handler, validation_exception_handler
from src.utils.exception import AppException


class _FakeDbManager:
    async def take_rate_limit_slot(self, scope, subject, limit, window_seconds):
        return True

    async def get_user_by_email(self, email):
        return None

# starts with test_ so pytest recognizes it
def test_login_invalid_credentials_returns_user_facing_error(monkeypatch):
    auth_module = importlib.import_module("app.api.auth")
    monkeypatch.setattr(auth_module, "db_manager", _FakeDbManager())

    app = FastAPI()
    app.add_exception_handler(AppException, app_exception_handler) # type: ignore
    app.include_router(auth_module.router)

    async def call_endpoint():
        transport = httpx.ASGITransport(app=app)
        
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post(
                "/login",
                data={"username": "missing@example.com", "password": "wrong-password"},
            )

    response = asyncio.run(call_endpoint())

    assert response.status_code == 401
    assert response.json()["detail"] == "Incorrect email or password"


@pytest.mark.parametrize(
    ("password", "signup_status", "login_status"),
    [("é" * 36, 200, 200), ("é" * 36 + "a", 422, 401)],
)
def test_bcrypt_password_limit_counts_utf8_bytes(
    monkeypatch, password, signup_status, login_status
):
    auth = importlib.import_module("app.api.auth")
    db = AsyncMock()
    db.take_rate_limit_slot.return_value = True
    db.create_user.return_value = 42
    db.get_user_by_email.return_value = None
    monkeypatch.setattr(auth, "db_manager", db)

    app = FastAPI()
    app.add_exception_handler(AppException, app_exception_handler) # type: ignore
    app.add_exception_handler(RequestValidationError, validation_exception_handler) # type: ignore
    app.include_router(auth.router)

    async def check_password():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            signup_response = await client.post(
                "/signup",
                json={"email": "user@example.com", "full_name": "Test User", "password": password},
            )
            assert signup_response.status_code == signup_status
            if signup_status == 200:
                db.get_user_by_email.return_value = {
                    "id": 42,
                    "email": "user@example.com",
                    "hashed_password": db.create_user.await_args.kwargs["hashed_password"],
                }
            else:
                assert "72 bytes" in signup_response.json()["detail"]
                db.create_user.assert_not_awaited()
                db.get_user_by_email.return_value = {
                    "id": 42,
                    "email": "user@example.com",
                    "hashed_password": auth.bcrypt.hashpw(
                        ("é" * 36).encode("utf-8"), auth.bcrypt.gensalt(rounds=4)
                    ).decode("utf-8"),
                }

            login_response = await client.post(
                "/login", data={"username": "user@example.com", "password": password}
            )
            assert login_response.status_code == login_status
            if login_status == 401:
                assert login_response.json()["detail"] == "Incorrect email or password"
            else:
                assert login_response.json()["user_id"] == 42

    asyncio.run(check_password())


@pytest.mark.parametrize(("path", "expected_scope"), [("/login", "login-ip"), ("/signup", "signup-ip")])
def test_auth_rate_limit_rejects_before_user_lookup(monkeypatch, path, expected_scope):
    auth = importlib.import_module("app.api.auth")
    db = AsyncMock()
    db.take_rate_limit_slot.return_value = False
    monkeypatch.setattr(auth, "db_manager", db)
    app = FastAPI()
    app.include_router(auth.router)

    async def call_endpoint():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            return await client.post(
                path,
                data={"username": "user@example.com", "password": "test-password"} if path == "/login" else None,
                json={"email": "user@example.com", "full_name": "Test User", "password": "test-password"}
                if path == "/signup" else None,
            )

    assert asyncio.run(call_endpoint()).status_code == 429
    assert db.take_rate_limit_slot.await_args.args[0] == expected_scope
    db.get_user_by_email.assert_not_awaited()


@pytest.mark.parametrize("path", ["/login", "/signup"])
def test_auth_ip_limits_distinguish_clients_behind_the_same_frontend(monkeypatch, path):
    auth = importlib.import_module("app.api.auth")
    monkeypatch.setattr(auth.settings.app, "AUTH_PROXY_SECRET", "test-proxy-secret")
    db = AsyncMock()
    db.take_rate_limit_slot.return_value = False
    monkeypatch.setattr(auth, "db_manager", db)
    app = FastAPI()
    app.include_router(auth.router)

    async def check_client_ips():
        transport = httpx.ASGITransport(app=app, client=("192.0.2.10", 1234))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            for ip, secret, expected in [
                ("198.51.100.1", "test-proxy-secret", "198.51.100.1"),
                ("198.51.100.2", "test-proxy-secret", "198.51.100.2"),
                ("198.51.100.3", "invalid", "192.0.2.10"),
                ("not-an-ip", "test-proxy-secret", "192.0.2.10"),
            ]:
                response = await client.post(
                    path,
                    headers={"X-Auth-Client-IP": ip, "X-Auth-Proxy-Secret": secret},
                    data={"username": "user@example.com", "password": "test-password"} if path == "/login" else None,
                    json={"email": "user@example.com", "full_name": "Test User", "password": "test-password"}
                    if path == "/signup" else None,
                )
                assert response.status_code == 429
                assert db.take_rate_limit_slot.await_args.args[1] == expected

    asyncio.run(check_client_ips())


def test_logout_removes_the_session_checked_by_protected_routes(monkeypatch):
    auth = importlib.import_module("app.api.auth")
    token_id = uuid4()
    db = AsyncMock()
    sessions = {token_id}

    async def fetch_session(query, session_id):
        return [{"active": True}] if session_id in sessions else []

    async def delete_session(query, session_id):
        sessions.discard(session_id)

    db.fetch_rows.side_effect = fetch_session
    db.execute_command.side_effect = delete_session
    monkeypatch.setattr(auth, "db_manager", db)

    app = FastAPI()
    app.include_router(auth.router)
    token = auth.create_access_token({"sub": "42", "jti": str(token_id)})

    async def check_logout():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            assert await auth.get_current_user_id((42, token_id)) == 42
            headers = {"Authorization": f"Bearer {token}"}
            assert (await client.post("/logout", headers=headers)).status_code == 204
            assert (await client.post("/logout", headers=headers)).status_code == 204
            with pytest.raises(auth.HTTPException) as error:
                await auth.get_current_user_id((42, token_id))
            assert error.value.status_code == 401

    asyncio.run(check_logout())
