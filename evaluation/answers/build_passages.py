import time

import pandas as pd
from tqdm import tqdm

from evaluation import DATASET_DIR
from retrieval.fusion import hybrid_candidates
from retrieval.reranker import rerank
from retrieval.retrievers import BM25Retriever, DenseRetriever, load_corpus


def load_sample(per_type: int = 50, seed: int = 42) -> pd.DataFrame:
    queries = pd.read_parquet(DATASET_DIR / "queries.parquet")
    unanswerable = pd.read_csv(DATASET_DIR / "unanswerable.csv").assign(
        type="unanswerable"
    )

    sample = queries.groupby("type").sample(n=per_type, random_state=seed)
    sample = pd.concat([sample, unanswerable])

    return sample


def retrieve(
    query_id: str,
    text: str,
    bm25,
    dense,
    corpus_by_id: pd.DataFrame,
    k: int = 5,
    candidate_k: int = 50,
) -> list[dict]:
    start_hybrid = time.perf_counter()
    candidate_ids = [
        doc_id for doc_id, _ in hybrid_candidates(text, bm25, dense, candidate_k)
    ]
    start_rerank = time.perf_counter()
    reranked = [doc_id for doc_id, _ in rerank(text, candidate_ids, corpus_by_id, k=k)]
    elapsed_hybrid = start_rerank - start_hybrid
    elapsed_rerank = time.perf_counter() - start_rerank

    return [
        {
            "query-id": query_id,
            "rank": r,
            "chunk-id": cid,
            "search_s": elapsed_hybrid,
            "rerank_s": elapsed_rerank,
        }
        for r, cid in enumerate(reranked, start=1)
    ]


if __name__ == "__main__":
    sample = load_sample()
    bm25 = BM25Retriever()
    dense = DenseRetriever()
    corpus_by_id = load_corpus().set_index("_id")
    retrieve("", "", bm25, dense, corpus_by_id)

    rows = []
    for query_id, text in tqdm(
        zip(sample["_id"], sample["text"]), desc="Retrieving docs", total=len(sample)
    ):
        rows.extend(retrieve(query_id, text, bm25, dense, corpus_by_id))
    passages = pd.DataFrame(rows)
    print(passages.drop_duplicates("query-id")[["search_s", "rerank_s"]].median())
    passages.to_parquet(DATASET_DIR / "passages.parquet")
