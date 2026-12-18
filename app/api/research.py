import asyncio
from typing import Protocol, cast

from fastapi import APIRouter, Depends, Request
from app.api.auth import enforce_rate_limit, get_current_user_id
from schemas.request_schema import ResearchRequest

from src.workflow.crew import MarketResearchCrew
from src.workflow.state import AppState

router = APIRouter()


class _ResearchCrew(Protocol):
    @property
    def app_state(self) -> AppState: ...

    def kickoff_with_state(self, inputs: dict, stream: bool = True) -> object: ...


@router.post('/research')
async def research(request: Request, payload: ResearchRequest, user_id: int = Depends(get_current_user_id)):
    await enforce_rate_limit("research-user", str(user_id), 5, 3600)
    # CrewBase preserves these members at runtime but omits them from its type.
    crew = cast(_ResearchCrew, MarketResearchCrew())
    
    await asyncio.to_thread(
        crew.kickoff_with_state,
        inputs={
            "user_id": user_id,
            "user_input": payload.user_input,
            "product_idea": payload.user_input,
        },
        stream=False,
    )
    
    return crew.app_state.model_dump()
