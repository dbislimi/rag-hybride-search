from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from langchain_core.exceptions import OutputParserException
from langchain_core.runnables import Runnable
from openai import APIConnectionError
from pandas import DataFrame
from pydantic import ValidationError

from api.schemas import AskRequest, AskResponse
from generation.answer import retrieve_passages
from generation.chain import build_generation_chain
from generation.formatting import format_answer
from generation.models import Answer
from retrieval.reranker import get_reranker
from retrieval.retrievers import BM25Retriever, DenseRetriever, load_corpus


@dataclass
class Resources:
    corpus_by_id: DataFrame
    bm25: BM25Retriever
    dense: DenseRetriever
    chain: Runnable[dict[str, Any], Answer]


def get_resources(request: Request) -> Resources:
    return request.app.state.resources


@asynccontextmanager
async def lifespan(app: FastAPI):
    get_reranker()  # load the model at startup, not on the first question.
    app.state.resources = Resources(
        corpus_by_id=load_corpus().set_index("_id"),
        bm25=BM25Retriever(),
        dense=DenseRetriever(),
        chain=build_generation_chain(),
    )
    yield
    print("shutting down")


app = FastAPI(lifespan=lifespan)


@app.exception_handler(APIConnectionError)
def llm_server_unavailable(request: Request, exc: APIConnectionError):
    return JSONResponse(
        status_code=503, content={"detail": "LLM server is unavailable."}
    )


@app.get("/health")
def get_health():
    return {"status": "ok"}


@app.post("/ask", response_model=AskResponse)
def ask(payload: AskRequest, resources: Annotated[Resources, Depends(get_resources)]):
    passages = retrieve_passages(
        payload.question, resources.bm25, resources.dense, resources.corpus_by_id
    )
    texts = passages["text"].to_list()

    try:
        answer: Answer = resources.chain.invoke(
            {"question": payload.question, "passages": texts, "feedback": ""}
        )
    except (ValidationError, OutputParserException) as e:
        raise HTTPException(
            status_code=502, detail="LLM returned an invalid answer."
        ) from e
    if not answer.answerable:
        return AskResponse(answerable=False)

    formatted_answer = format_answer(answer.claims, texts, passages["source"].to_list())
    return AskResponse(
        answerable=True, text=formatted_answer.text, sources=formatted_answer.sources
    )
