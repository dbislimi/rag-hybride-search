import pandas as pd
from openai import OpenAI
from pydantic import ValidationError

from generation.models import Answer, Claim
from generation.verify import is_verified
from retrieval.reranker import search_reranked
from retrieval.retrievers import BM25Retriever, DenseRetriever, load_corpus

CLIENT = OpenAI(api_key="ollama", base_url="http://localhost:11434/v1")
MODEL = "qwen3.5:4b-16k"
MAX_QUERY_CHARS = 500

SYSTEM_PROMPT = """You answer questions about Python 3.12 using only the passages in the user message.

Return a list of claims. Each claim has:
- text: one sentence of your answer, in your own words. The copy of the passage goes in quote, never here.
- passage: the id of the passage that supports this sentence.
- quote: the words from that passage that prove it.

Rules:
- Copy each quote character for character from one passage. Do not rephrase, fix, shorten with "..." or merge two places.
- Keep each quote short: one sentence or one line.
- Use only what the passages say, never your own knowledge.
- Write between 1 and 4 claims. Read all passages first. The text fields, read one after the other, must form one natural paragraph: first the general idea, then the details, each sentence following from the previous one with linking words.
- If the passages do not answer the question, set answerable to false and claims to [].
"""


def retrieve_passages(query: str, bm25, dense, corpus_by_id, k: int = 5) -> pd.DataFrame:
    results = search_reranked(
        query, bm25, dense, corpus_by_id, k=k
    )
    return corpus_by_id.loc[[doc_id for doc_id, _ in results],["text", "source"]]


def build_user_prompt(query: str, passages: list[str]):
    blocks = "\n\n".join(
        f"<passage id={i}>\n{text}\n</passage>"
        for i, text in enumerate(passages, start=1)
    )
    return f"{blocks}\n\nQuestion: {query}"


def generate_answer(user_prompt: str):
    try:
        response = CLIENT.responses.parse(
            model=MODEL,
            input=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            text_format=Answer,
            temperature=0,
            reasoning={"effort": "none"},
        )
    except ValidationError as e:
        print(f"Invalide answer: {e}")
        return None
    return response.output_parsed


def print_answer(claims: list[Claim], texts: list[str], urls: list[str]):
    sentences: list[str] = []
    sources: list[tuple[str, str]] = []
    for claim in claims:
        if not is_verified(claim, texts):
            sentences.append(f"{claim.text} [Not verified]")
            continue
        sources.append((claim.quote.strip().strip('"'), urls[claim.passage - 1]))
        sentences.append(f"{claim.text} [{len(sources)}]")

    print(" ".join(sentences))
    print()
    for n, (quote, url) in enumerate(sources, start=1):
        print(f'[{n}] "{quote}"\n    {url}')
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

    while True:
        query = read_query()
        if query is None:
            return
        passages = retrieve_passages(query, bm25, dense, corpus_by_id)
        texts = passages["text"].tolist()

        answer = generate_answer(build_user_prompt(query, texts))
        if answer is None:
            continue
        if not answer.answerable:
            print("Not answerable.")
            continue

        print_answer(answer.claims, texts, passages["source"].tolist())


if __name__ == "__main__":
    main()
