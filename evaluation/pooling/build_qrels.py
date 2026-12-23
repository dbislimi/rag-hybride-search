import pandas as pd

from evaluation import DATASET_DIR
from evaluation.pooling.build_pool import POOL_PATH
from evaluation.pooling.judge_pool import (
    SCORES_PATH,
    expand_windows,
    load_pairs,
    load_scores,
    pending_windows,
)

QRELS_PATH = DATASET_DIR / "qrels.parquet"
MIN_SCORE = 1
PAIR = ["query-id", "corpus-id"]


def best_scores(window_scores: pd.DataFrame) -> pd.DataFrame:
    return (
        window_scores.groupby(PAIR, as_index=False)["judge_score"]
        .max()
        .rename(columns={"judge_score": "score"})
    )


def build_qrels(qrels: pd.DataFrame, scores: pd.DataFrame) -> pd.DataFrame:
    source = qrels[qrels["origin"] == "source"]
    useful = scores[scores["score"] >= MIN_SCORE]
    is_source = pd.MultiIndex.from_frame(useful[PAIR]).isin(
        pd.MultiIndex.from_frame(source[PAIR])
    )
    pooled = useful[~is_source].assign(origin="pooled")
    return pd.concat([source, pooled], ignore_index=True)


def report_sources(
    qrels: pd.DataFrame, scores: pd.DataFrame, queries: pd.DataFrame
) -> None:
    judged = (
        qrels[qrels["origin"] == "source"][PAIR]
        .merge(scores, on=PAIR)
        .merge(queries[["_id", "type"]], left_on="query-id", right_on="_id")
    )
    shares = (
        judged.groupby("type")["score"]
        .value_counts(normalize=True)
        .unstack(fill_value=0)
        .sort_index(axis="columns")
    )
    print(f"Judge scores (%) on {len(judged)} pooled source pairs, by type:")
    print((shares * 100).round(1).to_string())


def main() -> None:
    windows = expand_windows(load_pairs(pd.read_parquet(POOL_PATH)))
    window_scores = load_scores(SCORES_PATH)
    missing = len(pending_windows(windows, window_scores))
    if missing:
        raise RuntimeError(f"{missing} windows not judged yet: run judge_pool first")

    scores = best_scores(window_scores.astype({"judge_score": int}))
    qrels = build_qrels(pd.read_parquet(QRELS_PATH), scores)
    qrels.to_parquet(QRELS_PATH, index=False)

    print(qrels.groupby(["origin", "score"]).size().to_string())
    report_sources(qrels, scores, pd.read_parquet(DATASET_DIR / "queries.parquet"))


if __name__ == "__main__":
    main()
