import asyncio
from multiprocessing import get_context
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import APIRouter, Depends, HTTPException, Request
from app.api.auth import enforce_rate_limit, get_current_user_id
from configs.core import settings
from schemas.request_schema import ResearchRequest

from src.workflow.state import AppState

router = APIRouter()


def _run_crew(inputs: dict, result_path: Path) -> None:
    from src.workflow.crew import MarketResearchCrew

    crew = MarketResearchCrew()
    crew.kickoff_with_state(inputs=inputs, stream=False)
    result_path.write_text(crew.app_state.model_dump_json(), encoding="utf-8")


async def _run_research(request: Request, inputs: dict) -> AppState:
    # A cancelled thread can continue making paid calls. Isolate each run so
    # the API can stop even a blocking tool or model call.
    with TemporaryDirectory() as directory:
        result_path = Path(directory) / "state.json"
        worker = get_context("spawn").Process(target=_run_crew, args=(inputs, result_path))
        deadline = asyncio.get_running_loop().time() + settings.app.API_TIMEOUT
        worker.start()
        try:
            while worker.is_alive():
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    raise HTTPException(504, "Research timed out")
                if await request.is_disconnected():
                    raise HTTPException(499, "Client disconnected")
                await asyncio.sleep(min(0.1, remaining))
            if worker.exitcode != 0:
                raise HTTPException(500, "Research execution failed")
            return AppState.model_validate_json(result_path.read_bytes())
        finally:
            if worker.is_alive():
                worker.kill()
            worker.join()
            worker.close()


@router.post('/research')
async def research(
    request: Request, payload: ResearchRequest, user_id: int = Depends(get_current_user_id)
):
    await enforce_rate_limit("research-user", str(user_id), 5, 3600)
    return await _run_research(request, {
        "user_id": user_id,
        "user_input": payload.user_input,
        "product_idea": payload.user_input,
    })
