import pytest

from generation.models import Claim
from generation.verify import is_verified, verified_flags

PASSAGES = [
    "Serialize obj to a JSON\nformatted str.",
    "Deserialize s to a Python object.",
]


def claim(quote: str, passage: int = 1) -> Claim:
    return Claim(text="anything", quote=quote, passage=passage)


@pytest.mark.parametrize(
    "quote",
    ["Serialize obj", "JSON formatted str", "  JSON \n\n formatted  "],
)
def test_quote_present_in_passage_is_verified(quote):
    assert is_verified(claim(quote), PASSAGES)


@pytest.mark.parametrize(
    "quote, passage",
    [
        ("Converts obj to JSON", 1),  # reformulée
        ("serialize obj", 1),  # casse différente
        ("Serialize obj", 2),  # mauvais passage
        ("Deserialize s", 0),  # sans contrôle, passages[-1] serait lu
        ("Serialize obj", 3),  # hors limite
        ("Serialize obj", -1),
        ("", 1),
        ("  \n ", 1),
    ],
)
def test_invalid_quote_is_rejected(quote, passage):
    assert not is_verified(claim(quote, passage), PASSAGES)


@pytest.mark.parametrize(
    "quote",
    [
        "the thread's 'alive' flag",  # apostrophes droites
        '"the thread’s ‘alive’ flag"',  # extrait entouré de guillemets
    ],
)
def test_quote_punctuation_variants_are_verified(quote):
    assert is_verified(claim(quote), ["Read the thread’s ‘alive’ flag."])

@pytest.mark.parametrize(
    "claims, expected",
    [
        ([claim("Serialize obj"), claim("absent")], [True, False]),
        ([claim("absent"), claim("Serialize obj")], [False, True]),
        ([claim("Serialize obj", 0), claim("Serialize obj", 99), claim("")], [False, False, False]),
        ([], []),

    ]
)
def test_verified_flags_keeps_order(claims, expected):
    assert verified_flags(claims, PASSAGES) == expected