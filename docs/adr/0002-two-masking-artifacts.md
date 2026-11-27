# ADR 0002 — Two masking artifacts

Status: accepted (Release 1)

## Context

The architecture says personal data is masked before any model call, and that the Safety Judge
evaluates personal-data exposure. Those requirements collide: a fully redacted transcript cannot
show that the agent leaked a phone number.

## Decision

Every conversation carries two derived texts built from one PII span map:

- `display_text` — values removed, safe for any viewer.
- `analysis_text` — each span replaced by a typed placeholder (`<PHONE_1>`, `<AADHAAR_1>`).

Judges see `analysis_text`. The safety judge can detect that a disclosure happened, and the
deterministic pattern check can confirm it, without either seeing the value.

## Consequences

Two texts to keep consistent, and the span map becomes a first-class stored object. In return, the
safety judge is not silently disabled by the privacy control, and evidence quotes stay verifiable
in the redacted view.
