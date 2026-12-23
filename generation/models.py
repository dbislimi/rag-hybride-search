from pydantic import BaseModel, Field


class Claim(BaseModel):
    text: str
    quote: str
    passage: int


class Answer(BaseModel):
    answerable: bool
    claims: list[Claim] = Field(default_factory=list)


class Source(BaseModel):
    quote: str
    url: str


class FormattedAnswer(BaseModel):
    text: str
    sources: list[Source]


class SubQueries(BaseModel):
    two_subjects: bool
    queries: list[str]