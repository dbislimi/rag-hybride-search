import numpy as np
import pandas as pd

from evaluation import DATASET_DIR
from evaluation.builders.build_queries_sample import filter_units
from ingestion.build_corpus import OUT_DIR
from retrieval.retrievers import DENSE_DIR

PAIRS_PATH = DATASET_DIR / "neighbor_pairs.parquet"
EXCLUDED_FOLDERS = ("c-api", "whatsnew", "deprecations")
MIN_SIMILARITY, MAX_SIMILARITY = 0.82, 0.90
N_PAIRS = 500
SEED = 42
QUESTION_TYPES = ["comparison", "composition", "concept_reference"]


def unit_embeddings(unit_ids: list[str]) -> np.ndarray:
    chunk_ids = (DENSE_DIR / "doc_ids.txt").read_text().splitlines()
    chunks = np.load(DENSE_DIR / "embeddings.npy")
    parents = pd.Series(chunk_ids).str.rsplit("::", n=1).str[0]
    positions = parents.groupby(parents).indices
    units = np.stack([chunks[positions[unit_id]].mean(axis=0) for unit_id in unit_ids])
    return units / np.linalg.norm(units, axis=1, keepdims=True)


def candidate_pairs(unit_ids: list[str]) -> pd.DataFrame:
    similarity = unit_embeddings(unit_ids) @ unit_embeddings(unit_ids).T
    pages = np.array([unit_id.split("#", 1)[0] for unit_id in unit_ids])
    in_range = (similarity >= MIN_SIMILARITY) & (similarity < MAX_SIMILARITY)
    different_page = pages[:, None] != pages[None, :]
    first, second = np.where(np.triu(in_range & different_page, k=1))
    return pd.DataFrame(
        {
            "unit_a": np.array(unit_ids)[first],
            "unit_b": np.array(unit_ids)[second],
            "similarity": similarity[first, second],
        }
    )


def pick_disjoint(pairs: pd.DataFrame, n: int, seed: int) -> pd.DataFrame:
    used: set[str] = set()
    picked = []
    for pair in pairs.sample(frac=1, random_state=seed).itertuples(index=False):
        if pair.unit_a in used or pair.unit_b in used:
            continue
        used.update([pair.unit_a, pair.unit_b])
        picked.append(pair)
        if len(picked) == n:
            break
    return pd.DataFrame(picked).reset_index(drop=True)


if __name__ == "__main__":
    units = filter_units(pd.read_parquet(OUT_DIR / "all_units.parquet"))
    units = units[~units["parent_id"].str.startswith(EXCLUDED_FOLDERS)]
    pairs = pick_disjoint(candidate_pairs(units["parent_id"].tolist()), N_PAIRS, SEED)
    pairs["question_type"] = [QUESTION_TYPES[i % 3] for i in range(len(pairs))]
    pairs.to_parquet(PAIRS_PATH, index=False)
    print(len(pairs), pairs["similarity"].describe().round(3).to_dict())
