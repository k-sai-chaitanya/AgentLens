# ADR 0004 — Evidence verification is mechanical, and a failed check removes the score

Status: accepted (Release 1)

## Context

Every judge finding must cite a turn, and the product rule is that the citation is checked in code
rather than trusted. Two questions follow, and they have different answers:

1. Can code tell whether the quoted text *supports* the claim about the metric? No. That is a semantic
   judgement, and building a second model to make it would replace one unverified judge with two.
2. What should happen when the mechanical check fails? Keeping the finding at half confidence was the
   first implementation. That contradicts the rule that an uncited number never reaches a score: a
   judge quoting a turn that does not contain its quote could still move a dimension.

## Decision

Code checks four things and nothing more: the cited turn exists, the quote is at least ten characters
and two words, the quote is not a bare acknowledgement such as "thanks", and the quote appears in that
turn (after whitespace, case and placeholder-delimiter canonicalisation, in either the display or the
analysis rendering).

Every citation on a finding must pass. A judge finding that fails is retained in
`ConversationResult.rejected` with its rationale and `scored: false` — a reviewer can see what the judge
claimed and why it was rejected — but it contributes to no metric score, no dimension, no coverage
figure and no verdict. `ConversationResult.findings` holds only records that passed the gate.

`rejected` also holds a judge claim that verified but lost to a deterministic violation. There `scored`
is true, because the claim would have been usable on its own; it is still not counted, and a critical
claim in that state does not become a second critical failure. A critical
failure therefore also requires a scored finding: an unfindable quote can neither pass nor fail a
release on its own. Code-produced deterministic findings need no citation, because code is the witness.

## Consequences

A judge cannot buy a score by inventing a quote, and the review queue still has something to review.
An honest judge that paraphrases instead of copying loses the finding; that is the intended trade,
because a paraphrase cannot be highlighted in the transcript. Whether a verified quote actually
supports its claim remains a calibration question — it is what `agentlens calibrate` measures against
human labels, not something the verifier asserts.
