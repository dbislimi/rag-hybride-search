from generation.models import Claim, FormattedAnswer, Source
from generation.verify import verified_flags


def format_answer(
    claims: list[Claim], passages: list[str], urls: list[str]
) -> FormattedAnswer:
    affirmations: list[str] = []
    sources: list[Source] = []

    for claim, verified in zip(claims, verified_flags(claims, passages)):
        if not verified:
            affirmations.append(claim.text + " [Not verified]")
            continue
        affirmations.append(claim.text + f" [{len(sources) + 1}]")
        sources.append(
            Source(
                quote=claim.quote.strip().strip('"'),
                url=urls[claim.passage - 1],
            )
        )

    return FormattedAnswer(text=" ".join(affirmations), sources=sources)
