from typing import Any

import pandas as pd
from tqdm import tqdm

from evaluation import DATASET_DIR, RANKINGS_PATH, SUBQUERIES_PATH
from evaluation.eval_model import EvalConfig
from retrieval.fusion import hybrid_candidates, interleave_by_section
from retrieval.reranker import rerank
from retrieval.retrievers import BM25Retriever, DenseRetriever, load_corpus

HYBRID_VARIANTS: dict[str, dict[str, Any]] = {
    "hybrid balanced": {"bm25_weight": 1.0, "dense_weight": 1.0, "rrf_k": 60},
}
SPLIT_VARIANT = "hybrid balanced"


def to_sections(chunk_ids: list[str]) -> list[str]:
    return list(dict.fromkeys(i.rsplit("::", 1)[0] for i in chunk_ids))


def get_predictions(
    query: str,
    bm25: BM25Retriever,
    dense: DenseRetriever,
    corpus_by_id: pd.DataFrame,
    config: EvalConfig,
    sub_queries: list[str],
) -> dict[str, list[str]]:
    def reranked(chunk_ids: list[str], text: str = query) -> list[str]:
        ranked = rerank(text, chunk_ids, corpus_by_id, k=config.candidate_k)
        return [chunk_id for chunk_id, _ in ranked]

    def hybrid(text: str, params: dict[str, Any]) -> list[str]:
        candidates = hybrid_candidates(text, bm25, dense, config.candidate_k, **params)
        return [chunk_id for chunk_id, _ in candidates]

    bm25_ids = [chunk_id for chunk_id, _ in bm25.search(query, k=config.candidate_k)]
    dense_ids = [chunk_id for chunk_id, _ in dense.search(query, k=config.candidate_k)]
    predictions = {
        "BM25": bm25_ids,
        "Dense": dense_ids,
        "dense + rerank": reranked(dense_ids),
    }

    for name, params in HYBRID_VARIANTS.items():
        hybrid_ids = hybrid(query, params)
        predictions[name] = hybrid_ids
        predictions[f"{name} + rerank"] = reranked(hybrid_ids)

    split_name = f"{SPLIT_VARIANT} + split + rerank"
    if len(sub_queries) == 1:
        predictions[split_name] = predictions[f"{SPLIT_VARIANT} + rerank"]
    else:
        params = HYBRID_VARIANTS[SPLIT_VARIANT]
        rankings = [reranked(hybrid(text, params), text) for text in sub_queries]
        predictions[split_name] = interleave_by_section(rankings, config.candidate_k)

    return predictions


def ranking_rows(query_id: str, predictions: dict[str, list[str]]) -> list[dict]:
    return [
        {"query-id": query_id, "method": method, "rank": rank, "corpus-id": unit_id}
        for method, chunk_ids in predictions.items()
        for rank, unit_id in enumerate(to_sections(chunk_ids), start=1)
    ]


def load_subqueries(queries: pd.DataFrame) -> pd.Series:
    frame = pd.read_parquet(SUBQUERIES_PATH)
    subqueries = frame.sort_values("rank").groupby("query-id")["text"].agg(list)
    missing = set(queries["_id"]) - set(subqueries.index)
    if missing:
        raise ValueError(
            f"{len(missing)} queries have no sub-queries, "
            "run evaluation.builders.split_queries"
        )
    return subqueries


def build_rankings(queries: pd.DataFrame, config: EvalConfig) -> pd.DataFrame:
    subqueries = load_subqueries(queries)
    bm25 = BM25Retriever()
    dense = DenseRetriever()
    corpus_by_id = load_corpus().set_index("_id")

    rows = []
    for query_id, text in tqdm(
        zip(queries["_id"], queries["text"]), total=len(queries), desc="Ranking"
    ):
        predictions = get_predictions(
            text, bm25, dense, corpus_by_id, config, subqueries[query_id]
        )
        rows.extend(ranking_rows(query_id, predictions))
    return pd.DataFrame(rows)


def main() -> None:
    queries = pd.read_parquet(DATASET_DIR / "queries.parquet")
    rankings = build_rankings(queries, EvalConfig())
    rankings.to_parquet(RANKINGS_PATH, index=False)
    print(f"{len(rankings)} rows saved to {RANKINGS_PATH}")


if __name__ == "__main__":
    main()
