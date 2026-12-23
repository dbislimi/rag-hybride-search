import gc

import pandas as pd
import torch
from tqdm import tqdm

from evaluation import DATASET_DIR
from evaluation.build_rankings import get_predictions, to_sections
from evaluation.eval_model import EvalConfig
from evaluation.judge.judge import build_judge_chain
from evaluation.pooling.judge_pool import expand_windows, judge_windows, load_documents
from retrieval.reranker import get_reranker
from retrieval.retrievers import BM25Retriever, DenseRetriever, load_corpus

QUESTIONS_PATH = DATASET_DIR / "unanswerable.csv"
SCORES_PATH = DATASET_DIR / "unanswerable_scores.parquet"


def build_pool(questions: pd.DataFrame, config: EvalConfig) -> pd.DataFrame:
    bm25 = BM25Retriever()
    dense = DenseRetriever()
    corpus_by_id = load_corpus().set_index("_id")

    rows = []
    for query_id, text in tqdm(
        zip(questions["_id"], questions["text"]), total=len(questions), desc="Ranking"
    ):
        predictions = get_predictions(text, bm25, dense, corpus_by_id, config, [text])
        unit_ids = dict.fromkeys(
            unit_id
            for chunk_ids in predictions.values()
            for unit_id in to_sections(chunk_ids)[: config.k]
        )
        rows.extend({"query-id": query_id, "corpus-id": i} for i in unit_ids)
    return pd.DataFrame(rows)


def free_reranker() -> None:
    get_reranker.cache_clear()
    gc.collect()
    torch.cuda.empty_cache()


def main() -> None:
    questions = pd.read_csv(QUESTIONS_PATH)
    pool = build_pool(questions, EvalConfig())
    free_reranker()

    pairs = pool.merge(
        questions[["_id", "text"]].rename(
            columns={"_id": "query-id", "text": "question"}
        ),
        on="query-id",
    ).merge(load_documents(), on="corpus-id", validate="many_to_one")
    scores = judge_windows(expand_windows(pairs), build_judge_chain(), SCORES_PATH)

    best = scores.groupby("query-id")["judge_score"].max()
    questions["best_score"] = questions["_id"].map(best)
    print("\nBest judge score per question, by category:")
    print(pd.crosstab(questions["category"], questions["best_score"]).to_string())
    print("\nQuestions with a section graded 2:")
    for row in questions[questions["best_score"] == 2].itertuples():
        print(f"- {row._1} {row.text}")


if __name__ == "__main__":
    main()
