import re
from pathlib import Path

from bs4 import BeautifulSoup, element
from langchain_core.documents import Document
from langchain_text_splitters import HTMLSemanticPreservingSplitter

DATA_DIR = Path(__file__).parent.parent / "data"
DOC_DIR = DATA_DIR / "python-3.12-docs-html"

MAX_CHUNK_SIZE = 1500
CHUNK_OVERLAP = 150

LEVELS = ["Chapter", "Section", "Subsection"]


def pre_to_fence(pre: element.Tag) -> str:
    div = pre.find_parent("div", class_=re.compile(r"^highlight-"))
    lang = (
        next(c for c in div["class"] if c.startswith("highlight-"))[10:] if div else ""
    )
    return f"```{lang}\n{pre.get_text()}\n```"


splitter = HTMLSemanticPreservingSplitter(
    headers_to_split_on=[("h1", LEVELS[0]), ("h2", LEVELS[1]), ("h3", LEVELS[2])],
    max_chunk_size=MAX_CHUNK_SIZE,
    chunk_overlap=CHUNK_OVERLAP,
    elements_to_preserve=["pre"],
    custom_handlers={"pre": pre_to_fence},
    preserve_links=False,
    normalize_text=False,
)


def section_anchors(main_content: element.Tag) -> dict[tuple[str, ...], str]:
    anchors, path = {}, [None] * len(LEVELS)
    for h in main_content.find_all(["h1", "h2", "h3"]):
        depth = int(h.name[1]) - 1
        path[depth:] = [h.get_text().strip()] + [None] * (len(LEVELS) - depth - 1)
        section = h.find_parent("section")
        if section and section.get("id"):
            anchors.setdefault(tuple(t for t in path if t), section["id"])
    return anchors


def find_anchor(anchors: dict, titles: tuple[str, ...]) -> str | None:
    if not titles or titles in anchors:
        return anchors.get(titles)
    same = [a for path, a in anchors.items() if path[-1] == titles[-1]]
    return same[0] if len(same) == 1 else None


def propagate_headers(docs: list[Document], chapter: str | None):
    """Complete doc.metadata with missing h1, h2, h3"""
    state: dict[str, str | None] = {level: None for level in LEVELS}
    state[LEVELS[0]] = chapter

    for doc in docs:
        for i, level in enumerate(LEVELS):
            if level in doc.metadata:
                state[level] = doc.metadata[level]
                for deeper in LEVELS[i + 1 :]:
                    state[deeper] = None
                break
        hierarchy = {k: v for k, v in state.items() if v}
        others = {k: v for k, v in doc.metadata.items() if k not in LEVELS}
        doc.metadata = {**hierarchy, **others}


def inject_breadcrumb(docs: list[Document]):
    for doc in docs:
        titles = [
            re.sub(r"^(?:\d+\.)+\s+", "", doc.metadata[level])  # regex: x.y.z.
            for level in LEVELS
            if level in doc.metadata
        ]
        if not titles:
            continue
        breadcrumb = " > ".join(titles)
        doc.page_content = f"{breadcrumb}\n{doc.page_content}"


def enrich_metadata_with_link(file: Path, docs: list[Document], anchors: dict):
    relative_html = file.relative_to(DOC_DIR).as_posix()
    doc_url = f"https://docs.python.org/3.12/{relative_html}"
    for doc in docs:
        titles = tuple(doc.metadata[l].strip() for l in LEVELS if l in doc.metadata)
        anchor = find_anchor(anchors, titles)
        doc.metadata["source"] = f"{doc_url}#{anchor}" if anchor else doc_url


def parse_html(
    file_path: Path, splitter: HTMLSemanticPreservingSplitter
) -> list[Document]:
    soup = BeautifulSoup(file_path.read_text(encoding="utf-8"), "html.parser")

    main_content = soup.find("div", {"role": "main"})
    if not main_content:
        return []

    for garbage in main_content.find_all(
        ["a", "span"],
        class_=["headerlink", "footnote-reference", "fn-bracket", "brackets", "label"],
    ):
        garbage.decompose()

    for tag in main_content.find_all(["a", "code", "span", "em", "strong", "cite"]):
        tag.unwrap()

    anchors = section_anchors(main_content)
    docs = splitter.split_text(str(main_content))

    chapter_tag = main_content.find("h1")
    chapter = chapter_tag.get_text() if chapter_tag else None
    propagate_headers(docs, chapter)
    enrich_metadata_with_link(file_path, docs, anchors)
    inject_breadcrumb(docs)

    return docs


if __name__ == "__main__":
    for i, doc in enumerate(
        parse_html(DOC_DIR / "tutorial" / "classes.html", splitter)
    ):
        print(f"=== CHUNK {i} ({len(doc.page_content)} chars) ===")
        print("METADATA :", doc.metadata)
        print("-" * 40)
        print(doc.page_content)
        print("=" * 60 + "\n")
