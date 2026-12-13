from generation.formatting import format_answer
from generation.models import Claim, Source

PASSAGES = [
    "Serialize obj to a JSON\nformatted str.",
    "Deserialize s to a Python object.",
]
URLS = ["url-1", "url-2"]


def test_format_answer_marks_unverified():
    claims = [Claim(text="First.", quote="absent", passage=1)]
    result = format_answer(claims, PASSAGES, URLS)

    assert result.text == "First. [Not verified]"
    assert result.sources == []


def test_format_answer_numbers_sources_in_order():
    claims = [
        Claim(text="First.", quote="Serialize obj", passage=1),
        Claim(text="Second.", quote="absent", passage=1),
        Claim(text="Third.", quote="Python object", passage=2),
    ]
    result = format_answer(claims, PASSAGES, URLS)
    assert (
        result.text
        == f"{claims[0].text} [1] {claims[1].text} [Not verified] {claims[2].text} [2]"
    )
    assert result.sources == [
        Source(quote=claims[0].quote, url=URLS[0]),
        Source(quote=claims[2].quote, url=URLS[1]),
    ]
