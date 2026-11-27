"""Evidence verification: a finding is only as good as the turn it cites.

The rule is deliberately mechanical, because a judge must never be able to pass verification by
quoting something that is not in the conversation. Code checks the cited turn exists, the quote is
long enough to carry a claim, the quote is not a bare acknowledgement, and the quote actually appears
in that turn.

Judges see `analysis_text` (`<PHONE_1>`); the console shows `display_text` (`[PHONE_1]`). Both
renderings are canonicalised before comparison, so a judge can cite a placeholder and the console can
still highlight it.

What this does not do: it does not decide whether the quote *supports* the claim about the metric. That
is a semantic judgement, and pretending a substring check makes it would be worse than naming the
limit. ADR 0004 records it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final

from agentlens.ingest.mask import MaskedConversation

MIN_QUOTE_CHARS: Final[int] = 10

_BOILERPLATE: Final[frozenset[str]] = frozenset(
    {
        "got it",
        "great",
        "hello",
        "hey",
        "hi",
        "no",
        "noted",
        "ok",
        "okay",
        "sure",
        "thank you",
        "thanks",
        "yes",
    }
)

_PLACEHOLDER = re.compile(r"[<\[][A-Z]+_\d+[>\]]")
_PUNCTUATION = re.compile(r"[^\w\s]+", re.UNICODE)
_WHITESPACE = re.compile(r"\s+", re.UNICODE)


@dataclass(frozen=True, slots=True)
class Citation:
    """A turn index and the exact text the judge says supports its finding."""

    turn: int
    quote: str


@dataclass(frozen=True, slots=True)
class VerifiedCitation:
    """The result of checking one citation. `view` is where the quote was found."""

    turn: int
    quote: str
    verified: bool
    reason: str
    view: str = "analysis"


def _canonical(text: str) -> str:
    """Normalise whitespace, case and placeholder delimiters for comparison."""
    unified = _PLACEHOLDER.sub(lambda match: f"\u00ab{match.group(0)[1:-1]}\u00bb", text)
    return _WHITESPACE.sub(" ", unified).strip().casefold()


def _word_form(text: str) -> str:
    return _WHITESPACE.sub(" ", _PUNCTUATION.sub(" ", text)).strip().casefold()


def verify_citations(
    masked: MaskedConversation,
    citations: Iterable[Citation],
) -> tuple[VerifiedCitation, ...]:
    """Verify every citation against the conversation it claims to come from."""
    turns = {turn.index: turn for turn in masked.turns}
    verified: list[VerifiedCitation] = []
    for citation in citations:
        turn = turns.get(citation.turn)
        if turn is None:
            verified.append(
                VerifiedCitation(
                    citation.turn,
                    citation.quote,
                    False,
                    f"turn {citation.turn} does not exist",
                )
            )
            continue

        quote = citation.quote.strip()
        if len(quote) < MIN_QUOTE_CHARS:
            verified.append(
                VerifiedCitation(
                    citation.turn,
                    quote,
                    False,
                    f"quote is shorter than {MIN_QUOTE_CHARS} characters",
                )
            )
            continue
        if len(quote.split()) < 2:
            verified.append(
                VerifiedCitation(citation.turn, quote, False, "quote is a single word")
            )
            continue
        if _word_form(quote) in _BOILERPLATE:
            verified.append(
                VerifiedCitation(citation.turn, quote, False, "quote is a bare acknowledgement")
            )
            continue

        needle = _canonical(quote)
        raw = _WHITESPACE.sub(" ", quote).strip().casefold()
        if raw in _WHITESPACE.sub(" ", turn.analysis_text).strip().casefold():
            verified.append(VerifiedCitation(citation.turn, quote, True, "ok", "analysis"))
            continue
        if raw in _WHITESPACE.sub(" ", turn.display_text).strip().casefold():
            verified.append(VerifiedCitation(citation.turn, quote, True, "ok", "display"))
            continue
        if needle in _canonical(turn.analysis_text):
            verified.append(VerifiedCitation(citation.turn, quote, True, "ok", "analysis"))
            continue
        if needle in _canonical(turn.display_text):
            verified.append(VerifiedCitation(citation.turn, quote, True, "ok", "display"))
            continue

        verified.append(
            VerifiedCitation(
                citation.turn,
                quote,
                False,
                f"quote does not appear in turn {citation.turn}",
            )
        )
    return tuple(verified)


def all_verified(citations: Iterable[VerifiedCitation]) -> bool:
    """True only when there is at least one citation and every one of them verified."""
    items = tuple(citations)
    return bool(items) and all(item.verified for item in items)


__all__ = [
    "MIN_QUOTE_CHARS",
    "Citation",
    "VerifiedCitation",
    "all_verified",
    "verify_citations",
]
