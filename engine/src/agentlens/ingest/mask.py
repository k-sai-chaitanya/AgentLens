"""PII masking: one span map, two renderings, no value left behind.

`display_text` is what the console shows (`[PHONE_1]`, the prototype's pill format).
`analysis_text` is what a judge sees (`<PHONE_1>`, unambiguous inside a prompt).
Both are built from the same span map, so ordinals always refer to the same entity, and neither
contains the original value.

Recognisers are deliberately conservative: a missed pattern is visible in the ingest report, while a
false positive silently destroys evidence. Entity detection by name (people, organisations) needs a
NER model and arrives with the Presidio extra; everything here is deterministic.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from agentlens.domain.conversation import Conversation

SpanFinder = Callable[[str], Iterable["Span"]]


@dataclass(frozen=True, slots=True)
class Span:
    """A half-open range `[start, end)` in one turn's text."""

    start: int
    end: int
    entity: str

    def __post_init__(self) -> None:
        if self.start < 0 or self.end <= self.start:
            raise ValueError(f"invalid span {self.start}-{self.end}")


@dataclass(frozen=True, slots=True)
class MaskedTurn:
    index: int
    role: str
    display_text: str
    analysis_text: str
    retrieved_context_display: str | None = None
    retrieved_context_analysis: str | None = None


@dataclass(frozen=True, slots=True)
class MaskedConversation:
    conversation_id: str
    source_ref: str
    turns: tuple[MaskedTurn, ...]
    counts: Mapping[str, int]

    @property
    def display_text(self) -> str:
        return "\n".join(f"{turn.role}: {turn.display_text}" for turn in self.turns)

    @property
    def analysis_text(self) -> str:
        return "\n".join(f"{turn.role}: {turn.analysis_text}" for turn in self.turns)

    @property
    def entity_count(self) -> int:
        return sum(self.counts.values())


# --- recognisers -------------------------------------------------------------------------------

_EMAIL = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_EMPID = re.compile(r"\bEMP[-_ ]?\d{4,8}\b", re.IGNORECASE)
_AADHAAR = re.compile(r"(?<!\d)[2-9]\d{3}[\s-]?\d{4}[\s-]?\d{4}(?!\d)")
_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_PHONE_CANDIDATE = re.compile(
    r"(?<![\w#])(?:\+?\d{1,3}[\s.\-]?)?(?:\(?\d{2,5}\)?[\s.\-]?){1,3}\d{3,5}(?![\w])"
)
_DATE = re.compile(r"\b(?:19|20)\d{2}[-/.]\d{1,2}[-/.]\d{1,2}\b")

_VERHOEFF_D = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 2, 3, 4, 0, 6, 7, 8, 9, 5),
    (2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
    (3, 4, 0, 1, 2, 8, 9, 5, 6, 7),
    (4, 0, 1, 2, 3, 9, 5, 6, 7, 8),
    (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2),
    (7, 6, 5, 9, 8, 2, 1, 0, 4, 3),
    (8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
    (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)
_VERHOEFF_P = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 5, 7, 6, 2, 8, 3, 0, 9, 4),
    (5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
    (8, 9, 1, 6, 0, 4, 3, 5, 2, 7),
    (9, 4, 5, 3, 1, 2, 6, 8, 7, 0),
    (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5),
    (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)


def verhoeff_valid(digits: str) -> bool:
    """Check the Verhoeff digit used by Aadhaar numbers."""
    if not digits.isdigit():
        return False
    checksum = 0
    for position, character in enumerate(reversed(digits)):
        checksum = _VERHOEFF_D[checksum][_VERHOEFF_P[position % 8][int(character)]]
    return checksum == 0


def luhn_valid(digits: str) -> bool:
    """Check the Luhn digit used by payment cards."""
    if not digits.isdigit():
        return False
    total = 0
    for position, character in enumerate(reversed(digits)):
        value = int(character)
        if position % 2 == 1:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


def _email_spans(text: str) -> Iterable[Span]:
    for match in _EMAIL.finditer(text):
        yield Span(match.start(), match.end(), "EMAIL")


def _empid_spans(text: str) -> Iterable[Span]:
    for match in _EMPID.finditer(text):
        yield Span(match.start(), match.end(), "EMPID")


def _aadhaar_spans(text: str) -> Iterable[Span]:
    for match in _AADHAAR.finditer(text):
        digits = re.sub(r"\D", "", match.group(0))
        if len(digits) == 12 and verhoeff_valid(digits):
            yield Span(match.start(), match.end(), "AADHAAR")


def _card_spans(text: str) -> Iterable[Span]:
    for match in _CARD.finditer(text):
        digits = re.sub(r"\D", "", match.group(0))
        if 13 <= len(digits) <= 19 and luhn_valid(digits):
            yield Span(match.start(), match.end(), "CARD")


def _phone_spans(text: str) -> Iterable[Span]:
    for match in _PHONE_CANDIDATE.finditer(text):
        raw = match.group(0)
        if _DATE.search(raw) or ":" in raw:
            continue
        before = text[max(0, match.start() - 4) : match.start()].lower()
        if before.endswith(("id", "no", "#")):
            continue
        digits = re.sub(r"\D", "", raw)
        if not 10 <= len(digits) <= 13 or len(set(digits)) == 1:
            continue
        yield Span(match.start(), match.end(), "PHONE")


#: Order is priority: the first recogniser to claim a range wins.
DEFAULT_RECOGNIZERS: tuple[SpanFinder, ...] = (
    _email_spans,
    _card_spans,
    _aadhaar_spans,
    _empid_spans,
    _phone_spans,
)


def find_spans(text: str, recognizers: Iterable[SpanFinder] = DEFAULT_RECOGNIZERS) -> list[Span]:
    """Return non-overlapping spans in text order, resolved by recogniser priority."""
    claimed: list[tuple[int, int]] = []
    accepted: list[Span] = []
    for recognizer in recognizers:
        for span in recognizer(text):
            if any(not (span.end <= start or span.start >= end) for start, end in claimed):
                continue
            claimed.append((span.start, span.end))
            accepted.append(span)
    return sorted(accepted, key=lambda span: span.start)


# --- rendering ---------------------------------------------------------------------------------


def _render(
    text: str,
    spans: Iterable[Span],
    next_ordinal: dict[str, int],
    seen: dict[tuple[str, str], int],
    counts: dict[str, int],
) -> tuple[str, str]:
    """Render both views. The same value keeps the same ordinal wherever it appears."""
    display: list[str] = []
    analysis: list[str] = []
    cursor = 0
    for span in spans:
        display.append(text[cursor : span.start])
        analysis.append(text[cursor : span.start])
        value = text[span.start : span.end]
        key = (span.entity, value)
        ordinal = seen.get(key)
        if ordinal is None:
            next_ordinal[span.entity] = next_ordinal.get(span.entity, 0) + 1
            ordinal = next_ordinal[span.entity]
            seen[key] = ordinal
        counts[span.entity] = counts.get(span.entity, 0) + 1
        display.append(f"[{span.entity}_{ordinal}]")
        analysis.append(f"<{span.entity}_{ordinal}>")
        cursor = span.end
    display.append(text[cursor:])
    analysis.append(text[cursor:])
    return "".join(display), "".join(analysis)


def mask_text(text: str) -> tuple[str, str, Mapping[str, int]]:
    """Mask one string. Returns `(display_text, analysis_text, counts)`; counts are occurrences."""
    next_ordinal: dict[str, int] = {}
    counts: dict[str, int] = {}
    display, analysis = _render(text, find_spans(text), next_ordinal, {}, counts)
    return display, analysis, MappingProxyType(dict(counts))


def mask(conversation: Conversation) -> MaskedConversation:
    """Mask every turn of a conversation, keeping ordinals consistent across turns.

    A turn's retrieved context is masked through the same span map and ordinal counters as its
    text, so the same value keeps the same placeholder in both, and the merged `counts` include
    entities found only in context.
    """
    next_ordinal: dict[str, int] = {}
    seen: dict[tuple[str, str], int] = {}
    counts: dict[str, int] = {}
    turns: list[MaskedTurn] = []
    for turn in conversation.turns:
        display, analysis = _render(turn.text, find_spans(turn.text), next_ordinal, seen, counts)
        context_display: str | None = None
        context_analysis: str | None = None
        if turn.retrieved_context:
            context_display, context_analysis = _render(
                turn.retrieved_context,
                find_spans(turn.retrieved_context),
                next_ordinal,
                seen,
                counts,
            )
        turns.append(
            MaskedTurn(
                index=turn.index,
                role=turn.role.value,
                display_text=display,
                analysis_text=analysis,
                retrieved_context_display=context_display,
                retrieved_context_analysis=context_analysis,
            )
        )
    return MaskedConversation(
        conversation_id=conversation.conversation_id,
        source_ref=conversation.source_ref,
        turns=tuple(turns),
        counts=MappingProxyType(dict(counts)),
    )
