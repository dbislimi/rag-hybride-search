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
from ingestion.build_corpus import OUT_DIR

CANDIDATES_PATH = DATASET_DIR / "identifier_candidates.parquet"
SAVE_EVERY = 10
MAX_UNITS_WITH_IDENTIFIER = 30
MAX_QUESTION_WORDS = 25

IDENTIFIER_SYSTEM_PROMPT = """You write search queries to evaluate a search engine over the Python documentation.
The user message is one documentation section. Its first line is the path: module > section > subsection.
Write the question a developer would type when they already know the exact name of what they are looking for.

Steps:
1. Pick one identifier that this section explains: a function, method, class, exception, module attribute, parameter, command-line option, environment variable or configuration key. Copy it exactly as it is written in the section.
2. Write a question that contains this identifier exactly and says what the developer wants to do with it.

Rules:
- The identifier must appear in the section text, character for character.
- Choose a specific identifier, not a name used in every Python program (print, open, str, list, self).
- Keep the module or class prefix when the section uses one (secrets.token_bytes, not token_bytes).
- The question must make sense on its own: state the need, not only the name.
- Ask a how, what, which or why question, never a yes/no question.
- Ask about the typical use, not an exception, an edge case or a version change.
- Under 20 words.
- Set answerable to true and fill identifier and question. Only when the section is just a title, a table of contents or a list of links, set answerable to false and both fields to "".

Examples:
Path: secrets — Generate secure random numbers for managing secrets > Generating tokens
Bad: How do I generate a random token?  (no identifier)
Bad: What is secrets.token_bytes?  (the name only, no need)
Good: How do I get a random byte string for a token with secrets.token_bytes?

Path: Command line and environment > Environment variables
Bad: How do I change the module search path?  (no identifier)
Good: What does the PYTHONSAFEPATH environment variable change about sys.path?
"""


class IdentifierQuery(QueryOutput):
    identifier: Stripped
    question: Stripped


def build_identifier_chain() -> Runnable[dict[str, str], IdentifierQuery]:
    return build_query_chain(IDENTIFIER_SYSTEM_PROMPT, IdentifierQuery)


def is_grounded(query: IdentifierQuery, document: str) -> bool:
    identifier = query.identifier
    return bool(identifier) and identifier in document and identifier in query.question


def is_single_token(identifier: str) -> bool:
    return len(identifier.split()) == 1


def is_specific(identifier: str, corpus: pd.Series) -> bool:
    count = corpus.str.contains(identifier, regex=False).sum()
    return count <= MAX_UNITS_WITH_IDENTIFIER


def is_short(question: str) -> bool:
    return len(question.split()) <= MAX_QUESTION_WORDS


def rejection_reason(
    query: IdentifierQuery | None, document: str, corpus: pd.Series
) -> str | None:
    if query is None:
        return "invalid"
    if not query.answerable:
        return "unanswerable"
    if not is_grounded(query, document):
        return "not_grounded"
    if not is_short(query.question):
        return "too_long"
    if not is_single_token(query.identifier):
        return "has_space"
    if not is_specific(query.identifier, corpus):
        return "too_common"
    return None


def build_row(
    unit_id: str,
    document: str,
    chain: Runnable[dict[str, str], IdentifierQuery],
    corpus: pd.Series,
) -> dict[str, str]:
    query = get_completion(document, chain)
    return {
        "unit_id": unit_id,
        "identifier": query.identifier if query else "",
        "question": query.question if query else "",
        "status": rejection_reason(query, document, corpus) or "ok",
    }


def load_rows() -> list[dict[str, str]]:
    if not CANDIDATES_PATH.exists():
        return []
    return pd.read_parquet(CANDIDATES_PATH).to_dict("records")


def save_rows(rows: list[dict[str, str]]) -> None:
    pd.DataFrame(rows).to_parquet(CANDIDATES_PATH, index=False)


def main() -> None:
    sample = pd.read_parquet(SAMPLE_PATH)
    corpus = pd.read_parquet(OUT_DIR / "all_units.parquet")["text"]
    rows = load_rows()
    done = {row["unit_id"] for row in rows}
    seen = {row["identifier"] for row in rows if row["status"] == "ok"}
    todo = sample[~sample["parent_id"].isin(done)]
    chain = build_identifier_chain()

    for unit_id, text in tqdm(
        zip(todo["parent_id"], todo["text"]),
        total=len(todo),
        desc="Generating identifier queries",
    ):
        row = build_row(unit_id, text, chain, corpus)
        if row["status"] == "ok":
            if row["identifier"] in seen:
                row["status"] = "duplicate"
            seen.add(row["identifier"])
        rows.append(row)
        if len(rows) % SAVE_EVERY == 0:
            save_rows(rows)
    save_rows(rows)


if __name__ == "__main__":
    main()
