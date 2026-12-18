from pydantic import BaseModel


class ResearchRequest(BaseModel):
    user_input: str
