import pandas as pd

from evaluation import DATASET_DIR, RANKINGS_PATH
from evaluation.eval_model import EvalConfig

POOL_PATH = DATASET_DIR / "pool.parquet"


def build_pool(config: EvalConfig) -> pd.DataFrame:
    rankings = pd.read_parquet(RANKINGS_PATH)
    rankings = rankings[rankings["rank"] <= config.k]
    rankings = rankings[["query-id", "corpus-id"]].drop_duplicates(keep="first")

    return rankings


def main() -> None:
    pool = build_pool(EvalConfig())
    pool.to_parquet(POOL_PATH, index=False)

    sizes = pool.groupby("query-id").size()
    print(f"{len(pool)} pairs for {len(sizes)} queries")
    print(
        f"Units per query: min {sizes.min()}, mean {sizes.mean():.1f}, max {sizes.max()}"
    )


if __name__ == "__main__":
    main()
