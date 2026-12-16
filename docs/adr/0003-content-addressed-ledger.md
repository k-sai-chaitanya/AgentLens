# ADR 0003 — Content-addressed evaluation ledger

Status: accepted (Release 1)

## Context

Evaluation is expensive, slow, and must be explainable months later. Re-running an unchanged input
should not cost model calls, and a result must be reproducible from what was stored.

## Decision

An evaluation record is identified by

```
sha256(canonical_conversation + profile_version + rubric_versions + judge_versions + judgement)
```

`judgement` is a digest of what the judges returned: per conversation, every finding with its score,
confidence, rationale, source and citations, plus the rejected and not-assessable metrics. It is
part of the identity because a model judge is not deterministic: the same input scored twice can
produce different findings, and a key built from the input alone would let the ledger return the
first judgement for a second, different one — a silent loss of evidence, not a saving.

Identical input *and* identical judgement return the stored record without writing a second row.
Everything else creates a new record; records are never mutated. Each stage checkpoints its output
under the same key so a failed run resumes where it stopped.

## Consequences

Re-runs after a bug fix are free when the judgement is unchanged, audit is a by-product, and version
comparison is a diff of records. The cost is immutability, a more involved write path — corrections
supersede rather than edit — and no deduplication of two runs that disagree, which is the point: the
second judgement is new evidence.
