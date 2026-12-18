from typing import Annotated

from pydantic import BaseModel, StringConstraints

MAX_RESEARCH_CHARS = 4000


class ResearchRequest(BaseModel):
    user_input: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_RESEARCH_CHARS)
    ]
