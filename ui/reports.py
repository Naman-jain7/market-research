from pathlib import Path
from uuid import uuid4

from src.workflow.state import AppState


def save_reports(state_data: dict) -> None:
    state = AppState.model_validate(state_data)
    user_id = int(state.user_id)
    if user_id <= 0:
        raise ValueError("Missing report owner")

    directory = Path("reports") / str(user_id) / uuid4().hex
    directory.mkdir(parents=True, mode=0o700)
    for name in (
        "market_research", "competitive_intelligence", "customer_insights",
        "research_manager_review", "manager_synthesis",
    ):
        text = getattr(state, name).text
        if text:
            (directory / f"{name}.md").write_text(text, encoding="utf-8")
