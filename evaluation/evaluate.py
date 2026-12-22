import math
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from pydantic import TypeAdapter
from tqdm import tqdm

from evaluation import DATASET_DIR
from evaluation.eval_model import (
    ConfigEvals,
    EvalHistory,
    Evaluation,
    MethodEvals,
)
from ingestion.parse_html import CHUNK_OVERLAP, MAX_CHUNK_SIZE
from retrieval.fusion import hybrid_candidates
from retrieval.reranker import RERANKER_MODEL, rerank
from retrieval.retrievers import (
    EMBEDDING_MODEL,
    BM25Retriever,
    DenseRetriever,
    load_corpus,
)

HISTORY_PATH = Path(__file__).resolve().parent / "results" / "evaluation_history.json"
HISTORY_ADAPTER = TypeAdapter(EvalHistory)

Qrels = dict[str, dict[str, int]]

HYBRID_VARIANTS: dict[str, dict[str, Any]] = {
    "hybrid balanced": {"bm25_weight": 1.0, "dense_weight": 1.0, "rrf_k": 60},
#     "hybrid BM25": {"bm25_weight": 2.0, "dense_weight": 1.0, "rrf_k": 60},
#     "hybrid dense": {"bm25_weight": 1.0, "dense_weight": 2.0, "rrf_k": 60},
#     "hybrid dense 95 BM25 05": {"bm25_weight": 0.05, "dense_weight": 0.95, "rrf_k": 60},
#     "hybrid dense 90 BM25 10": {"bm25_weight": 0.10, "dense_weight": 0.90, "rrf_k": 60},
#     "hybrid dense 80 BM25 20": {"bm25_weight": 0.20, "dense_weight": 0.80, "rrf_k": 60},
#     "hybrid dense 70 BM25 30": {"bm25_weight": 0.30, "dense_weight": 0.70, "rrf_k": 60},
}


@dataclass(frozen=True)
class EvalConfig:
    sample_size: int = 0
    seed: int = 42
    candidate_k: int = 50
    k: int = 10
    source_k: int = 5


def to_sections(chunk_ids: list[str]) -> list[str]:
    return list(dict.fromkeys(i.rsplit("::", 1)[0] for i in chunk_ids))

def all_found_at_k(predicted_ids: list[str], relevant: dict[str, int], k: int = 5) -> bool:
    return set(relevant) <= set(predicted_ids[:k])

def ndcg_at_k(predicted_ids: list[str], relevant: dict[str, int], k: int = 10) -> float:
    dcg = sum(
        relevant.get(doc_id, 0) / math.log2(rank + 2)
        for rank, doc_id in enumerate(predicted_ids[:k])
    )
    ideal_rels = sorted(relevant.values(), reverse=True)[:k]
    idcg = sum(rel / math.log2(rank + 2) for rank, rel in enumerate(ideal_rels))
    return dcg / idcg if idcg > 0 else 0.0


def load_sample(
    data_dir: Path, size: int, seed: int
) -> tuple[pd.DataFrame, Qrels]:
    queries = pd.read_parquet(data_dir / "queries.parquet")
    qrels_df = pd.read_parquet(data_dir / "qrels.parquet")
    qrels: Qrels = defaultdict(dict)

    for qid, cid, score in zip(
        qrels_df["query-id"], qrels_df["corpus-id"], qrels_df["score"]
    ):
        qrels[str(qid)][str(cid)] = int(score)

    eligible = queries[queries["_id"].astype(str).isin(qrels)].copy()
    n = min(size, len(eligible)) if size > 0 else len(eligible)
    sample = eligible.sample(n=n, random_state=seed)
    print(f"Evaluating on {len(sample)} queries (sampled from {len(eligible)})")
    return sample, qrels


def evaluate(
    sample: pd.DataFrame,
    qrels: Qrels,
    bm25: BM25Retriever,
    dense: DenseRetriever,
    corpus_by_id: pd.DataFrame,
    config: EvalConfig,
) -> tuple[dict[str, list[float]], dict[str, list[bool]]]:
    results: dict[str, list[float]] = defaultdict(list)
    found: dict[str, list[bool]] = defaultdict(list)

    for qid, query in tqdm(
        zip(sample["_id"].astype(str), sample["text"]),
        total=len(sample),
        desc="Evaluating",
    ):
        relevant = qrels[qid]

        bm25_ids = [doc_id for doc_id, _ in bm25.search(query, k=config.candidate_k)]
        dense_ids = [doc_id for doc_id, _ in dense.search(query, k=config.candidate_k)]

        predictions: dict[str, list[str]] = {
            "BM25": bm25_ids,
            "Dense": dense_ids,
            "dense + rerank": [
                doc_id for doc_id, _ in rerank(query, dense_ids, corpus_by_id, k=config.candidate_k)
            ],
        }

        for name, params in HYBRID_VARIANTS.items():
            hybrid_ids = [
                doc_id
                for doc_id, _ in hybrid_candidates(
                    query, bm25, dense, config.candidate_k, **params
                )
            ]

            predictions[name] = hybrid_ids
            predictions[f"{name} + rerank"] = [
                doc_id for doc_id, _ in rerank(query, hybrid_ids, corpus_by_id, k=config.candidate_k)
            ]

        for method, ids in predictions.items():
            results[method].append(ndcg_at_k(to_sections(ids), relevant, k=config.k))
            found[method].append(all_found_at_k(to_sections(ids), relevant, k=config.source_k))

    return results, found


def load_history(path: Path) -> EvalHistory:
    if not path.exists():
        return []
    return HISTORY_ADAPTER.validate_json(path.read_bytes())


def record_results(
    history: EvalHistory,
    config: dict[str, object],
    parameters: dict[str, dict[str, Any]],
    results: dict[str, list[float]],
    k: int,
) -> None:
    configuration = next((entry for entry in history if entry.config == config), None)
    if configuration is None:
        configuration = ConfigEvals(config=config)
        history.append(configuration)

    date = datetime.now(UTC).isoformat()
    for method, scores in results.items():
        method_parameters = parameters.get(method, {})
        variants = configuration.methods.setdefault(method, [])
        variant = next(
            (item for item in variants if item.parameters == method_parameters), None
        )
        if variant is None:
            variant = MethodEvals(parameters=method_parameters.copy())
            variants.append(variant)
        variant.evaluations.append(
            Evaluation(date=date, metrics={f"ndcg@{k}": float(np.mean(scores))})
        )


def save_history(path: Path, history: EvalHistory) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(HISTORY_ADAPTER.dump_json(history, indent=2) + b"\n")


def main() -> None:
    config = EvalConfig()
    history = load_history(HISTORY_PATH)
    sample, qrels = load_sample(DATASET_DIR, config.sample_size, config.seed)

    results, found = evaluate(
        sample,
        qrels,
        BM25Retriever(),
        DenseRetriever(),
        load_corpus().set_index("_id"),
        config,
    )
    history_config = {
        **asdict(config),
        "dataset": "python-3.12",
        "sample_size": len(sample),
        "query_ids": sample["_id"].astype(str).tolist(),
        "embedding_model": EMBEDDING_MODEL,
        "reranker_model": RERANKER_MODEL,
        "max_chunk_size": MAX_CHUNK_SIZE,
        "chunk_overlap": CHUNK_OVERLAP,
    }
    parameters = {
        name: params
        for variant, params in HYBRID_VARIANTS.items()
        for name in (variant, f"{variant} + rerank")
    }

    record_results(history, history_config, parameters, results, config.k)
    save_history(HISTORY_PATH, history)

    print(f"\nNDCG@{config.k} x100 on python-3.12 ({len(sample)} sampled test queries)")
    print("-" * 42)
    for method, scores in results.items():
        print(f"  {method:<22} {np.mean(scores) * 100:.2f}")
    types = sample["type"].to_numpy()
    tables = {
        f"NDCG@{config.k} x100 by type": results,
        f"All sources in top {config.source_k} (%) by type": found,
    }
    for title, values in tables.items():
        table = pd.DataFrame(values).groupby(types).mean().T * 100
        print(f"\n{title}")
        print("-" * 42)
        print(table.round(1).to_string())
    print(f"History saved to {HISTORY_PATH}")


if __name__ == "__main__":
    main()
