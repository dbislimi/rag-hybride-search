import pandas as pd
from langchain_core.exceptions import OutputParserException
from langchain_core.runnables import Runnable
from pydantic import ValidationError
from tqdm import tqdm

from evaluation import DATASET_DIR, SUBQUERIES_PATH
from generation.chain import build_split_chain, to_subqueries
from generation.models import SubQueries

SAVE_EVERY = 20


def load_rows() -> list[dict]:
    if not SUBQUERIES_PATH.exists():
        return []
    return pd.read_parquet(SUBQUERIES_PATH).to_dict("records")


def save_rows(rows: list[dict]) -> None:
    pd.DataFrame(rows).to_parquet(SUBQUERIES_PATH, index=False)


def split(question: str, chain: Runnable[dict, SubQueries]) -> list[str]:
    try:
        output = chain.invoke({"question": question})
    except (OutputParserException, ValidationError):
        return [question]
    if not output.two_subjects:
        return [question]
    return to_subqueries(question, output.queries)


def count_splits(queries: pd.DataFrame, rows: list[dict]) -> pd.DataFrame:
    split_ids = {row["query-id"] for row in rows if row["rank"] == 2}
    is_split = queries["_id"].isin(split_ids)
    return is_split.groupby(queries["type"]).agg(["sum", "count"])


def main() -> None:
    queries = pd.read_parquet(DATASET_DIR / "queries.parquet")
    rows = load_rows()
    done = {row["query-id"] for row in rows}
    todo = queries[~queries["_id"].isin(done)]
    chain = build_split_chain()

    for count, (query_id, text) in enumerate(
        tqdm(
            zip(todo["_id"], todo["text"]),
            total=len(todo),
            desc="Splitting queries",
        ),
        start=1,
    ):
        rows.extend(
            {"query-id": query_id, "rank": rank, "text": subquery}
            for rank, subquery in enumerate(split(text, chain), start=1)
        )
        if count % SAVE_EVERY == 0:
            save_rows(rows)
    save_rows(rows)

    print("\nQueries split in two, by type")
    print(count_splits(queries, rows).rename(columns={"sum": "split", "count": "total"}))


if __name__ == "__main__":
    main()
