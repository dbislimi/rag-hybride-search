from collections.abc import Callable
from typing import Any, cast

from langchain_core.output_parsers import StrOutputParser
from langchain_core.runnables import Runnable, RunnableLambda
from langchain_openai import ChatOpenAI

from generation.models import Answer
from generation.prompts import GENERATE_PROMPT, REFORMULATE_PROMPT, format_passages
from generation.verify import normalize

MODEL = "qwen3.5:4b-16k"
BASE_URL = "http://localhost:11434/v1"

def build_llm(model: str = MODEL, base_url: str = BASE_URL) -> ChatOpenAI:
    return ChatOpenAI(
        model=model,
        base_url=base_url,
        api_key="ollama",
        reasoning_effort="none",
        temperature=0,
    )

def prepare(inputs: dict[str, Any]) -> dict[str, Any]:
    return {**inputs, "passages": format_passages(inputs["passages"])}


def build_generation_chain(
    model: str = MODEL, base_url: str = BASE_URL
) -> Runnable[dict[str, Any], Answer]:
    llm = build_llm(model, base_url)
    chain = (
        RunnableLambda(prepare) | GENERATE_PROMPT | llm.with_structured_output(Answer)
    )
    return cast(Runnable[dict[str, Any], Answer], chain)

def build_reformulation_chain(
    model: str = MODEL, base_url: str = BASE_URL
) -> Runnable[dict[str, Any], str]:
    llm = build_llm(model, base_url)
    chain = REFORMULATE_PROMPT | llm | StrOutputParser()
    return cast(Runnable[dict[str, Any], str], chain)


def to_queries(question: str, rewritten: str) -> list[str]:
    """Clean the model output and build the list of search queries.

    The list always starts with the original question. The rewritten query is
    added only if it is not empty and differs from the question.
    """
    lines = [line for line in rewritten.splitlines() if line.strip()]
    query = lines[0].strip().strip("\"'`") if lines else ""
    if not query or normalize(query).casefold() == normalize(question).casefold():
        return [question]
    return [question, query]


def build_reformulate(
    model: str = MODEL, base_url: str = BASE_URL
) -> Callable[[str], list[str]]:
    chain = build_reformulation_chain(model, base_url)

    def reformulate(question: str) -> list[str]:
        return to_queries(question, chain.invoke({"question": question}))

    return reformulate
