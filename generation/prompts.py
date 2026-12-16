from langchain_core.prompts import ChatPromptTemplate

SYSTEM_PROMPT = """You answer questions about Python 3.12 using only the passages in the user message.

Return a list of claims. Each claim has:
- text: one sentence of your answer, in your own words. The copy of the passage goes in quote, never here.
- passage: the id of the passage that supports this sentence.
- quote: the words from that passage that prove it.

Rules:
- Copy each quote character for character from one passage. Do not rephrase, fix, shorten with "..." or merge two places.
- Keep each quote short: one sentence or one line.
- Use only what the passages say, never your own knowledge.
- Write between 1 and 4 claims. Read all passages first. The text fields, read one after the other, must form one natural paragraph: first the general idea, then the details, each sentence following from the previous one with linking words.
- If the passages do not answer the question, set answerable to false and claims to []."""

GENERATE_PROMPT = ChatPromptTemplate.from_messages(
    [
        ("system", SYSTEM_PROMPT),
        ("human", "{passages}\n\nQuestion: {question}{feedback}"),
    ]
)


def format_passages(passages: list[str]) -> str:
    return "\n\n".join(
        f"<passage id={i}>\n{text}\n</passage>"
        for i, text in enumerate(passages, start=1)
    )


REFORMULATE_SYSTEM_PROMPT = """You rewrite questions to search the Python 3.12 documentation.
Rewrite the user's question as a single search query that uses the vocabulary of the documentation: replace casual words with technical terms, name the relevant module, statement or built-in when you know it, and keep every important detail.
Do not answer the question.
Output only the rewritten query, on one line, with no quotes and no explanation."""

REFORMULATE_PROMPT = ChatPromptTemplate.from_messages(
    [("system", REFORMULATE_SYSTEM_PROMPT), ("human", "{question}")]
)
