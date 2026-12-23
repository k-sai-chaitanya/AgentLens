"""Choose which conversations a run evaluates, deterministically.

Two modes exist and both are pure functions of the source:

* ``all`` keeps the source order (what the engine always did);
* ``relevant`` ranks conversations against the purpose the person wrote before uploading, so the
  transcripts that match the stated goal are evaluated first.

Relevance is a classic BM25 score over the words the conversation actually contains. It is
deterministic, offline, needs no embedding model, and never sends text anywhere — which is what lets
a passive evaluation stay reproducible. Ties and empty queries fall back to source order, so a query
without matching words never reorders a run.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Sequence

from agentlens.domain.conversation import Conversation

_WORD = re.compile(r"\w+", re.UNICODE)

_STOPWORDS = frozenset(
    {
        "a", "an", "the", "and", "or", "but", "if", "then", "so", "of", "to", "in", "on", "for",
        "with", "at", "by", "from", "as", "is", "are", "was", "were", "be", "been", "being", "it",
        "its", "this", "that", "these", "those", "i", "you", "your", "yours", "we", "our", "ours",
        "they", "their", "theirs", "he", "she", "his", "her", "them", "do", "does", "did", "have",
        "has", "had", "can", "could", "should", "would", "will", "may", "might", "must", "not",
        "no", "yes", "about", "into", "over", "under", "than", "too", "very", "just", "also",
        "more", "most", "some", "any", "each", "how", "what", "when", "where", "why", "who",
        "whom", "which", "there", "here", "all", "both", "either", "neither", "up", "down", "out",
        "off", "again", "further", "once", "same", "other", "such", "only", "own",
    }
)

#: BM25 constants. Small corpus, short documents: defaults tuned for prose work well.
_K1 = 1.2
_B = 0.75


def _tokens(text: str) -> list[str]:
    return [
        token
        for token in (match.group(0).lower() for match in _WORD.finditer(text or ""))
        if len(token) > 1 and token not in _STOPWORDS
    ]


def conversation_text(conversation: Conversation) -> str:
    """Every turn's text, which is what the relevance score reads."""
    return "\n".join(turn.text for turn in conversation.turns)


def relevance_scores(conversations: Sequence[Conversation], purpose: str | None) -> list[float]:
    """One BM25 score per conversation for the stated purpose. Order matches the input."""
    terms = _tokens(purpose or "")
    if not conversations or not terms:
        return [0.0 for _ in conversations]

    documents = [Counter(_tokens(conversation_text(conversation))) for conversation in conversations]
    lengths = [sum(document.values()) for document in documents]
    average_length = (sum(lengths) / len(documents)) or 1.0
    document_frequency = Counter(term for document in documents for term in set(document))

    scores: list[float] = []
    for document, length in zip(documents, lengths, strict=True):
        total = 0.0
        for term in terms:
            frequency = document.get(term, 0)
            if not frequency:
                continue
            weight = document_frequency[term]
            idf = math.log(1.0 + (len(documents) - weight + 0.5) / (weight + 0.5))
            denominator = frequency + _K1 * (1.0 - _B + _B * (length or 1.0) / average_length)
            total += idf * (frequency * (_K1 + 1.0)) / denominator
        scores.append(round(total, 4))
    return scores


def rank_conversations(
    conversations: Sequence[Conversation], purpose: str | None
) -> list[tuple[Conversation, float]]:
    """Conversations ordered by relevance to the purpose; ties keep source order."""
    scores = relevance_scores(conversations, purpose)
    order = sorted(range(len(conversations)), key=lambda index: (-scores[index], index))
    return [(conversations[index], scores[index]) for index in order]


def select_conversations(
    conversations: Sequence[Conversation],
    *,
    mode: str,
    purpose: str | None,
    limit: int,
) -> list[tuple[Conversation, float | None]]:
    """Return up to ``limit`` conversations with their relevance (``None`` in ``all`` mode)."""
    if limit < 1:
        raise ValueError("limit must be at least 1")
    if mode == "all":
        return [(conversation, None) for conversation in conversations[:limit]]
    if mode == "relevant":
        ranked = rank_conversations(conversations, purpose)[:limit]
        return [(conversation, score) for conversation, score in ranked]
    raise ValueError(f"unknown search mode {mode!r}; choose 'all' or 'relevant'")


__all__ = [
    "conversation_text",
    "rank_conversations",
    "relevance_scores",
    "select_conversations",
]
