from crewai_tools import TavilyResearchTool, TavilySearchTool
from langsmith import traceable

from src.utils.logger import LLM_LOGGER


class TracedTavilySearchTool(TavilySearchTool):
    @traceable(run_type='tool', name="TavilySearchTool")
    def _run(self, *args, **kwargs):
        LLM_LOGGER.info("Executing TavilySearchTool: args=%s, kwargs=%s", args, kwargs)
        try:
            result = super()._run(*args, **kwargs)
            LLM_LOGGER.info("TavilySearchTool completed successfully")
            return result
        except Exception as e:
            LLM_LOGGER.error("TavilySearchTool failed: %s", e)
            raise

class TracedTavilyResearchTool(TavilyResearchTool):
    @traceable(run_type='tool', name="TavilyResearchTool")
    def _run(self, *args, **kwargs):
        LLM_LOGGER.info("Executing TavilyResearchTool: args=%s, kwargs=%s", args, kwargs)
        try:
            result = super()._run(*args, **kwargs)
            LLM_LOGGER.info("TavilyResearchTool completed successfully")
            return result
        except Exception as e:
            LLM_LOGGER.error("TavilyResearchTool failed: %s", e)
            raise


tools = [TracedTavilySearchTool(), TracedTavilyResearchTool()]
