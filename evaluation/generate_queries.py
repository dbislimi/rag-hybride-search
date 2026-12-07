from dataclasses import dataclass

import pandas as pd
from openai import OpenAI
from pydantic import BaseModel, ValidationError
from tqdm import tqdm
from evaluation import DATASET_DIR
from evaluation.build_queries_sample import SAMPLE_PATH


class GeneratedQuery(BaseModel):
    answerable: bool
    question: str


@dataclass
class Query:
    query_text: str
    query_id: str
    source_doc_id: str


CLIENT = OpenAI(api_key="ollama", base_url="http://localhost:11434/v1")
MODEL = "qwen3.5:4b-16k"

SYSTEM_PROMPT = """You write search queries to evaluate a search engine over the Python documentation.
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


def get_completion(doc: str):
    try:
        response = CLIENT.responses.parse(
            model=MODEL,
            input=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": doc},
            ],
            text_format=GeneratedQuery,
            reasoning={"effort": "none"},
            temperature=0,
        )
    except ValidationError as e:
        print(f"Invalide answer: {e}")
        return None
    return response.output_parsed

def get_sample():
    if not SAMPLE_PATH.exists():
        return None
    return pd.read_parquet(SAMPLE_PATH)

def save_queries_parquet(queries: list[Query]):
    data = [
        {"_id": q.query_id, "text": q.query_text} for q in queries
    ]
    df = pd.DataFrame(data)
    df.to_parquet(DATASET_DIR / "queries.parquet", index=False)

def save_qrels_parquet(queries: list[Query]):
    data = [
        {"query-id": q.query_id, "corpus-id": q.source_doc_id, "score": 1} for q in queries
    ]
    df = pd.DataFrame(data)
    df.to_parquet(DATASET_DIR / "qrels.parquet", index=False)

def main():
    if (sample := get_sample()) is None:
        return

    queries: list[Query] = []
    for idx, doc_id, parent_id, text in tqdm(
        zip(sample.index, sample["_id"], sample["parent_id"], sample["text"]),
        total=len(sample),
        desc="Generating queries",
    ):
        query = get_completion(text)
        if query is None or not query.answerable:
            print(f"Warning: document {doc_id} skipped.")
            continue
        queries.append(
            Query(
                query_text=query.question,
                query_id=f"q{idx:04d}",
                source_doc_id=str(parent_id),
            )
        )

        if len(queries) % 10 == 0:
            save_queries_parquet(queries)
            save_qrels_parquet(queries)

    save_queries_parquet(queries)
    save_qrels_parquet(queries)


if __name__ == "__main__":
    main()
