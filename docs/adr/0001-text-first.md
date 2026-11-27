# ADR 0001 — Text before audio

Status: accepted (Release 1)

## Context

Audio evaluation needs Azure AI Speech batch, the Language PII service, Blob storage, consent, and
a data-protection approval. Each is owned by a different team. Text evaluation needs none of them.

## Decision

Release 1 evaluates text conversations only: paste, TXT, CSV, JSON, JSONL. Audio is a separate
program that starts in parallel and ships when its approvals land.

## Consequences

The most demo-friendly capability arrives later. In exchange, the release date does not depend on
four external approvals, and the canonical conversation shape is proven before a second ingestion
path is added.

## Amendment (2026-11-19)

MP4 voice-agent recordings are accepted only as a passive upload through the preprocessing adapter
defined in ADR 0006: audio and on-screen text are converted into a timestamped text conversation
before evaluation. The evaluation engine still receives text, never video. Audio remains outside
Release 1 until that adapter and its approvals land.
