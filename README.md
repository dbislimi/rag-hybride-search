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
uv run python -m cli                  # or ask questions in the terminal
```

The first run downloads the reranker from Hugging Face and builds the indexes, which takes time and disk space. Indexes are stored in `indexes/` and reused afterwards. If the corpus, the chunking or the embedding model changes, delete `indexes/python-3.12-docs/`.

### Test

```bash
uv run pytest
```

The tests cover quote verification, answer formatting, query splitting, the LangGraph workflow and the API, including its error codes. They replace the models with fakes, so they need neither Ollama nor the corpus.

## Retrieval results

685 queries over 6,633 chunks, 50 candidates per query. Relevance is judged per documentation section, not per chunk. There are three types of query:

| Type | Queries | What it tests |
| --- | ---: | --- |
| `identifier` | 228 | The question quotes an exact identifier from the section |
| `paraphrase` | 359 | The question describes a need without using API names |
| `multi` | 98 | Two sections are needed to answer |

Scores × 100. Recall@5 is the share of the expected sections found in the top 5 sections. The LLM receives the top 5 chunks, which can cover fewer than 5 sections (see [Generation results](#generation-results)).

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
uv run python -m evaluation.retrieval.build_rankings   # run every method once, about 25 minutes
uv run python -m evaluation.retrieval.evaluate         # score the cached rankings, a few seconds
```

Run `build_rankings` again after any change to retrieval, chunking or the queries. It reads the cached sub-questions in `evaluation/cache/subqueries.parquet`; after a change to the queries or the splitting prompt, delete that file and run `uv run python -m evaluation.retrieval.split_queries`. On a 6 GB GPU, let Ollama unload the LLM before starting the reranker. Hybrid weights are set in `HYBRID_VARIANTS` (`build_rankings.py`), cutoffs and candidate count in `EvalConfig` (`eval_model.py`).

The queries and relevance judgments are versioned in `evaluation/dataset/`. To rebuild them, run these modules of `evaluation.queries` in order: `build_queries_sample`, `generate_identifier_queries`, `generate_paraphrase_queries`, `build_neighbor_pairs`, `generate_multi_queries`, `build_dataset`. The generated questions, before filtering, are in `evaluation/dataset/candidates/`, and the `multi` queries kept after review are listed in `evaluation/dataset/multi_review.csv`. Script outputs such as rankings and answers go to `evaluation/cache/`.

### Possible improvement: pooled judgments

Only the source sections count as relevant today, so a method is penalised when it returns another section that also answers the question. Pooling would fix this: take the top 10 of every method, have the local LLM grade each section 0, 1 or 2, then add those graded 1 or 2 to the relevance judgments.

**The code is written, but the grading was not run to the end because of the compute time.** The 13,926 question-section pairs make 14,905 LLM calls, about 8 hours on the 6 GB GPU used here. No result in this README uses pooled judgments.

```bash
uv run python -m evaluation.queries.build_queries_sample   # writes the section texts
uv run python -m evaluation.judgments.build_pool
uv run python -m evaluation.judgments.judge_pool           # about 8 hours, resumes where it stopped
uv run python -m evaluation.judgments.build_qrels          # updates qrels.parquet
```

The judge itself was checked on small samples. On 24 annotated pairs, it agrees with a Claude reference on 75% to 83% of the grades, depending on the run. In a separate review of 20 non-source sections it graded 2, Claude agreed on 11 and would have graded 8 as partial and 1 as irrelevant. This measures agreement between two LLMs, not accuracy against a human.

## Generation results

One run of the local LLM on 188 questions: 50 of each type, drawn with a fixed seed, plus 38 questions the documentation cannot answer (third-party libraries, newer Python versions and invented APIs, written and reviewed by Claude, then checked against the corpus with `evaluation.judgments.check_unanswerable`). Passages are the 5 chunks that `/ask` would send.

### Retrieval as the LLM sees it

In 104 of the 188 questions the 5 chunks cover fewer than 5 sections. This costs little: on the 150 answerable questions, the share of source sections retrieved is 89.3 in the 5 chunks against 90.0 in the top 5 sections.

### Answers and refusals

| Situation | Answers | Refuses |
| --- | ---: | ---: |
| All source sections in the passages | 122 | 4 |
| At least one source section missing | 17 | 7 |
| The documentation has no answer | 0 | 38 |

All 38 unanswerable questions were refused. With every source in the passages, the model still refused 4 times out of 126. An answer given with a source missing is not necessarily wrong, since another section may be enough; these 17 have not been reviewed.

### Verified claims

427 of 471 claims (90.7%) have their quote in the cited passage.

| | `identifier` | `paraphrase` | `multi` |
| --- | ---: | ---: | ---: |
| Verified claims (%) | 93.3 | 88.4 | 90.6 |

Of 139 answers, 111 are fully verified, 25 partly and 3 not at all. Of the 44 unverified claims, 5 quote another passage than the one cited; the other 39 do not appear word for word in any passage.

### Latency

On a 6 GB GPU, each stage measured separately after a warm-up call, so the total is a sum of stages rather than a timed request. A real request can be slower: the reranker and the LLM share the GPU, and Ollama may then run part of the LLM on the CPU.

| Seconds per question | Median | 95th percentile |
| --- | ---: | ---: |
| Hybrid search | 0.012 | 0.024 |
| Reranking | 0.96 | 1.04 |
| Generation | 5.53 | 8.59 |
| Total | 6.53 | 9.55 |

No model output failed to parse.

### Examples

| Case | Question | What happened |
| --- | --- | --- |
| Success | What does the IOBase abstract base class define for streams? | Three claims, all verified |
| Correct refusal | How do I send a POST request with a JSON body using requests? | Refused: `requests` is not in the documentation |
| False refusal | How does loop.getaddrinfo mitigate thread pool executor delays? | Refused, although the first passage says how |
| Wrong passage number | What does `__iadd__()` do when `a_tuple[i] += [item]` raises an exception? | The quote is in passage 2, the model cited passage 3, so the claim is marked unverified |

### Run it

```bash
uv run python -m evaluation.answers.build_passages     # retrieval, a few minutes
uv run python -m evaluation.answers.generate_answers   # about 16 minutes, resumes where it stopped
uv run python -m evaluation.answers.report             # no model
```

Delete `evaluation/cache/answers.parquet` after a change to the prompt or the passages, otherwise the old answers are kept.

## Limitations

- A verified quote proves that the text exists in the passage, not that it supports the claim. Whether the answers are correct has not been measured.
- The check is strict and the 4B model does not always copy quotes exactly or cite the right passage.
- The generation figures come from a single run on a sample of 188 questions.
- Relevant sections other than the source are counted as misses, because the [pooled judgments](#possible-improvement-pooled-judgments) were not computed.
- Model names and the Ollama URL are constants in the code, not configuration.
- Built for English questions over a single corpus.

## Next steps

- Run the [pooled judgments](#possible-improvement-pooled-judgments) on a faster GPU and measure retrieval again.
- Find another way to rank the second section higher on `multi` questions.
- Measure the LangGraph workflow in `generation/graph.py`, which retries unverified claims and reformulates refused questions. It is written and tested, but not connected to the API.
- Check that each quote actually supports its claim.

## Project structure

```text
├── cli.py          # Ask questions in the terminal
├── paths.py        # Every shared file and folder
├── ingestion/      # HTML parsing, chunking and corpus building
├── retrieval/      # BM25, dense retrieval, RRF and reranking
├── generation/     # Prompt, LCEL chain, quote verification and LangGraph workflow (not connected yet)
├── api/            # FastAPI service
├── evaluation/
│   ├── queries/    # Generate the benchmark questions
│   ├── judgments/  # LLM judge, its checks and optional pooling
│   ├── retrieval/  # Rank every query and score the methods
│   ├── answers/    # Generate and check the answers
│   ├── dataset/    # Queries, relevance judgments and reviews
│   ├── cache/      # Script outputs, some take hours to compute
│   └── results/    # History of retrieval scores
├── tests/
├── data/           # Documentation and corpus (not versioned)
└── indexes/        # BM25 and dense indexes (not versioned)
```
