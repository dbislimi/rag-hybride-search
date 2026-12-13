import pandas as pd
from langchain_core.exceptions import OutputParserException
from pydantic import ValidationError

from generation.chain import build_generation_chain
from generation.formatting import format_answer
from generation.models import Claim
from retrieval.reranker import get_reranker, search_reranked
from retrieval.retrievers import BM25Retriever, DenseRetriever, load_corpus

MAX_QUERY_CHARS = 500


def retrieve_passages(
    query: str, bm25, dense, corpus_by_id, k: int = 5
) -> pd.DataFrame:
    results = search_reranked(query, bm25, dense, corpus_by_id, k=k)
    return corpus_by_id.loc[[doc_id for doc_id, _ in results], ["text", "source"]]


def print_answer(claims: list[Claim], texts: list[str], urls: list[str]):
    formatted_answer = format_answer(claims, texts, urls)

    print(formatted_answer.text)
    print()
    for i, source in enumerate(formatted_answer.sources, start=1):
        print(f"[{i}] '{source.quote}'\n\t{source.url}")
    print()


def read_query() -> str | None:
    try:
        query = input("You: ").strip()
        print()
    except (EOFError, KeyboardInterrupt):
        print()
        return None
    if not query:
        print("Empty question.")
        return None
    if len(query) > MAX_QUERY_CHARS:
        print(f"Question too long (max {MAX_QUERY_CHARS} characters).")
        return None
    return query


def main():
    corpus_by_id = load_corpus().set_index("_id")
    bm25, dense = BM25Retriever(), DenseRetriever()
    get_reranker()  # load the model at startup, not on the first question.
    chain = build_generation_chain()

    while True:
        query = read_query()
        if query is None:
            return

        passages = retrieve_passages(query, bm25, dense, corpus_by_id)
        texts = passages["text"].tolist()

        try:
            answer = chain.invoke(
                {"question": query, "passages": texts, "feedback": ""}
            )
        except (ValidationError, OutputParserException) as e:
            print(f"Error: {e}")
            continue

        if not answer.answerable:
            print("Not answerable.")
            continue

        print_answer(answer.claims, texts, passages["source"].tolist())


if __name__ == "__main__":
    main()
