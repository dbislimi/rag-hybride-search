# RAG Hybrid Search

A work-in-progress RAG project aiming to answer questions over a document corpus using hybrid search and verifiable sources.

The goal is to combine keyword and semantic retrieval, rerank relevant passages, and generate answers with citations that can be checked against their sources. The project is at an early stage: the current code explores the retrieval pipeline, while answer generation, citation verification and an API are planned.

## Project direction

```text
Documents → chunking → lexical and vector indexes
Question  → hybrid retrieval → RRF → reranking → relevant passages
          → answer generation → citation verification → answer and sources
```

Current experiments use local indexes and models, so the final stack may evolve.

## Current progress

The first step explores BM25, dense retrieval, weighted Reciprocal Rank Fusion (RRF) and cross-encoder reranking. An evaluation on the **Python 3.12 documentation** helps compare these approaches during development; it is a personal experiment, not the final project evaluation.

## Current retrieval pipeline

1. Parse the Python 3.12 HTML documentation and split it into chunks by section.
2. Build a BM25 index and dense document embeddings, cached locally for subsequent runs.
3. Retrieve candidates with BM25 and cosine similarity, then combine their rankings using weighted RRF.
4. Optionally rerank the candidates with a cross-encoder.
5. Compare methods using mean NDCG@10 on a reproducible set of LLM-generated queries. Retrieved chunks are grouped by section before scoring.

The evaluation compares BM25, dense retrieval, dense retrieval with reranking, and several weighted hybrid variants, each with and without reranking. Answer generation and citation verification are still to come.

## Retrieval results

Mean NDCG@10 × 100 over 190 queries on the Python 3.12 documentation (6,633 chunks), with 50 candidates per query:

| Method | Without reranking | With reranking |
| --- | ---: | ---: |
| BM25 | 51.18 | not measured |
| Dense | 72.30 | **77.86** |
| Hybrid, BM25:dense 2:1 | 64.64 | 71.53 |
| Hybrid, BM25:dense 1:1 | 68.05 | 77.64 |
| Hybrid, BM25:dense 1:2 | 70.50 | 77.86 |
| Hybrid, BM25:dense 5:95 | 73.62 | 77.86 |

- Reranking gives the largest gain over dense retrieval alone (+5.6 points).
- Hybrid search has not shown a clear benefit so far: the best variant without reranking is only 1.3 points above dense retrieval.
- When the dense weight is at least twice the BM25 weight, the 50 fused candidates are the same set as the 50 dense candidates (with `rrf_k = 60`), so reranked scores are identical to dense + reranking.

Each query was generated from a single section, which is its only relevant result. These scores are useful to compare methods during development, not as an absolute measure of quality. The full history is in `evaluation/results/evaluation_history.json`.

## Current stack

- **Python 3.11+** and [uv](https://docs.astral.sh/uv/)
- **BM25** with `bm25s`
- **Embeddings** with `znbang/bge:small-en-v1.5-f16` served by Ollama
- **Reranking** with `BAAI/bge-reranker-v2-m3` and Sentence Transformers
- **Dataset**: [Python 3.12 documentation](https://docs.python.org/3.12/download.html) (HTML)

## Getting started

### Prerequisites

Install Python 3.11 or newer, uv and [Ollama](https://ollama.com/). Start the Ollama server and pull the embedding model:

```bash
ollama serve
```

In another terminal:

```bash
ollama pull znbang/bge:small-en-v1.5-f16
```

The application connects to Ollama at `http://localhost:11434/v1/`. The first run also downloads the reranker model from Hugging Face and builds the indexes, which can take time and disk space.

### Installation and running the experiment

```bash
git clone https://github.com/dbislimi/rag-hybride-search.git
cd rag-hybride-search
uv sync
# Extract the HTML documentation archive into data/python-3.12-docs-html/
uv run python -m ingestion.build_corpus
uv run python -m evaluation.evaluate
```

The script prints mean NDCG@10 multiplied by 100 for each method and records the configuration and scores in `evaluation/results/evaluation_history.json`. Indexes are stored in `indexes/` and reused on later runs. If the corpus, chunking or embedding model changes, remove `indexes/python-3.12-docs/` before evaluating again.

The queries and relevance judgments are versioned in `evaluation/dataset/`. To regenerate them:

```bash
ollama create qwen3.5:4b-16k -f evaluation/Modelfile
uv run python -m evaluation.build_queries_sample
uv run python -m evaluation.generate_queries
```

## Configuration

Edit `EvalConfig` in `evaluation/evaluate.py` to change the sample size, random seed, number of candidates or evaluation cutoff. Defaults are 200 queries, seed 42, 50 candidates and a cutoff of 10. Hybrid weights are defined in `HYBRID_VARIANTS`; model names are defined in `retrieval/retrievers.py` and `retrieval/reranker.py`. Chunk size and overlap are defined in `ingestion/parse_html.py`.

## Project structure

```text
├── ingestion/              # HTML parsing, chunking and corpus building
├── retrieval/              # BM25, dense retrieval, RRF and reranking
├── evaluation/
│   ├── evaluate.py         # Run and record the benchmark
│   ├── eval_model.py       # Evaluation history models
│   ├── build_queries_sample.py
│   ├── generate_queries.py
│   ├── dataset/            # Queries and relevance judgments
│   └── results/            # Evaluation history
├── data/                   # Documentation and corpus (not versioned)
├── pyproject.toml
└── uv.lock
```
