from typing import Literal, cast

import pandas as pd
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable
from pydantic import BaseModel

from generation.chain import BASE_URL, MODEL, build_llm
from retrieval.retrievers import load_parquet
from evaluation.build_judge_pairs import OUTPUT_DIR

class Judgment(BaseModel):
    reason: str
    score: Literal[0, 1, 2]


JUDGE_SYSTEM = """You judge whether one section of the Python 3.12 documentation answers a developer's question.

The user message contains the question, then the section. The first line of the section is its path: module > section > subsection.

Imagine a developer who reads only this section. Could they solve their problem with it?
Judge only what the section says. Do not use your own knowledge of Python to fill gaps.

Scores:
- 2: the section alone lets the developer do what they asked. Every detail does not need to be covered, but the need is met.
- 1: the section helps but is not enough. For example: it presents the right tool but not the specific point asked; it answers a related but different question; or the question has several parts and the section covers only some of them.
- 0: the section does not help answer the question. Sharing the module name or a keyword with the question is not enough for a 1.

If you hesitate between two scores, choose the lower one.

In reason, write one or two sentences, before choosing the score: what the section covers, and what is missing for the question, if anything.

Examples:

Question: How do I read a CSV file into a list of dictionaries in Python?
Section path: csv — CSV File Reading and Writing > Module Contents
The section describes DictReader, which maps each row to a dict keyed by the header row, with a short example.
reason: The section presents the reader that returns each row as a dictionary and shows how to use it. score: 2

Question: How can I make a ZIP archive of a folder and exclude some files?
Section path: shutil — High-level file operations > Archiving operations
The section explains how to create an archive from a directory, but says nothing about excluding files.
reason: The section shows how to archive a whole folder but not how to leave some files out. score: 1

Question: How do I set a timeout on an HTTP request in Python?
Section path: socket — Low-level networking interface > Socket families
The section lists the address families supported by sockets.
reason: The section is about address families; it says nothing about timeouts or HTTP requests. score: 0
"""

JUDGE_PROMPT = ChatPromptTemplate.from_messages(
    [
        ("system", JUDGE_SYSTEM),
        ("human", "Question: {question}\n\nDocument:\n{document}"),
    ]
)


def build_judge_chain(
    model: str = MODEL, base_url: str = BASE_URL
) -> Runnable[dict[str, str], Judgment]:
    structured_llm = build_llm(model, base_url).with_structured_output(Judgment)
    chain = JUDGE_PROMPT | structured_llm
    return cast(Runnable[dict[str, str], Judgment], chain)


def score_pairs(pairs: pd.DataFrame, judge: Runnable[dict[str,str], Judgment]) -> pd.DataFrame:
    rows = []
    results = judge.batch([{"question": q, "document": d} for q, d in zip(pairs["question"], pairs["document"])], return_exceptions=True,  config={"max_concurrency": 1})
    for pair_id, result in zip(pairs["pair_id"], results):
        if isinstance(result, Exception):
            rows.append({
                "pair_id": pair_id,
                "judge_score": None,
                "judge_reason": repr(result)
            })
            continue
        rows.append({
            "pair_id": pair_id,
            "judge_score": result.score,
            "judge_reason": result.reason
        })
    failures = [row["pair_id"] for row in rows if row["judge_score"] == None]
    if failures:
        print(f"{len(failures)} judgment failed: {failures}")
    return pd.DataFrame(rows)


if __name__ == "__main__":
    judge = build_judge_chain()
    pairs = pd.read_parquet(OUTPUT_DIR / "pairs.parquet")
    scores = score_pairs(pairs, judge)
    scores.to_csv(OUTPUT_DIR / "judge_scores.csv", index=False, encoding="utf-8")


