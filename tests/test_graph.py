from collections.abc import Callable

import pytest
from langchain_core.exceptions import OutputParserException
from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import ValidationError

from generation.graph import (
    MAX_GENERATIONS,
    RagState,
    build_graph,
    feedback_node,
    finish_node,
    generate_node,
    reformulate_node,
    retrieve_node,
    route_after_verify,
    verify_node,
)
from generation.models import Answer, Claim


def make_claim(passage: int = 1) -> Claim:
    return Claim(text="Some claim.", quote="some quote", passage=passage)


def make_state(
    *,
    answer: Answer | None,
    verified: list[bool],
    generations: int,
) -> RagState:
    return {"answer": answer, "verified": verified, "generations": generations}


# ---------------------------------------------------------------------------
# route_after_verify
# ---------------------------------------------------------------------------


def test_route_done_when_all_verified():
    state = make_state(
        answer=Answer(answerable=True, claims=[make_claim(), make_claim(2)]),
        verified=[True, True],
        generations=1,
    )
    assert route_after_verify(state, MAX_GENERATIONS, True) == "done"


def test_route_regenerate_when_some_unverified_and_budget_left():
    state = make_state(
        answer=Answer(answerable=True, claims=[make_claim(), make_claim(2)]),
        verified=[True, False],
        generations=1,
    )
    assert route_after_verify(state, MAX_GENERATIONS, True) == "regenerate"


def test_route_done_with_unverified_when_budget_exhausted():
    # The "[Not verified]" mark is handled at display time.
    state = make_state(
        answer=Answer(answerable=True, claims=[make_claim(), make_claim(2)]),
        verified=[True, False],
        generations=MAX_GENERATIONS,
    )
    assert route_after_verify(state, MAX_GENERATIONS, True) == "done"


def test_route_reformulate_when_unanswerable():
    state = make_state(
        answer=Answer(answerable=False, claims=[]),
        verified=[],
        generations=1,
    )
    assert route_after_verify(state, MAX_GENERATIONS, True) == "reformulate"


def test_route_give_up_when_unanswerable_and_budget_exhausted():
    state = make_state(
        answer=Answer(answerable=False, claims=[]),
        verified=[],
        generations=MAX_GENERATIONS,
    )
    assert route_after_verify(state, MAX_GENERATIONS, True) == "give_up"


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


def test_route_regenerate_when_generation_failed_and_budget_left():
    # answer is None: the LLM call raised. A failed attempt, not a crash.
    state = make_state(answer=None, verified=[], generations=1)
    assert route_after_verify(state, MAX_GENERATIONS, True) == "regenerate"


def test_route_give_up_when_generation_failed_and_budget_exhausted():
    state = make_state(answer=None, verified=[], generations=MAX_GENERATIONS)
    assert route_after_verify(state, MAX_GENERATIONS, True) == "give_up"


def test_route_never_regenerates_when_regenerate_is_off():
    state = make_state(
        answer=Answer(answerable=True, claims=[make_claim(), make_claim(2)]),
        verified=[True, False],
        generations=1,
    )
    assert route_after_verify(state, MAX_GENERATIONS, False) == "done"


def test_route_still_reformulates_when_regenerate_is_off():
    # The flag only disables the quote-correction loop, not the other branches.
    state = make_state(
        answer=Answer(answerable=False, claims=[]),
        verified=[],
        generations=1,
    )
    assert route_after_verify(state, MAX_GENERATIONS, False) == "reformulate"


def test_route_answerable_with_no_claims_counts_as_failed_generation():
    # all([]) is True: without a dedicated check this would wrongly be "done".
    state = make_state(
        answer=Answer(answerable=True, claims=[]),
        verified=[],
        generations=1,
    )
    assert route_after_verify(state, MAX_GENERATIONS, True) == "regenerate"


def test_route_claims_without_verification_flags_are_not_trusted():
    # Claims but empty `verified`: never report "done" as if verified.
    state = make_state(
        answer=Answer(answerable=True, claims=[make_claim()]),
        verified=[],
        generations=1,
    )
    assert route_after_verify(state, MAX_GENERATIONS, True) == "regenerate"


def test_route_empty_state_does_not_raise():
    assert route_after_verify({}, MAX_GENERATIONS, True) == "regenerate"


# ---------------------------------------------------------------------------
# build_graph: fakes
#
# build_graph(search, generate, reformulate, *, max_generations=2, regenerate=True)
#   search(queries: list[str]) -> (passages: list[str], urls: list[str])
#   generate: a Runnable called with {"question", "passages", "feedback"}
#   reformulate(question: str) -> list[str]
# ---------------------------------------------------------------------------

PASSAGE = "A context manager is an object that defines the runtime context."
URL = "https://docs.python.org/3.12/reference/datamodel.html#context-managers"


def verified_claim() -> Claim:
    # The quote is an exact substring of PASSAGE: verify must accept it.
    return Claim(
        text="A context manager defines a runtime context.",
        quote="defines the runtime context",
        passage=1,
    )


def unverified_claim() -> Claim:
    # The quote does not appear in PASSAGE: verify must reject it.
    return Claim(text="It closes files.", quote="closes every file", passage=1)


def fake_search(queries: list[str]) -> tuple[list[str], list[str]]:
    return [PASSAGE], [URL]


def make_generate(*outcomes: Answer | Exception) -> tuple[Runnable, list[dict]]:
    """A fake generation chain.

    Each call consumes the next outcome: an Answer is returned, an Exception
    is raised. Every input is recorded in `calls` (use it to check the
    feedback sent on a retry, or to count LLM calls).
    """
    queue = list(outcomes)
    calls: list[dict] = []

    def run(inputs: dict) -> Answer:
        calls.append(inputs)
        outcome = queue.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    return RunnableLambda(run), calls


def fail_reformulate(question: str) -> list[str]:
    raise AssertionError("reformulate must not be called in this scenario")


def make_search() -> tuple[Callable, list[list[str]]]:
    """Like fake_search, but records the queries of each call."""
    calls: list[list[str]] = []

    def search(queries: list[str]) -> tuple[list[str], list[str]]:
        calls.append(queries)
        return [PASSAGE], [URL]

    return search, calls


def make_reformulate(result: list[str]) -> tuple[Callable, list[str]]:
    """A fake reformulate that returns `result` and records the questions."""
    calls: list[str] = []

    def reformulate(question: str) -> list[str]:
        calls.append(question)
        return result

    return reformulate, calls


# ---------------------------------------------------------------------------
# retrieve_node (tested alone, without building the graph)
# ---------------------------------------------------------------------------


def test_retrieve_node_defaults_to_the_question():
    # First turn: the state has no `queries` yet.
    result = retrieve_node({"question": "q"}, search=fake_search)

    assert result == {"queries": ["q"], "passages": [PASSAGE], "urls": [URL]}


def test_retrieve_node_uses_existing_queries():
    # After a reformulation, `queries` is already in the state: use it as is.
    search, search_calls = make_search()
    state: RagState = {"question": "q", "queries": ["q", "rewritten"]}

    result = retrieve_node(state, search=search)

    assert search_calls == [["q", "rewritten"]]
    assert result["queries"] == ["q", "rewritten"]


def test_retrieve_node_ignores_empty_queries():
    # An empty list must not reach `search`: fall back on the question.
    search, search_calls = make_search()

    retrieve_node({"question": "q", "queries": []}, search=search)

    assert search_calls == [["q"]]


# ---------------------------------------------------------------------------
# generate_node (tested alone, without building the graph)
#
# generate_node(state, *, generate) -> dict
#   calls generate.invoke({"question", "passages", "feedback"})
#   returns {"answer": Answer | None, "generations": previous + 1}
# ---------------------------------------------------------------------------


def make_validation_error() -> ValidationError:
    """A real pydantic ValidationError, as the structured output can raise."""
    try:
        Answer.model_validate({"answerable": "not a bool"})
    except ValidationError as error:
        return error
    raise AssertionError("Answer should have rejected this payload")


def test_generate_node_calls_the_chain_and_returns_the_answer():
    answer = Answer(answerable=True, claims=[verified_claim()])
    generate, calls = make_generate(answer)
    state: RagState = {
        "question": "q",
        "passages": [PASSAGE],
        "feedback": "\n\nfix it",
    }

    result = generate_node(state, generate=generate)

    assert calls == [
        {"question": "q", "passages": [PASSAGE], "feedback": "\n\nfix it"}
    ]
    assert result == {"answer": answer, "generations": 1}


def test_generate_node_defaults_to_an_empty_feedback():
    # First attempt: the state has no `feedback` yet, the prompt expects "".
    generate, calls = make_generate(Answer(answerable=False))

    generate_node({"question": "q", "passages": [PASSAGE]}, generate=generate)

    assert calls[0]["feedback"] == ""


def test_generate_node_increments_the_attempt_counter():
    generate, _ = make_generate(Answer(answerable=False))
    state: RagState = {"question": "q", "passages": [PASSAGE], "generations": 1}

    result = generate_node(state, generate=generate)

    assert result["generations"] == 2


@pytest.mark.parametrize(
    "error",
    [OutputParserException("bad output"), make_validation_error()],
    ids=["parser-error", "validation-error"],
)
def test_generate_node_turns_invalid_output_into_a_failed_attempt(error):
    # No crash: answer is None and the attempt still counts, so the router
    # can decide to retry or give up.
    generate, calls = make_generate(error)
    state: RagState = {"question": "q", "passages": [PASSAGE], "generations": 1}

    result = generate_node(state, generate=generate)

    assert len(calls) == 1
    assert result == {"answer": None, "generations": 2}


@pytest.mark.parametrize(
    "state",
    [
        {"question": "q"},
        {"question": "q", "passages": []},
    ],
    ids=["no-passages-key", "empty-passages"],
)
def test_generate_node_without_passages_does_not_call_the_llm(state: RagState):
    generate, calls = make_generate()  # no outcome: any call would fail

    result = generate_node(state, generate=generate)

    assert calls == []
    assert result == {"answer": None, "generations": 1}


def test_generate_node_does_not_swallow_unexpected_errors():
    # Only invalid model output is a "failed attempt". An unreachable server
    # must reach the API, which turns it into a 503.
    generate, _ = make_generate(ConnectionError("ollama is down"))

    with pytest.raises(ConnectionError):
        generate_node({"question": "q", "passages": [PASSAGE]}, generate=generate)


# ---------------------------------------------------------------------------
# verify_node (tested alone, without building the graph)
#
# verify_node(state) -> dict
#   returns {"verified": [one bool per claim, in the same order]}
# ---------------------------------------------------------------------------


def test_verify_node_all_verified():
    state: RagState = {
        "question": "q",
        "passages": [PASSAGE],
        "answer": Answer(answerable=True, claims=[verified_claim()]),
    }

    assert verify_node(state) == {"verified": [True]}


def test_verify_node_unverified():
    state: RagState = {
        "question": "q",
        "passages": [PASSAGE],
        "answer": Answer(answerable=True, claims=[unverified_claim()]),
    }

    assert verify_node(state) == {"verified": [False]}


def test_verify_node_keeps_the_order_of_the_claims():
    state: RagState = {
        "question": "q",
        "passages": [PASSAGE],
        "answer": Answer(
            answerable=True, claims=[verified_claim(), unverified_claim()]
        ),
    }

    assert verify_node(state) == {"verified": [True, False]}


def test_verify_node_without_answer():
    # The generation failed: nothing to verify, and no AttributeError on None.
    state: RagState = {"question": "q", "passages": [PASSAGE], "answer": None}

    assert verify_node(state) == {"verified": []}


def test_verify_node_unanswerable_answer_has_no_flags():
    state: RagState = {
        "question": "q",
        "passages": [PASSAGE],
        "answer": Answer(answerable=False),
    }

    assert verify_node(state) == {"verified": []}


@pytest.mark.parametrize("passage", [0, 7, -1])
def test_verify_node_out_of_range_passage_is_never_verified(passage: int):
    claim = Claim(
        text="A context manager defines a runtime context.",
        quote="defines the runtime context",
        passage=passage,
    )
    state: RagState = {
        "question": "q",
        "passages": [PASSAGE],
        "answer": Answer(answerable=True, claims=[claim]),
    }

    assert verify_node(state) == {"verified": [False]}


def test_verify_node_without_passages_verifies_nothing():
    state: RagState = {
        "question": "q",
        "answer": Answer(answerable=True, claims=[verified_claim()]),
    }

    assert verify_node(state) == {"verified": [False]}


# ---------------------------------------------------------------------------
# feedback_node (tested alone, without building the graph)
#
# feedback_node(state) -> dict
#   returns {"feedback": str}, appended to the prompt right after the question
#   (the prompt ends with "Question: {question}{feedback}").
#   With temperature=0, retrying the same prompt gives the same answer: the
#   feedback is what makes a retry useful.
# ---------------------------------------------------------------------------


def test_feedback_node_lists_the_rejected_quote_and_its_passage_number():
    rejected = Claim(text="It closes files.", quote="closes every file", passage=3)
    state: RagState = {
        "question": "q",
        "passages": [PASSAGE],
        "answer": Answer(answerable=True, claims=[verified_claim(), rejected]),
        "verified": [True, False],
    }

    feedback = feedback_node(state)["feedback"]

    assert "closes every file" in feedback
    assert "3" in feedback


def test_feedback_node_does_not_list_verified_quotes():
    state: RagState = {
        "question": "q",
        "passages": [PASSAGE],
        "answer": Answer(
            answerable=True, claims=[verified_claim(), unverified_claim()]
        ),
        "verified": [True, False],
    }

    feedback = feedback_node(state)["feedback"]

    assert "defines the runtime context" not in feedback


def test_feedback_node_starts_with_a_blank_line():
    # Otherwise the feedback sticks to the end of the question.
    state: RagState = {
        "question": "q",
        "passages": [PASSAGE],
        "answer": Answer(answerable=True, claims=[unverified_claim()]),
        "verified": [False],
    }

    assert feedback_node(state)["feedback"].startswith("\n\n")


def test_feedback_node_without_answer_leaves_the_state_untouched():
    # The generation failed (invalid output): there is no quote to talk about.
    # An empty update keeps any earlier feedback instead of overwriting it.
    state: RagState = {"question": "q", "passages": [PASSAGE], "answer": None}

    assert feedback_node(state) == {}


def test_feedback_node_explains_what_the_list_means():
    # A bare list of quotes means nothing to the model: there must be an
    # instruction before it.
    state: RagState = {
        "question": "q",
        "passages": [PASSAGE],
        "answer": Answer(answerable=True, claims=[unverified_claim()]),
        "verified": [False],
    }

    feedback = feedback_node(state)["feedback"]

    assert feedback.index("exactly") < feedback.index("closes every file")


def test_feedback_node_with_nothing_rejected_has_no_feedback():
    state: RagState = {
        "question": "q",
        "passages": [PASSAGE],
        "answer": Answer(answerable=True, claims=[verified_claim()]),
        "verified": [True],
    }

    assert feedback_node(state) == {"feedback": ""}


def test_feedback_node_with_more_flags_than_claims_does_not_raise():
    # Should not happen (verify_node returns one flag per claim), but a
    # mismatch must never crash the graph.
    state: RagState = {
        "question": "q",
        "passages": [PASSAGE],
        "answer": Answer(answerable=True, claims=[unverified_claim()]),
        "verified": [False, False, True],
    }

    assert "closes every file" in feedback_node(state)["feedback"]


def test_feedback_node_without_flags_treats_claims_as_rejected():
    # `verified` missing: never assume a claim was verified.
    state: RagState = {
        "question": "q",
        "passages": [PASSAGE],
        "answer": Answer(answerable=True, claims=[unverified_claim()]),
    }

    assert "closes every file" in feedback_node(state)["feedback"]


# ---------------------------------------------------------------------------
# reformulate_node (tested alone, without building the graph)
#
# reformulate_node(state, *, reformulate) -> dict
#   returns {"queries": [...], "feedback": ""}
# ---------------------------------------------------------------------------


def test_reformulate_node_returns_the_new_queries():
    reformulate, calls = make_reformulate(["q", "rewritten"])

    result = reformulate_node({"question": "q"}, reformulate=reformulate)

    assert result["queries"] == ["q", "rewritten"]
    assert calls == ["q"]


def test_reformulate_node_always_starts_from_the_original_question():
    # Even after a first reformulation, the input is the user's question, not
    # the previous rewritten query: rewrites must not drift away from it.
    reformulate, calls = make_reformulate(["q", "another rewrite"])
    state: RagState = {"question": "q", "queries": ["q", "rewritten"]}

    reformulate_node(state, reformulate=reformulate)

    assert calls == ["q"]


def test_reformulate_node_falls_back_on_the_question_when_nothing_comes_back():
    reformulate, _ = make_reformulate([])

    result = reformulate_node({"question": "q"}, reformulate=reformulate)

    assert result["queries"] == ["q"]


def test_reformulate_node_resets_the_feedback():
    # New queries mean new passages: an old feedback refers to passage numbers
    # that no longer exist.
    reformulate, _ = make_reformulate(["q", "rewritten"])
    state: RagState = {"question": "q", "feedback": "\n\npassage 1: 'old'"}

    result = reformulate_node(state, reformulate=reformulate)

    assert result["feedback"] == ""


# ---------------------------------------------------------------------------
# finish_node (tested alone, without building the graph)
#
# finish_node(state) -> {"status": "answered" | "unanswerable"}
# ---------------------------------------------------------------------------


def test_finish_node_answered_when_claims_are_verified():
    state: RagState = {
        "question": "q",
        "answer": Answer(answerable=True, claims=[verified_claim()]),
        "verified": [True],
    }

    assert finish_node(state) == {"status": "answered"}


def test_finish_node_answered_even_with_unverified_claims():
    # Budget exhausted: the answer is shown with its "[Not verified]" marks,
    # not hidden.
    state: RagState = {
        "question": "q",
        "answer": Answer(answerable=True, claims=[unverified_claim()]),
        "verified": [False],
    }

    assert finish_node(state) == {"status": "answered"}


@pytest.mark.parametrize(
    "answer",
    [
        None,
        Answer(answerable=False),
        Answer(answerable=True, claims=[]),
    ],
    ids=["no-answer", "not-answerable", "answerable-without-claims"],
)
def test_finish_node_unanswerable(answer: Answer | None):
    state: RagState = {"question": "q", "answer": answer}

    assert finish_node(state) == {"status": "unanswerable"}


def test_finish_node_without_answer_key_does_not_raise():
    assert finish_node({"question": "q"}) == {"status": "unanswerable"}


# ---------------------------------------------------------------------------
# build_graph: tests (write them one at a time, in this order)
# ---------------------------------------------------------------------------


def test_graph_happy_path():
    # generate returns one verified claim. reformulate must never be called.
    # Expect: status == "answered", generations == 1, verified == [True].
    generate, calls = make_generate(
        Answer(answerable=True, claims=[verified_claim()])
    )
    graph = build_graph(fake_search, generate, fail_reformulate)

    result = graph.invoke({"question": "What is a context manager?"})

    assert result["status"] == "answered"
    assert result["generations"] == 1
    assert result["verified"] == [True]
    assert len(calls) == 1


def test_graph_retries_with_feedback_then_answers():
    # 1st answer has an unverified claim, 2nd is valid.
    # Expect: generations == 2, status == "answered", and the 2nd call to
    # generate received a non-empty `feedback` containing the rejected quote.
    generate, calls = make_generate(
        Answer(answerable=True, claims=[unverified_claim()]),
        Answer(answerable=True, claims=[verified_claim()]),
    )
    graph = build_graph(fake_search, generate, fail_reformulate)

    result = graph.invoke({"question": "What is a context manager?"})

    assert result["status"] == "answered"
    assert result["generations"] == 2
    assert result["verified"] == [True]
    assert calls[0]["feedback"] == ""
    # The prompt ends with "Question: {question}{feedback}": a non-empty
    # feedback must start with a blank line, or it sticks to the question.
    assert calls[1]["feedback"].startswith("\n\n")
    assert "closes every file" in calls[1]["feedback"]


def test_graph_regenerate_off_never_regenerates():
    # build_graph(..., regenerate=False) with an unverified claim.
    # Expect: a single generate call, status "answered", verified == [False].
    generate, calls = make_generate(
        Answer(answerable=True, claims=[unverified_claim()])
    )
    graph = build_graph(
        fake_search, generate, fail_reformulate, regenerate=False
    )

    result = graph.invoke({"question": "What is a context manager?"})

    assert len(calls) == 1
    assert result["status"] == "answered"
    assert result["verified"] == [False]


def test_graph_reformulates_then_answers():
    # 1st answer: answerable=False. 2nd answer: verified claim.
    # reformulate returns e.g. ["original", "rewritten"].
    # Expect: reformulate called once, search called a second time with the
    # new queries, status "answered".
    question = "What is a context manager?"
    search, search_calls = make_search()
    reformulate, reformulate_calls = make_reformulate([question, "rewritten"])
    generate, calls = make_generate(
        Answer(answerable=False),
        Answer(answerable=True, claims=[verified_claim()]),
    )
    graph = build_graph(search, generate, reformulate)

    result = graph.invoke({"question": question})

    assert reformulate_calls == [question]
    assert search_calls == [[question], [question, "rewritten"]]
    assert len(calls) == 2
    assert result["generations"] == 2
    assert result["status"] == "answered"


def test_graph_status_unanswerable_after_two_unanswerable_generations():
    # Two answers with answerable=False.
    # Expect: generations == 2, status == "unanswerable", no 3rd generate call.
    question = "What is the weather today?"
    reformulate, _ = make_reformulate([question, "rewritten"])
    generate, calls = make_generate(
        Answer(answerable=False),
        Answer(answerable=False),
    )
    graph = build_graph(fake_search, generate, reformulate)

    result = graph.invoke({"question": question})

    assert len(calls) == MAX_GENERATIONS
    assert result["generations"] == MAX_GENERATIONS
    assert result["status"] == "unanswerable"


def test_graph_no_passages_does_not_call_llm():
    # search returns ([], []). generate must never be called.
    # Expect: status "unanswerable" (and decide what generations should be).
    def empty_search(queries: list[str]) -> tuple[list[str], list[str]]:
        return [], []

    generate, calls = make_generate()  # no outcome: any call would fail
    reformulate, _ = make_reformulate(["rewritten"])
    graph = build_graph(empty_search, generate, reformulate)

    result = graph.invoke({"question": "What is a context manager?"})

    assert calls == []
    assert result["status"] == "unanswerable"
    # The loop is bounded even though nothing was ever generated.
    assert result["generations"] <= MAX_GENERATIONS


def test_graph_generation_error_counts_as_attempt():
    # 1st outcome: OutputParserException("bad output"), 2nd: a valid Answer.
    # Expect: no exception escapes invoke, generations == 2, status "answered".
    generate, calls = make_generate(
        OutputParserException("bad output"),
        Answer(answerable=True, claims=[verified_claim()]),
    )
    graph = build_graph(fake_search, generate, fail_reformulate)

    result = graph.invoke({"question": "What is a context manager?"})

    assert len(calls) == 2
    assert result["generations"] == 2
    assert result["status"] == "answered"


def test_graph_terminates_when_every_generation_fails():
    # Every attempt raises: the graph must stop after MAX_GENERATIONS, not loop.
    generate, calls = make_generate(
        *[OutputParserException("bad output")] * MAX_GENERATIONS
    )
    graph = build_graph(fake_search, generate, fail_reformulate)

    result = graph.invoke({"question": "What is a context manager?"})

    assert len(calls) == MAX_GENERATIONS
    assert result["generations"] == MAX_GENERATIONS
    assert result["status"] == "unanswerable"


@pytest.mark.parametrize("passage", [0, 7, -1])
def test_graph_out_of_range_passage_never_verified(passage: int):
    # A claim pointing to a passage that does not exist (only 1 passage here).
    # regenerate=False isolates verify: one generation, no retry.
    claim = Claim(
        text="A context manager defines a runtime context.",
        quote="defines the runtime context",
        passage=passage,
    )
    generate, _ = make_generate(Answer(answerable=True, claims=[claim]))
    graph = build_graph(
        fake_search, generate, fail_reformulate, regenerate=False
    )

    result = graph.invoke({"question": "What is a context manager?"})

    assert result["verified"] == [False]
