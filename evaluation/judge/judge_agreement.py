import pandas as pd
from sklearn.metrics import cohen_kappa_score, confusion_matrix

from evaluation import DATASET_DIR

ANNOTATION_DIR = DATASET_DIR / "judge_annotation"
LABELS = [0, 1, 2]


def load_scores() -> pd.DataFrame:
    judge = pd.read_csv(ANNOTATION_DIR / "judge_scores.csv")
    claude = pd.read_csv(ANNOTATION_DIR / "claude_scores.csv")
    merged = judge.merge(claude, on="pair_id", validate="one_to_one")

    failures = merged["judge_score"].isna().sum()
    if failures:
        print(f"{failures} pairs dropped: the judge returned no score")

    return merged.dropna(subset=["judge_score"]).astype({"judge_score": int})


def exact_agreement(scores: pd.DataFrame) -> float:
    return (scores["judge_score"] == scores["claude_score"]).mean()


def kappa(scores: pd.DataFrame, weights: str | None = None) -> float:
    return cohen_kappa_score(
        scores["claude_score"], scores["judge_score"], labels=LABELS, weights=weights
    )


def confusion(scores: pd.DataFrame) -> pd.DataFrame:
    matrix = confusion_matrix(
        scores["claude_score"], scores["judge_score"], labels=LABELS
    )
    return pd.DataFrame(
        matrix,
        index=pd.Index(LABELS, name="claude"),
        columns=pd.Index(LABELS, name="judge"),
    )


def disagreements(scores: pd.DataFrame) -> pd.DataFrame:
    differing = scores[scores["judge_score"] != scores["claude_score"]]
    return differing[["pair_id", "claude_score", "judge_score"]]


def report(scores: pd.DataFrame) -> None:
    print(f"Pairs compared: {len(scores)}")
    print(f"Exact agreement: {exact_agreement(scores):.2f}")
    print(f"Cohen's kappa: {kappa(scores):.2f}")
    print(f"Cohen's kappa (linear weights): {kappa(scores, 'linear'):.2f}")
    print(f"\nConfusion matrix:\n{confusion(scores)}")
    print(f"\nDisagreements:\n{disagreements(scores).to_string(index=False)}")


if __name__ == "__main__":
    report(load_scores())
