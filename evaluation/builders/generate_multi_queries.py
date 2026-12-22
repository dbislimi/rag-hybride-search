import pandas as pd
from langchain_core.runnables import Runnable
from tqdm import tqdm

from evaluation import DATASET_DIR
from evaluation.builders.build_neighbor_pairs import PAIRS_PATH
from evaluation.builders.build_queries_sample import filter_units
from evaluation.builders.common import (
    QueryOutput,
    Stripped,
    build_query_chain,
    get_completion,
)
from evaluation.builders.generate_paraphrase_queries import reuses_identifier
from ingestion.build_corpus import OUT_DIR

CANDIDATES_PATH = DATASET_DIR / "multi_candidates.parquet"
UNITS_PATH = OUT_DIR / "all_units.parquet"
SAVE_EVERY = 5
MAX_QUESTION_WORDS = 30

MULTI_SYSTEM_PROMPT = """You write search queries to evaluate a search engine over the Python documentation.
The user message gives a question type, then two documentation sections, A and B. The first line of each section is its path: module > section > subsection.
Write one question that can only be fully answered by reading BOTH sections.

Question types:
- comparison: ask how the two things differ, or which one to choose.
- composition: ask how to do a task that needs a step from A and a step from B, in order.
- concept_reference: ask for a concept (from one section) and the exact detail that applies it (from the other).

Rules:
- First fill element_a: one fact, step or detail that only section A provides. Then element_b, the same for section B. Copy them from the sections, in a few words.
- Then write the question so that it needs element_a AND element_b. Neither section alone may be enough.
- Name the modules or technologies, so the question makes sense on its own.
- Ask a how, what, which or why question, never a yes/no question.
- Do not copy function, method, class or parameter names from the sections.
- Under 25 words.
- Set answerable to true and fill the fields. Only when the two sections have nothing in common to combine, set answerable to false and every other field to "".

Example:
Type: comparison
Section A path: json — JSON encoder and decoder > Basic Usage
Section B path: pickle — Python object serialization > What can be pickled and unpickled?
element_a: json only handles basic types such as dicts, lists and strings
element_b: pickle can serialize almost any Python object
Good: Which should I use to save my own class instances, json or pickle, and why?
Bad: What do json and pickle do?  (answered by either section alone)
"""


class MultiQuery(QueryOutput):
    element_a: Stripped
    element_b: Stripped
    question: Stripped


def build_multi_chain() -> Runnable[dict[str, str], MultiQuery]:
    return build_query_chain(MULTI_SYSTEM_PROMPT, MultiQuery)


def build_document(question_type: str, text_a: str, text_b: str) -> str:
    return f"Type: {question_type}\n\nSection A:\n{text_a}\n\nSection B:\n{text_b}"


def is_short(question: str) -> bool:
    return len(question.split()) <= MAX_QUESTION_WORDS


def rejection_reason(
    query: MultiQuery | None, text_a: str, text_b: str
) -> str | None:
    if query is None:
        return "invalid"
    if not query.answerable:
        return "unanswerable"
    if not query.element_a or not query.element_b:
        return "missing_element"
    if not is_short(query.question):
        return "too_long"
    if reuses_identifier(query.question, text_a) or reuses_identifier(
        query.question, text_b
    ):
        return "reuses_identifier"
    return None


def build_row(
    unit_a: str,
    unit_b: str,
    question_type: str,
    text_a: str,
    text_b: str,
    document: str,
    chain: Runnable[dict[str, str], MultiQuery],
) -> dict[str, str]:
    query = get_completion(document, chain)
    return {
        "unit_a": unit_a,
        "unit_b": unit_b,
        "question_type": question_type,
        "question": query.question if query else "",
        "element_a": query.element_a if query else "",
        "element_b": query.element_b if query else "",
        "status": rejection_reason(query, text_a, text_b) or "ok",
    }


def load_rows() -> list[dict[str, str]]:
    if not CANDIDATES_PATH.exists():
        return []
    return pd.read_parquet(CANDIDATES_PATH).to_dict("records")


def save_rows(rows: list[dict[str, str]]) -> None:
    pd.DataFrame(rows).to_parquet(CANDIDATES_PATH, index=False)


def main() -> None:
    units = filter_units(pd.read_parquet(UNITS_PATH)).set_index("parent_id")["text"]
    rows = load_rows()
    done = {(r["unit_a"], r["unit_b"]) for r in rows}
    pairs = pd.read_parquet(PAIRS_PATH)
    todo = [
        (a, b, question_type)
        for a, b, question_type in zip(
            pairs["unit_a"], pairs["unit_b"], pairs["question_type"]
        )
        if (a, b) not in done
    ]
    chain = build_multi_chain()

    for unit_a, unit_b, question_type in tqdm(todo, desc="Generating multi queries"):
        text_a, text_b = units[unit_a], units[unit_b]
        document = build_document(question_type, text_a, text_b)
        rows.append(
            build_row(unit_a, unit_b, question_type, text_a, text_b, document, chain)
        )
        if len(rows) % SAVE_EVERY == 0:
            save_rows(rows)
    save_rows(rows)


if __name__ == "__main__":
    main()
