from pydantic import BaseModel, ConfigDict, Field

from generation.models import Source


class AskRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=500)


class AskResponse(BaseModel):
    answerable: bool
    text: str = ""
    sources: list[Source] = Field(default_factory=list)
