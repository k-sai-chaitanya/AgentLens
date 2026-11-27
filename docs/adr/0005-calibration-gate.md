# ADR 0005 — Calibration is a gate, but the target and the labels are the product's decision

Status: accepted (Release 1)

## Context

The engine can be internally consistent and still be useless: if a judge does not rank conversations
the way a person does, every scorecard, alert and release gate built on it is noise. The original
architecture treats calibration as one section; it is the validity check for everything downstream.

Two failure modes are easy to build by accident:

* inventing a pass mark. A kappa target of 0.6 or 0.7 is common industry practice, but choosing it is
  a product decision with a cost attached (more labelled data, tighter rubrics), not a constant a
  developer should hide in code;
* calibrating against labels that are not human. A synthetic set is necessary to test the harness, and
  model-generated labels are useful for triage, but neither is evidence that a judge agrees with people.

## Decision

`agentlens calibrate` reports, per metric and pooled: exact agreement, within-one agreement,
mean absolute error, quadratic-weighted Cohen's kappa, the share of judged findings whose evidence
verified, the share of judge calls that produced usable output, and the run-to-run standard deviation
of the overall score. It records the profile version and the rubric hash, because two calibration
reports are only comparable when those match.

Agreement is reported twice: over every scored pair, and over the subset a model judged. **The gate uses
the judge-only number.** A deterministic check agreeing with a person is useful evidence about the check,
but it is not evidence about the judge, and a baseline of code-scored metrics must not be able to carry a
release gate on the judge's behalf.

The command only gates when a target is supplied with `--target-kappa` **and** the labelled set declares
`provenance: human`. Without a target it reports and exits 0. With non-human labels it refuses and exits
2. With fewer judge-scored pairs than `--min-pairs` it is INCONCLUSIVE and exits 4. A kappa that is
undefined (no pairs, or no chance disagreement at all) is reported as undefined, never as zero or one.

The labelled set also declares the profile it was collected for and may declare a content hash per
conversation; a mismatch is refused before any model call, so a set that outlives the transcript it was
recorded on cannot be mistaken for a current measurement. The target, the label set and its provenance
live in files a reviewer can inspect, not in code.

## Consequences

No release can be gated until a human-labelled set exists and someone sets a target. Until then the
engine can be exercised end to end, but its numbers are plumbing, not evidence. That is the correct
state to be in before the console is built: a beautiful view of unvalidated scores is worse than no
view, because it looks like an answer.
