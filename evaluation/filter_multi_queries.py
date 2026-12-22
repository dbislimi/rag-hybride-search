import pandas as pd

from evaluation import DATASET_DIR
from evaluation.build_queries_sample import filter_units
from evaluation.generate_multi_queries import CANDIDATES_PATH, UNITS_PATH
from evaluation.judge import build_judge_chain, score_pairs

CHECKED_PATH = DATASET_DIR / "multi_checked.parquet"


def control_pairs(candidates: pd.DataFrame, units: pd.Series) -> pd.DataFrame:
    pairs = []
    for i, row in candidates.iterrows():
        text_a, text_b = units[row["unit_a"]], units[row["unit_b"]]
        for label, document in (
            ("a", text_a),
            ("b", text_b),
            ("ab", f"{text_a}\n\n{text_b}"),
        ):
            pairs.append(
                {"pair_id": f"{i}-{label}", "question": row["question"], "document": document}
            )
    return pd.DataFrame(pairs)


def add_control(candidates: pd.DataFrame, units: pd.Series) -> pd.DataFrame:
    scores = score_pairs(control_pairs(candidates, units), build_judge_chain())
    scores[["row", "label"]] = scores["pair_id"].str.split("-", expand=True)
    by_row = scores.pivot(index="row", columns="label", values="judge_score")
    by_row.index = by_row.index.astype(int)
    checked = candidates.join(
        by_row.rename(columns={"a": "score_a", "b": "score_b", "ab": "score_ab"})
    )
    checked["needs_both"] = checked["score_ab"] > checked[["score_a", "score_b"]].max(axis=1)
    return checked


if __name__ == "__main__":
    units = filter_units(pd.read_parquet(UNITS_PATH)).set_index("parent_id")["text"]
    candidates = pd.read_parquet(CANDIDATES_PATH)
    candidates = candidates[candidates["status"] == "ok"].reset_index(drop=True)
    checked = add_control(candidates, units)
    checked.to_parquet(CHECKED_PATH, index=False)
    print(f"{len(checked)} candidates, {checked['needs_both'].sum()} need both units")
