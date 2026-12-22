import re

import pandas as pd
from langchain_core.runnables import Runnable
from tqdm import tqdm

from evaluation import DATASET_DIR
from evaluation.builders.build_queries_sample import SAMPLE_PATH
from evaluation.builders.common import (
    QueryOutput,
    Stripped,
    build_query_chain,
    get_completion,
)

CANDIDATES_PATH = DATASET_DIR / "paraphrase_candidates.parquet"
SAVE_EVERY = 10
MAX_QUESTION_WORDS = 25

PARAPHRASE_SYSTEM_PROMPT = """You write search queries to evaluate a search engine over the Python documentation.
The user message is one documentation section. Its first line is the path: module > section > subsection.
Write the question a developer would type before finding this section.

Rules:
- Target what the last part of the path covers, as a whole. Do not ask about the module in general.
- Name the module or technology, so the question makes sense on its own.
- Describe the need in everyday words. Do not reuse function, method, class or parameter names from the section.
- Ask a how, what, which or why question, never a yes/no question.
- Ask about the typical use, not an exception, an edge case or a version change.
- Under 20 words.
- Set answerable to true and write the question. Only when the section is just a title, a table of contents or a list of links, set answerable to false and question to "".

Examples:
Path: json — JSON encoder and decoder > Basic Usage
Bad: What does the json module do?  (too broad)
Bad: What does json.dumps return?  (reuses a function name)
Good: How do I turn Python objects into JSON text and read them back?

Path: shutil — High-level file operations > Archiving operations
Bad: Does make_archive raise an error?  (yes/no, edge case)
Good: How can I compress a whole folder into a zip file with shutil?
"""


class ParaphraseQuery(QueryOutput):
    question: Stripped


def build_paraphrase_chain() -> Runnable[dict[str, str], ParaphraseQuery]:
    return build_query_chain(PARAPHRASE_SYSTEM_PROMPT, ParaphraseQuery)


def is_short(question: str) -> bool:
    return len(question.split()) <= MAX_QUESTION_WORDS


def is_code_like(word: str) -> bool:
    return "_" in word or "." in word or re.search(r"[a-z][A-Z][a-z]|[A-Z]{2,}[a-z]{2,}", word) is not None


def reuses_identifier(question: str, document: str) -> bool:
    path, _, body = document.partition("\n")
    module = path.split(" > ")[0]
    words = {word.strip(".") for word in re.findall(r"[A-Za-z_][\w.]*", question)}
    return any(is_code_like(w) and w in body and w not in module for w in words)


def rejection_reason(query: ParaphraseQuery | None, document: str) -> str | None:
    if query is None:
        return "invalid"
    if not query.answerable:
        return "unanswerable"
    if not is_short(query.question):
        return "too_long"
    if reuses_identifier(query.question, document):
        return "reuses_identifier"
    return None


def build_row(
    unit_id: str,
    document: str,
    chain: Runnable[dict[str, str], ParaphraseQuery],
) -> dict[str, str]:
    query = get_completion(document, chain)
    return {
        "unit_id": unit_id,
        "question": query.question if query else "",
        "status": rejection_reason(query, document) or "ok",
    }


def load_rows() -> list[dict[str, str]]:
    if not CANDIDATES_PATH.exists():
        return []
    return pd.read_parquet(CANDIDATES_PATH).to_dict("records")


def save_rows(rows: list[dict[str, str]]) -> None:
    pd.DataFrame(rows).to_parquet(CANDIDATES_PATH, index=False)


def main() -> None:
    sample = pd.read_parquet(SAMPLE_PATH)
    rows = load_rows()
    done = {row["unit_id"] for row in rows}
    todo = sample[~sample["parent_id"].isin(done)]
    chain = build_paraphrase_chain()

    for unit_id, text in tqdm(
        zip(todo["parent_id"], todo["text"]),
        total=len(todo),
        desc="Generating paraphrase queries",
    ):
        rows.append(build_row(unit_id, text, chain))
        if len(rows) % SAVE_EVERY == 0:
            save_rows(rows)
    save_rows(rows)


if __name__ == "__main__":
    main()
