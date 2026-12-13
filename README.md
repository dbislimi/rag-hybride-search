# RAG Hybrid Search

Question answering over the Python 3.12 documentation, with hybrid retrieval, cross-encoder reranking and quotes that are checked against their sources. Everything runs locally: embeddings and generation through Ollama, reranking with Sentence Transformers.

The pipeline works end to end, from HTML pages to a FastAPI endpoint. It is still a learning project: see [Limitations](#limitations).

## How it works

```text
Python docs (HTML) → chunks by section → BM25 index + dense embeddings

Question → BM25 top 50 ─┐
                        ├→ weighted RRF → reranker → 5 passages
Question → dense top 50 ┘
         → LLM (structured claims + quotes) → quote check → answer + sources
```

1. **Ingestion** parses the HTML documentation, splits it by section and keeps a link to the exact anchor on docs.python.org.
2. **Retrieval** runs BM25 and cosine similarity, merges the two rankings with Reciprocal Rank Fusion, then reranks the 50 candidates with a cross-encoder.
3. **Generation** is a LangChain (LCEL) chain that returns a list of claims, each with the passage it comes from and a quote from that passage.
4. **Verification** checks that each quote appears in the cited passage, ignoring whitespace and typographic quotes. A claim that fails is kept but marked `[Not verified]`, and gets no source.

## API

| Route | Description |
| --- | --- |
| `GET /health` | Returns `{"status": "ok"}` |
| `POST /ask` | Takes a `question` (1 to 500 characters), returns the answer and its sources |

```bash
curl -X POST http://127.0.0.1:8000/ask \
  -H 'Content-Type: application/json' \
  -d '{"question": "How does a context manager work?"}'
```

Example response, shortened to the first two claims:

```json
{
  "answerable": true,
  "text": "A context manager is an object that defines the runtime context to be established when executing a with statement. [1] The context manager handles the entry into, and the exit from, the desired runtime context for the execution of the block of code. [2]",
  "sources": [
    {
      "quote": "A context manager is an object that defines the runtime context to be established when executing a with statement.",
      "url": "https://docs.python.org/3.12/reference/datamodel.html#with-statement-context-managers"
    },
    {
      "quote": "The context manager handles the entry into, and the exit from, the desired runtime context for the execution of the block of code.",
      "url": "https://docs.python.org/3.12/reference/datamodel.html#with-statement-context-managers"
    }
  ]
}
```

When the passages do not answer the question, `answerable` is `false` and both `text` and `sources` are empty. The API returns 422 for an invalid question, 502 when the model output cannot be parsed and 503 when the generation step cannot reach the LLM server.

## Getting started

### Prerequisites

Python 3.11 or newer, [uv](https://docs.astral.sh/uv/) and a running [Ollama](https://ollama.com/) server on `localhost:11434`.

### Install

```bash
git clone https://github.com/dbislimi/rag-hybride-search.git
cd rag-hybride-search
uv sync
ollama pull znbang/bge:small-en-v1.5-f16
ollama create qwen3.5:4b-16k -f evaluation/Modelfile
```

Download the HTML archive of the [Python 3.12 documentation](https://docs.python.org/3.12/download.html), extract it into `data/python-3.12-docs-html/`, then build the corpus:

```bash
uv run python -m ingestion.build_corpus
```

### Run

```bash
uv run uvicorn api.main:app           # HTTP API, docs at http://127.0.0.1:8000/docs
uv run python -m generation.answer    # or ask questions in the terminal
```

The first run downloads the reranker from Hugging Face and builds the indexes, which takes time and disk space. Indexes are stored in `indexes/` and reused afterwards. If the corpus, the chunking or the embedding model changes, delete `indexes/python-3.12-docs/`.

### Test

```bash
uv run pytest
```

The tests cover quote verification, answer formatting and the API, including its error codes. They replace the models with fakes, so they need neither Ollama nor the corpus.

## Retrieval results

Mean NDCG@10 × 100 over 190 queries on 6,633 chunks, with 50 candidates per query:

| Method | Without reranking | With reranking |
| --- | ---: | ---: |
| BM25 | 51.18 | not measured |
| Dense | 72.30 | **77.86** |
| Hybrid, BM25:dense 2:1 | 64.64 | 71.53 |
| Hybrid, BM25:dense 1:1 | 68.05 | 77.64 |
| Hybrid, BM25:dense 1:2 | 70.50 | 77.86 |
| Hybrid, BM25:dense 5:95 | 73.62 | 77.86 |

- Reranking gives the largest gain over dense retrieval alone (+5.6 points).
- Hybrid search has not shown a clear benefit on this query set: the best variant without reranking is 1.3 points above dense retrieval.
- When the dense weight is at least twice the BM25 weight, the 50 fused candidates are the same set as the 50 dense candidates (with `rrf_k = 60`), so reranked scores are identical to dense + reranking.
- The API uses the 1:1 weighting, 0.2 point below the best reranked score.

Each query was generated by an LLM from a single section, which is its only relevant result. The scores compare methods during development; they are not an absolute measure of quality. The full history is in [`evaluation/results/evaluation_history.json`](evaluation/results/evaluation_history.json).

To run the benchmark again:

```bash
uv run python -m evaluation.evaluate
```

The queries and relevance judgments are versioned in `evaluation/dataset/`. To regenerate them, run `evaluation.build_queries_sample` then `evaluation.generate_queries`. Sample size, seed, candidate count and cutoff are set in `EvalConfig`, hybrid weights in `HYBRID_VARIANTS`.

## Limitations

- A verified quote proves that the text exists in the passage, not that it supports the claim.
- The check is strict and the 4B model does not always copy quotes exactly. Some answers come back entirely `[Not verified]`.
- Generation quality has not been evaluated yet, only retrieval.
- Model names and the Ollama URL are constants in the code, not configuration.
- Built for English questions over a single corpus.

## Next steps

- Send unverified claims back to the model for a second attempt.
- Check that each quote actually supports its claim.
- Evaluate generated answers, including questions the documentation cannot answer.

## Project structure

```text
├── ingestion/      # HTML parsing, chunking and corpus building
├── retrieval/      # BM25, dense retrieval, RRF and reranking
├── generation/     # Prompt, LCEL chain, quote verification and CLI
├── api/            # FastAPI service
├── evaluation/     # Retrieval benchmark, dataset and history
├── tests/
├── data/           # Documentation and corpus (not versioned)
└── indexes/        # BM25 and dense indexes (not versioned)
```
