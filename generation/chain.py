from typing import Any, cast

from langchain_core.runnables import Runnable, RunnableLambda
from langchain_openai import ChatOpenAI

from generation.models import Answer
from generation.prompts import GENERATE_PROMPT, format_passages

MODEL = "qwen3.5:4b-16k"
BASE_URL = "http://localhost:11434/v1"


def prepare(inputs: dict[str, Any]) -> dict[str, Any]:
    return {**inputs, "passages": format_passages(inputs["passages"])}


def build_generation_chain(
    model: str = MODEL, base_url: str = BASE_URL
) -> Runnable[dict[str, Any], Answer]:
    llm = ChatOpenAI(
        model=model,
        base_url=base_url,
        api_key="ollama",
        reasoning_effort="none",
        temperature=0,
    )
    chain = (
        RunnableLambda(prepare) | GENERATE_PROMPT | llm.with_structured_output(Answer)
    )
    return cast(Runnable[dict[str, Any], Answer], chain)
