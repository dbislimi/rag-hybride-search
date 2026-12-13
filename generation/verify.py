from generation.models import Claim

QUOTES = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"'})


def normalize(s: str):
    return " ".join(s.translate(QUOTES).split())


def is_verified(claim: Claim, passages: list[str]) -> bool:
    if not 1 <= claim.passage <= len(passages):
        return False
    quote = normalize(claim.quote).strip('"')
    return bool(quote) and quote in normalize(passages[claim.passage - 1])

def verified_flags(claims: list[Claim], passages: list[str]) -> list[bool]:
    return [is_verified(claim, passages) for claim in claims]