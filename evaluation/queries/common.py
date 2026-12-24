from typing import Annotated, TypeVar, cast

from langchain_core.exceptions import OutputParserException
from openai import LengthFinishReasonError
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable
from pydantic import BaseModel, StringConstraints, ValidationError

from generation.chain import build_llm

Stripped = Annotated[str, StringConstraints(strip_whitespace=True)]


class QueryOutput(BaseModel):
    answerable: bool


QueryT = TypeVar("QueryT", bound=QueryOutput)


def build_query_chain(
    system_prompt: str, output_model: type[QueryT]
) -> Runnable[dict[str, str], QueryT]:
    prompt = ChatPromptTemplate.from_messages(
        [("system", system_prompt), ("human", "{document}")]
    )
    chain = prompt | build_llm().with_structured_output(output_model)
    return cast(Runnable[dict[str, str], QueryT], chain)


def get_completion(
    doc: str, chain: Runnable[dict[str, str], QueryT]
) -> QueryT | None:
    try:
        return chain.invoke({"document": doc})
    except (ValidationError, OutputParserException, LengthFinishReasonError) as e:
        print(f"Invalid answer: {e}")
        return None
