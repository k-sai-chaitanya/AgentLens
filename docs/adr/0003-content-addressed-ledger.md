# ADR 0003 — Content-addressed evaluation ledger

Status: accepted (Release 1)

## Context

Evaluation is expensive, slow, and must be explainable months later. Re-running an unchanged input
should not cost model calls, and a result must be reproducible from what was stored.

## Decision

An evaluation record is identified by

```
sha256(canonical_conversation + profile_version + rubric_versions + judge_versions)
```

Identical inputs return the stored record without calling a model. A correction creates a new
record; records are never mutated. Each stage checkpoints its output under the same key so a failed
run resumes where it stopped.

## Consequences

Re-runs after a bug fix are free, audit is a by-product, and version comparison is a diff of
records. The cost is immutability and a more involved write path — corrections supersede rather
than edit.
