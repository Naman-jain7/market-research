import asyncio
import multiprocessing
import sys
import time
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi import FastAPI, HTTPException

from app.api import auth, research as research_module
from src.workflow.state import AgentOutput, AppState


def _slow_worker(inputs, result_path):
    time.sleep(20)


def _successful_worker(inputs, result_path):
    state = AppState(**inputs, market_research=AgentOutput(text="ok"))
    result_path.write_text(state.model_dump_json(), encoding="utf-8")


def test_worker_runs_crew_without_streaming(monkeypatch, tmp_path):
    crew = Mock(app_state=AppState(user_id=42))
    module = SimpleNamespace(MarketResearchCrew=lambda: crew)
    monkeypatch.setitem(sys.modules, "src.workflow.crew", module)
    result_path = tmp_path / "state.json"
    inputs = {"user_id": 42, "user_input": "Example", "product_idea": "Example"}
    research_module._run_crew(inputs, result_path)
    crew.kickoff_with_state.assert_called_once_with(inputs=inputs, stream=False)
    assert AppState.model_validate_json(result_path.read_bytes()) == crew.app_state


@pytest.mark.parametrize(("disconnected", "status"), [(False, 504), (True, 499)])
def test_research_stops_worker(monkeypatch, disconnected, status):
    monkeypatch.setattr(research_module, "_run_crew", _slow_worker)
    monkeypatch.setattr(research_module.settings.app, "API_TIMEOUT", 0.2)
    request = SimpleNamespace(is_disconnected=AsyncMock(return_value=disconnected))
    previous = set(multiprocessing.active_children())
    with pytest.raises(HTTPException) as error:
        asyncio.run(research_module._run_research(request, {}))
    assert error.value.status_code == status
    assert set(multiprocessing.active_children()) <= previous


def test_worker_returns_serialized_state(monkeypatch):
    monkeypatch.setattr(research_module, "_run_crew", _successful_worker)
    monkeypatch.setattr(research_module.settings.app, "API_TIMEOUT", 30)
    request = SimpleNamespace(is_disconnected=AsyncMock(return_value=False))
    result = asyncio.run(research_module._run_research(request, {"user_id": 42}))
    assert result.user_id == 42
    assert result.market_research.text == "ok"
    assert result.market_research.score is None


@pytest.mark.parametrize(
    "token_case", ["valid", "missing", "expired", "wrong-signature", "invalid-subject", "revoked", "limited"]
)
def test_research_endpoint_uses_verified_token_identity(monkeypatch, token_case):
    run = AsyncMock(return_value=AppState(user_id=42, market_research=AgentOutput(text="ok")))
    monkeypatch.setattr(research_module, "_run_research", run)
    subject = "invalid" if token_case == "invalid-subject" else "42"
    expiry = timedelta(seconds=-1) if token_case == "expired" else timedelta(minutes=5)
    token_id = uuid4()
    token = auth.create_access_token({"sub": subject, "jti": str(token_id)}, expiry)
    db = AsyncMock()
    db.fetch_rows.return_value = [] if token_case == "revoked" else [{"active": True}]
    db.take_rate_limit_slot.return_value = token_case != "limited"
    monkeypatch.setattr(auth, "db_manager", db)
    if token_case == "wrong-signature":
        monkeypatch.setattr(auth, "SECRET_KEY", "different-test-signing-key-at-least-32-bytes")
    headers = {} if token_case == "missing" else {"Authorization": f"Bearer {token}"}

    app = FastAPI()
    app.include_router(research_module.router)

    async def call_endpoint():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.post(
                "/research",
                headers=headers,
                json={"user_id": 99, "user_input": "AI market research app"},
            )

    response = asyncio.run(call_endpoint())

    if token_case == "limited":
        assert response.status_code == 429
        db.take_rate_limit_slot.assert_awaited_once_with("research-user", "42", 5, 3600)
        run.assert_not_awaited()
        return
    if token_case != "valid":
        assert response.status_code == 401
        assert response.headers["WWW-Authenticate"] == "Bearer"
        run.assert_not_awaited()
        return

    assert response.status_code == 200
    db.take_rate_limit_slot.assert_awaited_once_with("research-user", "42", 5, 3600)
    assert response.json()["market_research"]["text"] == "ok"
    assert run.await_args.args[1] == {
        "user_id": 42,
        "user_input": "AI market research app",
        "product_idea": "AI market research app",
    }
