"""Every file and folder shared between modules."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent

# Documentation and corpus
DOC_DIR = ROOT / "data" / "python-3.12-docs-html"
CORPUS_DIR = ROOT / "data" / "python-3.12-docs"
CORPUS_PATH = CORPUS_DIR / "corpus.parquet"
ALL_UNITS_PATH = CORPUS_DIR / "all_units.parquet"
SAMPLE_UNITS_PATH = CORPUS_DIR / "sample_units.parquet"

# Search indexes
INDEX_DIR = ROOT / "indexes" / CORPUS_DIR.name
BM25_DIR = INDEX_DIR / "bm25"
DENSE_DIR = INDEX_DIR / "dense"

# Evaluation: reference data
DATASET_DIR = ROOT / "evaluation" / "dataset"
QUERIES_PATH = DATASET_DIR / "queries.parquet"
QRELS_PATH = DATASET_DIR / "qrels.parquet"
UNANSWERABLE_PATH = DATASET_DIR / "unanswerable.csv"
MULTI_REVIEW_PATH = DATASET_DIR / "multi_review.csv"
JUDGE_ANNOTATION_DIR = DATASET_DIR / "judge_annotation"

# Evaluation: generated questions, before filtering
CANDIDATES_DIR = DATASET_DIR / "candidates"
NEIGHBOR_PAIRS_PATH = CANDIDATES_DIR / "neighbor_pairs.parquet"
IDENTIFIER_CANDIDATES_PATH = CANDIDATES_DIR / "identifier_candidates.parquet"
PARAPHRASE_CANDIDATES_PATH = CANDIDATES_DIR / "paraphrase_candidates.parquet"
MULTI_CANDIDATES_PATH = CANDIDATES_DIR / "multi_candidates.parquet"

# Evaluation: script outputs that can be computed again
CACHE_DIR = ROOT / "evaluation" / "cache"
SUBQUERIES_PATH = CACHE_DIR / "subqueries.parquet"
RANKINGS_PATH = CACHE_DIR / "rankings.parquet"
POOL_PATH = CACHE_DIR / "pool.parquet"
POOL_SCORES_PATH = CACHE_DIR / "pool_scores.parquet"
UNANSWERABLE_SCORES_PATH = CACHE_DIR / "unanswerable_scores.parquet"
PASSAGES_PATH = CACHE_DIR / "passages.parquet"
ANSWERS_PATH = CACHE_DIR / "answers.parquet"

HISTORY_PATH = ROOT / "evaluation" / "results" / "evaluation_history.json"
