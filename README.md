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

When the passages do not answer the question, `answerable` is `false` and both `text` and `sources` are empty. The API returns 422 for an invalid question, 502 when the model output cannot be parsed and 503 when the LLM server is unreachable.

## Getting started

### Prerequisites

Python 3.11 or newer, [uv](https://docs.astral.sh/uv/) and a running [Ollama](https://ollama.com/) server on `localhost:11434`.

### Install

```bash
git clone https://github.com/dbislimi/rag-hybride-search.git
cd rag-hybride-search
uv sync
ollama pull znbang/bge:small-en-v1.5-f16
ollama create qwen3.5:4b-16k -f generation/Modelfile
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

685 queries over 6,633 chunks, 50 candidates per query. Relevance is judged per documentation section, not per chunk. There are three types of query:

| Type | Queries | What it tests |
| --- | ---: | --- |
| `identifier` | 228 | The question quotes an exact identifier from the section |
| `paraphrase` | 359 | The question describes a need without using API names |
| `multi` | 98 | Two sections are needed to answer |

Scores × 100. Recall@5 is the share of the expected sections found in the top 5, which is what the LLM receives.

| Method | NDCG@10 | Recall@5 |
| --- | ---: | ---: |
| BM25 | 68.12 | 75.91 |
| Dense | 74.83 | 84.82 |
| Dense + reranking | 81.95 | 89.64 |
| Hybrid 1:1 | 76.38 | 85.40 |
| Hybrid 1:1 + reranking | **82.77** | **90.88** |

NDCG@10 by query type:

| Method | `identifier` | `paraphrase` | `multi` |
| --- | ---: | ---: | ---: |
| BM25 | 89.5 | 57.0 | 59.3 |
| Dense | 82.6 | 73.0 | 63.7 |
| Dense + reranking | 91.5 | 78.8 | 71.4 |
| Hybrid 1:1 | 88.6 | 71.1 | 67.2 |
| Hybrid 1:1 + reranking | 92.9 | 79.1 | 72.7 |

- Reranking gives the largest gain: +7.1 points over dense retrieval, +6.4 over hybrid.
- BM25 is better than dense retrieval on identifiers, and much worse on paraphrases.
- After reranking, hybrid search stays ahead of dense retrieval by a small margin (+0.8 overall). No confidence interval has been computed yet.
- `multi` is the weak point. The best method finds 78% of the expected sections, but has both of them in the top 5 for only 61% of the questions.

### Query splitting: tested, not kept

A `multi` question was searched with a single query, so I tried splitting it. The local LLM first decides whether the question has two subjects. If it does, each sub-question is retrieved and reranked on its own, and the two rankings are interleaved, one section at a time.

| Hybrid 1:1 + reranking | Without splitting | With splitting |
| --- | ---: | ---: |
| `multi`: both sections in the top 5 | 61.2 | 62.2 |
| Recall@5, all queries | 90.88 | 90.80 |
| NDCG@10, `paraphrase` | 79.1 | 78.3 |

- The model split 67 of 98 `multi` questions, 23 of 359 `paraphrase` questions and no `identifier` question.
- On `multi`, 8 questions gained their second section in the top 5 and 7 lost it. The net gain of one question is noise.
- In the split `multi` questions, 30 expected sections were still outside the top 5: 12 ranked 6 to 10, 14 ranked 11 to 30, and 4 lower or absent.

The API therefore still uses a single query. Asking the model to fill a `two_subjects` boolean before writing the sub-questions is what stopped it from splitting almost every question.

### How to read these numbers

- The queries were generated by a local LLM from documentation sections. `multi` queries were then reviewed by a stronger LLM (Claude), not by a human.
- Only the source sections count as relevant. Another section that also answers the question is scored as a miss.
- `identifier` queries favour BM25 by construction, so compare methods by type.
- The two sections of a `multi` query were chosen for their similar embeddings, so these results may not carry over to questions about unrelated subjects.
- No query targets the C API, although those pages are indexed.
- The scores compare methods during development; they are not an absolute measure of quality.

The history of runs is in [`evaluation/results/evaluation_history.json`](evaluation/results/evaluation_history.json). Runs made on different query sets cannot be compared.

### Run the benchmark

```bash
uv run python -m evaluation.build_rankings   # run every method once, about 25 minutes
uv run python -m evaluation.evaluate         # score the cached rankings, a few seconds
```

Run `build_rankings` again after any change to retrieval, chunking or the queries. It reads the cached sub-questions in `evaluation/dataset/subqueries.parquet`; after a change to the queries or the splitting prompt, delete that file and run `uv run python -m evaluation.builders.split_queries`. On a 6 GB GPU, let Ollama unload the LLM before starting the reranker. Hybrid weights are set in `HYBRID_VARIANTS` (`build_rankings.py`), cutoffs and candidate count in `EvalConfig` (`eval_model.py`).

The queries and relevance judgments are versioned in `evaluation/dataset/`. To rebuild them, run these modules of `evaluation.builders` in order: `build_queries_sample`, `generate_identifier_queries`, `generate_paraphrase_queries`, `build_neighbor_pairs`, `generate_multi_queries`, `build_dataset`. The `multi` queries kept after review are listed in `evaluation/dataset/multi_review.csv`.

### Pooled judgments (in progress)

To stop penalising sections that are relevant but are not the source, the top 10 of every method is pooled and graded 0, 1 or 2 by the local LLM. Sections graded 1 or 2 are then added to the relevance judgments. **The results above do not include this step yet.**

```bash
uv run python -m evaluation.builders.build_queries_sample   # writes the section texts
uv run python -m evaluation.pooling.build_pool
uv run python -m evaluation.pooling.judge_pool              # several hours, resumes where it stopped
uv run python -m evaluation.pooling.build_qrels             # updates qrels.parquet
```

On 24 annotated pairs, the judge agrees with a Claude reference on 75% to 83% of the grades, depending on the run. In a separate review of 20 non-source sections it graded 2, Claude agreed on 11 and would have graded 8 as partial and 1 as irrelevant. This measures agreement between two LLMs on small samples, not accuracy against a human.

## Limitations

- A verified quote proves that the text exists in the passage, not that it supports the claim.
- The check is strict and the 4B model does not always copy quotes exactly. Some answers come back entirely `[Not verified]`.
- Generation quality has not been evaluated yet, only retrieval.
- A section never returned by any method is never judged, even after pooling.
- Model names and the Ollama URL are constants in the code, not configuration.
- Built for English questions over a single corpus.

## Next steps

- Finish the pooled judgments and measure retrieval again.
- Find another way to rank the second section higher on `multi` questions.
- Send unverified claims back to the model for a second attempt.
- Check that each quote actually supports its claim.
- Evaluate generated answers, including questions the documentation cannot answer.

## Project structure

```text
├── ingestion/      # HTML parsing, chunking and corpus building
├── retrieval/      # BM25, dense retrieval, RRF and reranking
├── generation/     # Prompt, LCEL chain, quote verification and CLI
├── api/            # FastAPI service
├── evaluation/     # Retrieval benchmark: builders/, judge/, pooling/, dataset/ and results/
├── tests/
├── data/           # Documentation and corpus (not versioned)
└── indexes/        # BM25 and dense indexes (not versioned)
```
