from unittest.mock import Mock

import pytest
import requests
from streamlit.testing.v1 import AppTest

from ui import api_client


@pytest.mark.parametrize("age", ["-1", "151", "not a number"])
def test_invalid_age_stops_registration(monkeypatch, age):
    signup = Mock()
    monkeypatch.setattr(api_client, "signup", signup)
    page = AppTest.from_file("../pages/signup.py").run()
    for field, value in zip(
        page.text_input, ["Test User", "test@example.com", "test-pass", "test-pass", age], strict=True
    ):
        field.set_value(value)
    page.button[0].click().run()
    assert not page.exception
    assert "Age must" in page.error[0].value
    signup.assert_not_called()


@pytest.mark.parametrize("failure", [requests.Timeout(), api_client.APIError("Quota reached", 429)])
def test_failed_research_preserves_last_report(monkeypatch, failure):
    monkeypatch.setattr(api_client, "run_research", Mock(side_effect=failure))
    page = AppTest.from_file("../pages/research.py", default_timeout=15)
    page.session_state["access_token"] = "test"
    page.session_state["user_id"] = 42
    page.session_state["manager_synthesis_output"] = "Last report"
    page.run()
    page.text_area[0].set_value("Example")
    page.button[0].click().run()
    assert not page.exception
    assert page.error
    assert page.session_state["manager_synthesis_output"] == "Last report"
    assert page.session_state["report_pdf"].startswith(b"%PDF")
    labels = [button.label for button in page.get("download_button")]
    assert any(".pdf" in label for label in labels)
    assert any(".md" in label for label in labels)
    assert page.session_state["market_research_output"] is None


def test_research_client_returns_json(monkeypatch):
    response = Mock(status_code=200)
    response.json.return_value = {"user_id": 42}
    post = Mock(return_value=response)
    monkeypatch.setattr(api_client.requests, "post", post)
    assert api_client.run_research("token", "Example", 30) == {"user_id": 42}
    assert post.call_args.kwargs["timeout"] == 40
    assert post.call_args.kwargs["json"] == {"user_input": "Example"}
    assert post.call_args.kwargs["headers"]["Authorization"] == "Bearer token"
