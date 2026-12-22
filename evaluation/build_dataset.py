import pandas as pd

from evaluation import DATASET_DIR


def build_queries(df: pd.DataFrame, query_type: str, prefix: str) -> pd.DataFrame:
    filtered = df[df["status"] == "ok"].reset_index(drop=True)
    return pd.DataFrame(
        {
            "_id": [f"{prefix}-{i:04d}" for i in range(len(filtered))],
            "text": filtered["question"],
            "type": query_type,
            "source_ids": [[unit_id] for unit_id in filtered["unit_id"]],
        }
    )


def build_multi_queries(candidates: pd.DataFrame, review: pd.DataFrame) -> pd.DataFrame:
    kept = candidates.merge(review, on=["unit_a", "unit_b"], validate="one_to_one")
    return pd.DataFrame(
        {
            "_id": [f"mu-{i:04d}" for i in range(len(kept))],
            "text": kept["question"],
            "type": "multi",
            "source_ids": kept[["unit_a", "unit_b"]].to_numpy().tolist(),
        }
    )


if __name__ == "__main__":
    identifier = pd.read_parquet(DATASET_DIR / "identifier_candidates.parquet")
    paraphrase = pd.read_parquet(DATASET_DIR / "paraphrase_candidates.parquet")
    multi = pd.read_parquet(DATASET_DIR / "multi_candidates.parquet")
    review = pd.read_csv(DATASET_DIR / "multi_review.csv")
    queries = pd.concat(
        [
            build_queries(identifier, "identifier", "id"),
            build_queries(paraphrase, "paraphrase", "pa"),
            build_multi_queries(multi, review),
        ],
        ignore_index=True,
    )

    qrels = (
        queries[["_id", "source_ids"]]
        .explode("source_ids", ignore_index=True)
        .rename(columns={"_id": "query-id", "source_ids": "corpus-id"})
        .assign(score=2, origin="source")
    )

    queries.to_parquet(DATASET_DIR / "queries.parquet")
    qrels.to_parquet(DATASET_DIR / "qrels.parquet")
