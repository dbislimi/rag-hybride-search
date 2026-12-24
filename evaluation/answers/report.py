import json

import pandas as pd

from evaluation import DATASET_DIR, RANKINGS_PATH
from evaluation.answers.build_passages import load_sample
from evaluation.answers.generate_answers import ANSWERS_PATH
from generation.models import Claim
from generation.verify import verified_flags
from retrieval.retrievers import load_corpus

BENCHMARK_METHOD = "hybrid balanced + rerank"


def sections_by_query(passages: pd.DataFrame) -> pd.Series:
    sections = passages["chunk-id"].str.rsplit("::", n=1).str[0]
    return sections.groupby(passages["query-id"]).agg(set)


def add_retrieval(sample: pd.DataFrame, sections: pd.Series, column: str) -> pd.DataFrame:
    recalls = [
        len(set(sources) & sections[query_id]) / len(sources)
        for query_id, sources in zip(sample["_id"], sample["source_ids"])
    ]
    return sample.assign(**{column: recalls})


def situation(row: pd.Series) -> str:
    if row["type"] == "unanswerable":
        return "no answer exists"
    return "all sources retrieved" if row["chunk_recall"] == 1 else "source missing"


def behaviour(answerable: bool | None) -> str:
    if pd.isna(answerable):
        return "error"
    return "answers" if answerable else "refuses"


def texts_by_query(passages: pd.DataFrame, corpus_by_id: pd.DataFrame) -> pd.Series:
    ordered = passages.sort_values(["query-id", "rank"])
    texts = corpus_by_id.loc[ordered["chunk-id"], "text"].to_numpy()
    return ordered.assign(text=texts).groupby("query-id")["text"].agg(list)


def check_claims(results: pd.DataFrame, texts: pd.Series) -> pd.DataFrame:
    rows = []
    for query_id, query_type, claims in zip(
        results["_id"], results["type"], results["claims"]
    ):
        parsed = [Claim(**claim) for claim in json.loads(claims)]
        rows.extend(
            {"query-id": query_id, "type": query_type, "verified": verified}
            for verified in verified_flags(parsed, texts[query_id])
        )
    return pd.DataFrame(rows)


def print_verification(claims: pd.DataFrame) -> None:
    print("\nVerified claims")
    table = claims.groupby("type")["verified"].agg(["sum", "count", "mean"])
    table.loc["all"] = claims["verified"].agg(["sum", "count", "mean"])
    table = table.astype({"sum": int, "count": int})
    table["mean"] = (table["mean"].astype(float) * 100).round(1)
    print(table.to_string())

    per_answer = claims.groupby("query-id")["verified"].mean()
    print(f"\nAnswers with claims: {len(per_answer)}")
    print(f"  every claim verified: {(per_answer == 1).sum()}")
    print(f"  some claims verified: {per_answer.between(0, 1, inclusive='neither').sum()}")
    print(f"  no claim verified: {(per_answer == 0).sum()}")


def print_latency(passages: pd.DataFrame, answers: pd.DataFrame) -> None:
    retrieval = passages.drop_duplicates("query-id")[
        ["query-id", "search_s", "rerank_s"]
    ]
    times = retrieval.merge(
        answers[["query-id", "generate_s"]], on="query-id", validate="one_to_one"
    ).set_index("query-id")
    times["total_s"] = times.sum(axis=1)
    print("\nLatency per question (seconds)")
    print(times.quantile([0.5, 0.95]).T.round(3).to_string())


def select_examples(results: pd.DataFrame, claims: pd.DataFrame) -> dict[str, str]:
    verified = results["_id"].map(claims.groupby("query-id")["verified"].mean())
    situations = results.apply(situation, axis=1)
    behaviours = results["answerable"].map(behaviour)
    answers = behaviours == "answers"
    refuses = behaviours == "refuses"
    complete = situations == "all sources retrieved"
    cases = {
        "verified answer": complete & answers & (verified == 1),
        "false refusal": complete & refuses,
        "unverified claim": answers & (verified < 1),
        "answer with a source missing": (situations == "source missing") & answers,
        "correct refusal": (situations == "no answer exists") & refuses,
    }
    return {
        name: results.loc[mask, "_id"].iloc[0]
        for name, mask in cases.items()
        if mask.any()
    }


def print_example(name: str, row: pd.Series, texts: list[str]) -> None:
    print(f"\n--- {name} ({row['_id']}, {row['type']})")
    print(f"Question: {row['text']}")
    parsed = [Claim(**claim) for claim in json.loads(row["claims"])]
    if not parsed:
        print("Refused.")
    for claim, verified in zip(parsed, verified_flags(parsed, texts)):
        mark = "verified" if verified else "NOT verified"
        print(f"- [{mark}] {claim.text}")
        print(f"  quote (passage {claim.passage}): {claim.quote}")


def main() -> None:
    sample = load_sample()
    answerable = sample[sample["type"] != "unanswerable"]

    passages = pd.read_parquet(DATASET_DIR / "passages.parquet")
    answerable = add_retrieval(answerable, sections_by_query(passages), "chunk_recall")

    rankings = pd.read_parquet(RANKINGS_PATH)
    top_sections = rankings[
        (rankings["method"] == BENCHMARK_METHOD) & (rankings["rank"] <= 5)
    ]
    top_sections = top_sections.groupby("query-id")["corpus-id"].agg(set)
    answerable = add_retrieval(answerable, top_sections, "section_recall")

    print("Recall of the source sections (x 100)")
    recalls = answerable.groupby("type")[["section_recall", "chunk_recall"]].mean()
    recalls.loc["all"] = answerable[["section_recall", "chunk_recall"]].mean()
    print((recalls * 100).round(1).to_string())

    answers = pd.read_parquet(ANSWERS_PATH)
    results = sample[["_id", "type", "text"]].merge(
        answerable[["_id", "chunk_recall"]], on="_id", how="left"
    )
    results = results.merge(
        answers, left_on="_id", right_on="query-id", validate="one_to_one"
    )

    print("\nAnswers and refusals")
    table = pd.crosstab(
        results.apply(situation, axis=1).rename("situation"),
        results["answerable"].map(behaviour).rename("model"),
        margins=True,
    )
    print(table.to_string())

    corpus_by_id = load_corpus().set_index("_id")
    texts = texts_by_query(passages, corpus_by_id)
    claims = check_claims(results, texts)
    print_verification(claims)
    print_latency(passages, answers)

    by_id = results.set_index("_id", drop=False)
    for name, query_id in select_examples(results, claims).items():
        print_example(name, by_id.loc[query_id], texts[query_id])


if __name__ == "__main__":
    main()
