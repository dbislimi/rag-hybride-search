import math
from collections import defaultdict
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from pydantic import TypeAdapter

from evaluation import DATASET_DIR, RANKINGS_PATH
from evaluation.build_rankings import HYBRID_VARIANTS
from evaluation.eval_model import (
    ConfigEvals,
    EvalConfig,
    EvalHistory,
    Evaluation,
    EvaluationPerMethod,
    MethodEvals,
)
from ingestion.parse_html import CHUNK_OVERLAP, MAX_CHUNK_SIZE
from retrieval.reranker import RERANKER_MODEL
from retrieval.retrievers import EMBEDDING_MODEL

HISTORY_PATH = Path(__file__).resolve().parent / "results" / "evaluation_history.json"
HISTORY_ADAPTER = TypeAdapter(EvalHistory)

Qrels = dict[str, dict[str, int]]


def load_sample(data_dir: Path, size: int, seed: int) -> tuple[pd.DataFrame, Qrels]:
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


def load_ranked(path: Path, k: int) -> pd.Series:
    rankings = pd.read_parquet(path)
    top_k = rankings[rankings["rank"] <= k].sort_values("rank")
    return top_k.groupby(["query-id", "method"])["corpus-id"].agg(list)


def ndcg_at_k(predicted_ids: list[str], relevant: dict[str, int], k: int = 10) -> float:
    dcg = sum(
        relevant.get(doc_id, 0) / math.log2(rank + 2)
        for rank, doc_id in enumerate(predicted_ids[:k])
    )
    ideal_rels = sorted(relevant.values(), reverse=True)[:k]
    idcg = sum(rel / math.log2(rank + 2) for rank, rel in enumerate(ideal_rels))
    return dcg / idcg if idcg > 0 else 0.0


def recall_at_k(predicted_ids: list[str], source_ids: list[str], k: int = 5) -> float:
    return len(set(predicted_ids[:k]) & set(source_ids)) / len(source_ids)


def all_found_at_k(predicted_ids: list[str], source_ids: list[str], k: int = 5) -> bool:
    return set(source_ids) <= set(predicted_ids[:k])


def evaluate(
    sample: pd.DataFrame,
    qrels: Qrels,
    ranked: pd.Series,
    config: EvalConfig,
) -> EvaluationPerMethod:
    results = EvaluationPerMethod()

    for qid, source_ids in zip(sample["_id"].astype(str), sample["source_ids"]):
        relevant = qrels[qid]

        for method, ids in ranked.loc[qid].items():
            results.ndcg_at_k[method].append(ndcg_at_k(ids, relevant, k=config.k))
            results.recall_at_k[method].append(
                recall_at_k(ids, source_ids, k=config.source_k)
            )
            results.all_found_at_k[method].append(
                all_found_at_k(ids, source_ids, k=config.source_k)
            )

    return results


def build_history_config(
    config: EvalConfig, sample: pd.DataFrame, qrels: Qrels
) -> dict[str, object]:
    query_ids = sample["_id"].astype(str).tolist()
    return {
        **asdict(config),
        "dataset": "python-3.12",
        "sample_size": len(sample),
        "query_ids": query_ids,
        "qrels_size": sum(len(qrels[qid]) for qid in query_ids),
        "embedding_model": EMBEDDING_MODEL,
        "reranker_model": RERANKER_MODEL,
        "max_chunk_size": MAX_CHUNK_SIZE,
        "chunk_overlap": CHUNK_OVERLAP,
    }


def method_parameters() -> dict[str, dict[str, Any]]:
    return {
        name: params
        for variant, params in HYBRID_VARIANTS.items()
        for name in (variant, f"{variant} + rerank")
    }


def load_history(path: Path) -> EvalHistory:
    if not path.exists():
        return []
    return HISTORY_ADAPTER.validate_json(path.read_bytes())


def record_results(
    history: EvalHistory,
    history_config: dict[str, object],
    results: EvaluationPerMethod,
    config: EvalConfig,
) -> None:
    configuration = next(
        (entry for entry in history if entry.config == history_config), None
    )
    if configuration is None:
        configuration = ConfigEvals(config=history_config)
        history.append(configuration)

    date = datetime.now(UTC).isoformat()
    parameters_by_method = method_parameters()
    for method in results.ndcg_at_k:
        parameters = parameters_by_method.get(method, {})
        variants = configuration.methods.setdefault(method, [])
        variant = next(
            (item for item in variants if item.parameters == parameters), None
        )
        if variant is None:
            variant = MethodEvals(parameters=parameters.copy())
            variants.append(variant)
        metrics = {
            f"ndcg@{config.k}": float(np.mean(results.ndcg_at_k[method])),
            f"recall@{config.source_k}": float(np.mean(results.recall_at_k[method])),
        }
        variant.evaluations.append(Evaluation(date=date, metrics=metrics))


def save_history(path: Path, history: EvalHistory) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(HISTORY_ADAPTER.dump_json(history, indent=2) + b"\n")


def print_table(title: str, table: pd.DataFrame) -> None:
    print(f"\n{title}")
    print("-" * 42)
    print((table * 100).round(2).to_string())


def print_report(
    sample: pd.DataFrame, results: EvaluationPerMethod, config: EvalConfig
) -> None:
    ndcg = pd.DataFrame(results.ndcg_at_k)
    recall = pd.DataFrame(results.recall_at_k)
    all_found = pd.DataFrame(results.all_found_at_k)
    types = sample["type"].to_numpy()

    overall = pd.DataFrame(
        {
            f"NDCG@{config.k}": ndcg.mean(),
            f"Recall@{config.source_k}": recall.mean(),
        }
    )
    print_table(f"Overall (%) on {len(sample)} queries", overall)
    print_table(f"NDCG@{config.k} (%) by type", ndcg.groupby(types).mean().T)
    print_table(f"Recall@{config.source_k} (%) by type", recall.groupby(types).mean().T)
    print_table(
        f"All sources in top {config.source_k} (%) by type",
        all_found.groupby(types).mean().T,
    )


def main() -> None:
    config = EvalConfig()
    sample, qrels = load_sample(DATASET_DIR, config.sample_size, config.seed)
    ranked = load_ranked(RANKINGS_PATH, config.k)
    results = evaluate(sample, qrels, ranked, config)

    history = load_history(HISTORY_PATH)
    record_results(
        history, build_history_config(config, sample, qrels), results, config
    )
    save_history(HISTORY_PATH, history)

    print_report(sample, results, config)
    print(f"\nHistory saved to {HISTORY_PATH}")


if __name__ == "__main__":
    main()
