from collections import defaultdict
from pathlib import Path

import pandas as pd
from langchain_text_splitters import HTMLSemanticPreservingSplitter

from ingestion.parse_html import DATA_DIR, DOC_DIR, LEVELS, parse_html, splitter

OUT_DIR = DATA_DIR / "python-3.12-docs"

EXCLUDED_DIRS = {"_sources", "_static"}
EXCLUDED_ROOT = {
    "contents.html",
    "py-modindex.html",
    "search.html",
    "index.html",
    "license.html",
    "copyright.html",
    "download.html",
}
WHATSNEW_KEEP = {"3.12.html", "3.11.html"}


def iter_doc_files(root: Path):
    for f in sorted(root.rglob("*.html")):
        rel = f.relative_to(root)
        top = rel.parts[0]
        if top in EXCLUDED_DIRS:
            continue
        if len(rel.parts) == 1:
            if f.name in EXCLUDED_ROOT or f.name.startswith("genindex"):
                continue
        elif top == "whatsnew" and f.name not in WHATSNEW_KEEP:
            continue
        yield f


def build_corpus(splitter: HTMLSemanticPreservingSplitter) -> pd.DataFrame:
    rows = []
    for f in iter_doc_files(DOC_DIR):
        rel = f.relative_to(DOC_DIR).as_posix()
        counters = defaultdict(int)

        for doc in parse_html(f, splitter):
            titles = [v for l in LEVELS if (v := doc.metadata.get(l))]
            parent_id = "#".join([rel, *titles])
            i = counters[parent_id]
            counters[parent_id] += 1
            
            rows.append(
                {
                    "_id": f"{parent_id}::{i}",
                    "title": next(
                        (val for l in reversed(LEVELS) if (val := doc.metadata.get(l))),
                        "",
                    ),
                    "text": doc.page_content,
                    "source": doc.metadata["source"],
                    "chapter": doc.metadata.get("Chapter"),
                    "section": doc.metadata.get("Section"),
                    "subsection": doc.metadata.get("Subsection"),
                }
            )
    return pd.DataFrame(rows)


if __name__ == "__main__":
    out = OUT_DIR / "corpus.parquet"
    out.parent.mkdir(exist_ok=True)
    df = build_corpus(splitter)
    df.to_parquet(out, index=False)
    print(f"{len(df)} chunks -> {out}")
