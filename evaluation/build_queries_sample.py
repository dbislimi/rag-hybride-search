import pandas as pd
from langchain_text_splitters import HTMLSemanticPreservingSplitter

from ingestion.build_corpus import OUT_DIR, build_corpus
from ingestion.parse_html import LEVELS, pre_to_fence

SAMPLE_PATH = OUT_DIR / "sample_units.parquet"
MIN_CHARS, MAX_CHARS = 600, 6000
QUOTAS = {
    "library": 60,
    "tutorial": 40,
    "reference": 40,
    "howto": 25,
    "faq": 15,
    "c-api": 10,
    "using": 10
}
SEED = 42

unit_splitter = HTMLSemanticPreservingSplitter(
    headers_to_split_on=[("h1", LEVELS[0]), ("h2", LEVELS[1]), ("h3", LEVELS[2])],
    max_chunk_size=100_000,
    chunk_overlap=0,
    elements_to_preserve=["pre"],
    custom_handlers={"pre": pre_to_fence},
    preserve_links=False,
    normalize_text=False,
)


def parent_of(ids: pd.Series):
    return ids.str.rsplit("::", n=1).str[0]


def filter_units(df: pd.DataFrame) -> pd.DataFrame:
    res = df.assign(parent_id=parent_of(df["_id"]))
    res = res[~res["parent_id"].duplicated(keep=False)]
    res = res[res["text"].str.len().between(MIN_CHARS, MAX_CHARS)]
    return res

def sample_units(df: pd.DataFrame, quotas: dict[str,int], seed: int) -> pd.DataFrame:
    df = df.assign(folder=df["parent_id"].str.split("/", n=1).str[0])
    parts = []
    for folder, n in quotas.items():
        group = df[df["folder"] == folder]
        k = min(n, len(group))
        parts.append(group.sample(n=k, random_state=seed))
    return pd.concat(parts)

def main():
    out = OUT_DIR / "tmp_units.parquet"
    df: pd.DataFrame

    if not out.exists():
        out.parent.mkdir(exist_ok=True)
        df = build_corpus(unit_splitter)
        df.to_parquet(out, index=False)
    else:
        df = pd.read_parquet(out)

    filtered = filter_units(df)
    sample = sample_units(filtered, QUOTAS, SEED).reset_index(drop=True)
    sample.to_parquet(SAMPLE_PATH)

if __name__ == "__main__":
    main()
