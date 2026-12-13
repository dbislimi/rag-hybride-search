from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from langchain_core.exceptions import OutputParserException
from langchain_core.runnables import RunnableLambda
from openai import APIConnectionError
from pandas import DataFrame

from api.main import Resources, app, get_resources
from generation.models import Answer, Claim

PASSAGE = "Lists are mutable sequences. They can be changed after creation."
URL = "https://docs.python.org/3.12/library/stdtypes.html#lists"

fake_answer = Answer(
    answerable=True,
    claims=[
        Claim(
            text="A list can be modified.",
            quote="Lists are mutable sequences.",
            passage=1,
        )
    ],
)
fake_chain = RunnableLambda(lambda _: fake_answer)


def fake_resources(chain=fake_chain) -> Resources:
    return Resources(
        corpus_by_id=MagicMock(), bm25=MagicMock(), dense=MagicMock(), chain=chain
    )


def fake_retrieve(*args, **kwargs) -> DataFrame:
    return DataFrame({"text": [PASSAGE], "source": [URL]})


app.dependency_overrides[get_resources] = fake_resources
client = TestClient(app)


def test_health_ok():
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize("query", ["", "     ", "a" * 501])
def test_status_422(query):
    response = client.post("/ask", json={"question": query})

    assert response.status_code == 422


def ask_with(monkeypatch, chain):
    """Call /ask with a fake retrieval and the given chain."""
    monkeypatch.setattr("api.main.retrieve_passages", fake_retrieve)
    monkeypatch.setitem(
        app.dependency_overrides, get_resources, lambda: fake_resources(chain)
    )
    return client.post("/ask", json={"question": "Can a list change?"})


def failing_chain(error: Exception) -> RunnableLambda:
    def fail(_):
        raise error

    return RunnableLambda(fail)


def test_ask_ok(monkeypatch):
    response = ask_with(monkeypatch, fake_chain)

    assert response.status_code == 200
    assert response.json() == {
        "answerable": True,
        "text": "A list can be modified. [1]",
        "sources": [{"quote": "Lists are mutable sequences.", "url": URL}],
    }


def test_ask_unanswerable(monkeypatch):
    chain = RunnableLambda(lambda _: Answer(answerable=False))

    response = ask_with(monkeypatch, chain)

    assert response.status_code == 200
    assert response.json() == {"answerable": False, "text": "", "sources": []}


def test_ask_invented_quote_has_no_source(monkeypatch):
    claim = Claim(text="A list is frozen.", quote="Lists are immutable.", passage=1)
    chain = RunnableLambda(lambda _: Answer(answerable=True, claims=[claim]))

    response = ask_with(monkeypatch, chain)

    assert response.status_code == 200
    assert response.json() == {
        "answerable": True,
        "text": "A list is frozen. [Not verified]",
        "sources": [],
    }


@pytest.mark.parametrize(
    "error, status_code",
    [
        (APIConnectionError(request=MagicMock()), 503),
        (OutputParserException("bad output"), 502),
    ],
)
def test_ask_llm_errors(monkeypatch, error, status_code):
    response = ask_with(monkeypatch, failing_chain(error))

    assert response.status_code == status_code


def test_ask_retrieval_unavailable(monkeypatch):
    def unreachable_server(*args, **kwargs):
        raise APIConnectionError(request=MagicMock())

    monkeypatch.setattr("api.main.retrieve_passages", unreachable_server)

    response = client.post("/ask", json={"question": "Can a list change?"})

    assert response.status_code == 503
    assert response.json() == {"detail": "LLM server is unavailable."}
