from pathlib import Path

import pandas as pd
from langchain_core.runnables import Runnable
from tqdm import tqdm

from evaluation import DATASET_DIR
from evaluation.judge.judge import Judgment, build_judge_chain, score_pairs
from evaluation.pooling.build_pool import POOL_PATH
from ingestion.build_corpus import OUT_DIR

SCORES_PATH = DATASET_DIR / "pool_scores.parquet"
MAX_WINDOW_CHARS = 20_000
BATCH_SIZE = 50
KEYS = ["query-id", "corpus-id", "window"]


def load_questions() -> pd.DataFrame:
    queries = pd.read_parquet(DATASET_DIR / "queries.parquet")
    return queries[["_id", "text"]].rename(
        columns={"_id": "query-id", "text": "question"}
    )


def load_documents() -> pd.DataFrame:
    units = pd.read_parquet(OUT_DIR / "all_units.parquet")
    units["corpus-id"] = units["_id"].str.rsplit("::", n=1).str[0]
    return (
        units.groupby("corpus-id", as_index=False)["text"]
        .agg("\n\n".join)
        .rename(columns={"text": "document"})
    )


def load_pairs(pool: pd.DataFrame) -> pd.DataFrame:
    return pool.merge(load_questions(), on="query-id", validate="many_to_one").merge(
        load_documents(), on="corpus-id", validate="many_to_one"
    )


def split_document(document: str, max_chars: int = MAX_WINDOW_CHARS) -> list[str]:
    if len(document) <= max_chars:
        return [document]
    path, _, body = document.partition("\n")
    size = max_chars - len(path) - 1
    return [f"{path}\n{body[i : i + size]}" for i in range(0, len(body), size)]


def expand_windows(pairs: pd.DataFrame) -> pd.DataFrame:
    windows = pairs.assign(document=pairs["document"].map(split_document)).explode(
        "document"
    )
    windows["window"] = windows.groupby(["query-id", "corpus-id"]).cumcount()
    return windows.reset_index(drop=True)


def load_scores(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame(columns=[*KEYS, "judge_score", "judge_reason"])
    return pd.read_parquet(path)


def pending_windows(windows: pd.DataFrame, scores: pd.DataFrame) -> pd.DataFrame:
    done = pd.MultiIndex.from_frame(scores[KEYS])
    return windows[~pd.MultiIndex.from_frame(windows[KEYS]).isin(done)]


def save_scores(scores: pd.DataFrame, path: Path) -> None:
    temporary = path.with_suffix(".tmp")
    scores.to_parquet(temporary, index=False)
    temporary.replace(path)


def judge_batch(
    batch: pd.DataFrame, judge: Runnable[dict[str, str], Judgment]
) -> pd.DataFrame:
    batch = batch.assign(pair_id=range(len(batch)))
    judged = batch.merge(score_pairs(batch, judge), on="pair_id")
    judged = judged.dropna(subset=["judge_score"]).astype({"judge_score": int})
    return judged[[*KEYS, "judge_score", "judge_reason"]]


def judge_windows(
    windows: pd.DataFrame, judge: Runnable[dict[str, str], Judgment], path: Path
) -> pd.DataFrame:
    scores = load_scores(path)
    pending = pending_windows(windows, scores)
    print(f"{len(windows) - len(pending)} already judged, {len(pending)} to judge")

    for start in tqdm(range(0, len(pending), BATCH_SIZE), desc="Judging"):
        judged = judge_batch(pending.iloc[start : start + BATCH_SIZE], judge)
        if judged.empty:
            raise RuntimeError("A whole batch failed: is the LLM server running?")
        scores = judged if scores.empty else pd.concat([scores, judged])
        save_scores(scores, path)
    return scores


if __name__ == "__main__":
    pairs = load_pairs(pd.read_parquet(POOL_PATH))
    windows = expand_windows(pairs)
    scores = judge_windows(windows, build_judge_chain(), SCORES_PATH)
    print(f"{len(scores)}/{len(windows)} windows judged, saved to {SCORES_PATH}")
