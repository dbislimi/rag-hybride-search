from collections.abc import Callable
from functools import partial
from typing import Any, Literal, Required, TypedDict

from langchain_core.exceptions import OutputParserException
from langchain_core.runnables import Runnable
from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError

from generation.models import Answer
from generation.verify import verified_flags

MAX_GENERATIONS = 2


class RagState(TypedDict, total=False):
    question: Required[str]
    queries: list[str]
    passages: list[str]
    urls: list[str]
    answer: Answer | None
    verified: list[bool]
    feedback: str
    generations: int
    status: Literal["answered", "unanswerable"]


Route = Literal["done", "regenerate", "reformulate", "give_up"]


def route_after_verify(
    state: RagState, max_gen: int = MAX_GENERATIONS, regenerate: bool = True
) -> Route:
    can_retry = state.get("generations", 0) < max_gen
    answer = state.get("answer")

    if answer is not None and not answer.answerable:
        return "reformulate" if can_retry else "give_up"

    if answer is None or not answer.claims:
        return "regenerate" if can_retry else "give_up"

    verified = state.get("verified", [])
    if verified and all(verified):
        return "done"

    return "regenerate" if regenerate and can_retry else "done"


def retrieve_node(state: RagState, *, search: Callable) -> dict:
    queries = state.get("queries") or [state["question"]]
    passages, urls = search(queries)
    return {"queries": queries, "passages": passages, "urls": urls}


def generate_node(
    state: RagState, *, generate: Runnable[dict[str, Any], Answer]
) -> dict:
    question, passages, feedback, generations = (
        state["question"],
        state.get("passages", None),
        state.get("feedback", ""),
        state.get("generations", 0) + 1,
    )

    answer: Answer | None = None
    if not passages:
        return {"answer": answer, "generations": generations}

    try:
        answer: Answer | None = generate.invoke(
            {"question": question, "passages": passages, "feedback": feedback}
        )
    except (ValidationError, OutputParserException):
        pass
    return {"answer": answer, "generations": generations}


def verify_node(state: RagState) -> dict:
    answer, passages = state.get("answer"), state.get("passages", [])
    if answer is None:
        return {"verified": []}
    return {"verified": verified_flags(answer.claims, passages)}


def feedback_node(state: RagState) -> dict:
    answer = state.get("answer")
    if answer is None:
        return {}

    verified = state.get("verified", [])
    flags = verified + [False] * (len(answer.claims) - len(verified))

    not_verified = [
        f'- passage {claim.passage}: "{claim.quote}"'
        for claim, flag in zip(answer.claims, flags)
        if not flag
    ]
    if not not_verified:
        return {"feedback": ""}

    feedback = (
        "\n\nThese quotes from your previous answer were not found word for "
        "word in the passage you cited. Copy each quote exactly from its "
        "passage, character for character:\n" + "\n".join(not_verified)
    )
    return {"feedback": feedback}


def reformulate_node(state: RagState, *, reformulate: Callable) -> dict:
    question = state["question"]
    queries = reformulate(question) or [question]
    return {"queries": queries, "feedback": ""}


def finish_node(state: RagState) -> dict:
    answer: Answer | None = state.get("answer")
    if answer is None or not answer.answerable or not answer.claims:
        return {"status": "unanswerable"}

    return {"status": "answered"}


def build_graph(
    search: Callable,
    generate: Runnable[dict[str, Any], Answer],
    reformulate: Callable,
    *,
    max_generations=MAX_GENERATIONS,
    regenerate=True,
):
    builder = StateGraph(RagState)

    builder.add_node("retrieve", partial(retrieve_node, search=search))
    builder.add_node("generate", partial(generate_node, generate=generate))
    builder.add_node("verify", verify_node)
    builder.add_node("feedback", feedback_node)
    builder.add_node("reformulate", partial(reformulate_node, reformulate=reformulate))
    builder.add_node("finish", finish_node)

    builder.add_edge("generate", "verify")
    builder.add_conditional_edges(
        "verify",
        partial(route_after_verify, max_gen=max_generations, regenerate=regenerate),
        {
            "done": "finish",
            "give_up": "finish",
            "regenerate": "feedback",
            "reformulate": "reformulate",
        },
    )
    builder.add_edge("feedback", "generate")
    builder.add_edge("retrieve", "generate")
    builder.add_edge("reformulate", "retrieve")
    builder.add_edge(START, "retrieve")
    builder.add_edge("finish", END)

    return builder.compile()
