import random

import pandas as pd

from evaluation import DATASET_DIR
from evaluation.evaluate import to_sections
from retrieval.retrievers import DenseRetriever, load_parquet

SEED = 42
N_POSITIVES = 8
N_NEIGHBORS_PER_QUESTION = 2
SEARCH_K = 30
OUTPUT_DIR = DATASET_DIR / "judge_annotation"


def load_unit_texts() -> pd.Series:
    return load_parquet("all_units").set_index("_id")["text"]


def build_positives(texts: pd.Series) -> pd.DataFrame:
    queries = pd.read_parquet(DATASET_DIR / "queries.parquet")
    qrels = pd.read_parquet(DATASET_DIR / "qrels.parquet")

    pairs = queries.set_index("_id").join(qrels.set_index("query-id")["corpus-id"])
    pairs["document"] = (pairs["corpus-id"] + "::0").map(texts)

    return (
        pairs.drop_duplicates(subset=["corpus-id"])
        .sample(n=N_POSITIVES, random_state=SEED)
        .rename(columns={"text": "question", "corpus-id": "unit_id"})
        .assign(source="origin")
        .reset_index(drop=True)
    )


def retrieve_neighbors(
    question: str, origin_id: str, dense: DenseRetriever, rng: random.Random
) -> list[str]:
    chunk_ids = [chunk_id for chunk_id, _ in dense.search(question, k=SEARCH_K)]
    units = [unit for unit in to_sections(chunk_ids) if unit != origin_id]
    return rng.sample(units, N_NEIGHBORS_PER_QUESTION)


def build_neighbors(
    positives: pd.DataFrame, texts: pd.Series, dense: DenseRetriever
) -> pd.DataFrame:
    rng = random.Random(SEED)
    rows = []
    for row in positives.itertuples():
        for neighbor_id in retrieve_neighbors(row.question, row.unit_id, dense, rng):
            rows.append(
                {
                    "question": row.question,
                    "unit_id": neighbor_id,
                    "document": texts[neighbor_id + "::0"],
                    "source": "retrieved",
                }
            )
    return pd.DataFrame(rows)


def build_pairs() -> pd.DataFrame:
    texts = load_unit_texts()
    positives = build_positives(texts)
    neighbors = build_neighbors(positives, texts, DenseRetriever())

    all_pairs = pd.concat([positives, neighbors], ignore_index=True)
    all_pairs = all_pairs.sample(frac=1, random_state=SEED).reset_index(drop=True)
    all_pairs["pair_id"] = [f"p{i:02d}" for i in range(len(all_pairs))]
    return all_pairs


def check_pairs(pairs: pd.DataFrame) -> None:
    expected = N_POSITIVES * (1 + N_NEIGHBORS_PER_QUESTION)
    if len(pairs) != expected:
        raise ValueError(f"Expected {expected} pairs, got {len(pairs)}")

    origins = pairs[pairs["source"] == "origin"].set_index("question")["unit_id"]
    retrieved = pairs[pairs["source"] == "retrieved"]
    if (retrieved["unit_id"] == retrieved["question"].map(origins)).any():
        raise ValueError("A retrieved pair targets the origin unit of its question")

    if pairs.duplicated(subset=["question", "unit_id"]).any():
        raise ValueError("Duplicated (question, unit_id) pair")

    if pairs["document"].isna().any():
        raise ValueError("Some pairs have no document text")


def save_pairs(pairs: pd.DataFrame) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    pairs.to_parquet(OUTPUT_DIR / "pairs.parquet", index=False)

def format_pair(row) -> str:
    return (
        f"## {row.pair_id}\n\n"
        f"**Question:** {row.question}\n\n"
        f"**Document:**\n\n{row.document}\n"
    )


def save_annotation_sheet(pairs: pd.DataFrame) -> None:
    blocks = [format_pair(row) for row in pairs.itertuples()]
    (OUTPUT_DIR / "annotation_sheet.md").write_text(
        "\n---\n\n".join(blocks), encoding="utf-8"
    )


if __name__ == "__main__":
    pairs = build_pairs()
    check_pairs(pairs)
    save_pairs(pairs)
    save_annotation_sheet(pairs)
