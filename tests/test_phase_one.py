import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest
from pydantic import ValidationError

from app.api import auth
from app.main import app
from schemas.request_schema import MAX_RESEARCH_CHARS, ResearchRequest
from ui.reports import save_reports


@pytest.mark.parametrize("text", ["", "  \n", "x" * (MAX_RESEARCH_CHARS + 1)])
def test_invalid_research_input(text):
    with pytest.raises(ValidationError):
        ResearchRequest(user_input=text)


def test_reports_are_separate_per_user_and_run(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for owner, text in [(1, "first"), (2, "second"), (1, "third")]:
        save_reports({"user_id": owner, "market_research": {"text": text}})
    reports = tmp_path / "reports"
    assert sorted(p.read_text() for p in reports.glob("1/*/market_research.md")) == ["first", "third"]
    assert [p.read_text() for p in reports.glob("2/*/market_research.md")] == ["second"]


def test_duplicate_signup_returns_conflict(monkeypatch):
    db = AsyncMock()
    db.take_rate_limit_slot.return_value = True
    db.create_user.return_value = None
    monkeypatch.setattr(auth, "db_manager", db)

    async def signup():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            return await client.post(
                "/api/v1/auth/signup",
                json={"full_name": "Test", "email": "test@example.com", "password": "test-password"},
            )

    assert asyncio.run(signup()).status_code == 409
