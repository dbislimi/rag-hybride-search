import json
import time
from typing import Any

import pandas as pd
from langchain_core.exceptions import OutputParserException
from langchain_core.runnables import Runnable
from pydantic import ValidationError
from tqdm import tqdm

from evaluation import DATASET_DIR
from evaluation.answers.build_passages import load_sample
from generation.chain import build_generation_chain
from generation.models import Answer
from retrieval.retrievers import load_corpus

ANSWERS_PATH = DATASET_DIR / "answers.parquet"

def generate(
    query_id: str,
    question: str,
    texts: list[str],
    chain: Runnable[dict[str, Any], Answer],
) -> dict:
    result = {"query-id": query_id, "answerable": None, "claims": "[]", "error": None}
    start = time.perf_counter()
    try:
        answer = chain.invoke({"question": question, "passages": texts, "feedback": ""})
    except (ValidationError, OutputParserException) as e:
        result["error"] = repr(e)
    else:
        result["answerable"] = answer.answerable
        result["claims"] = json.dumps([claim.model_dump() for claim in answer.claims])
    result["generate_s"] = time.perf_counter() - start
    return result


def load_answers() -> list[dict]:
    if not ANSWERS_PATH.exists():
        return []
    return pd.read_parquet(ANSWERS_PATH).to_dict("records")


def save_answers(answers: list[dict]) -> None:
    temporary = ANSWERS_PATH.with_suffix(".tmp")
    pd.DataFrame(answers).to_parquet(temporary, index=False)
    temporary.replace(ANSWERS_PATH)


if __name__ == "__main__":
    corpus_by_id = load_corpus().set_index("_id")
    passages = pd.read_parquet(DATASET_DIR / "passages.parquet")
    sample = load_sample()
    chain = build_generation_chain()

    answers = load_answers()
    done = [answer["query-id"] for answer in answers]
    pending = sample[~sample["_id"].isin(done)]

    if not pending.empty:
        generate("", "What is a list?", ["A list is a mutable sequence."], chain)
    for query_id, question in tqdm(
        zip(pending["_id"], pending["text"]), desc="Generating", total=len(pending)
    ):
        rows = passages[passages["query-id"] == query_id].sort_values("rank")
        texts = corpus_by_id.loc[rows["chunk-id"], "text"].tolist()
        answers.append(generate(query_id, question, texts, chain))
        save_answers(answers)

    print(pd.DataFrame(answers)["answerable"].value_counts(dropna=False))
