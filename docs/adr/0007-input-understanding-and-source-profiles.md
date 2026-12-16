# ADR 0007 — Input understanding: decoders, source profiles, and a bounded model assist

Status: accepted (2026-12-10)

## Context

Inputs are now heterogeneous: pasted text, TXT/CSV/TSV/JSON/JSONL/XLSX, PDF, DOCX, and audio.
The same format can carry a different shape (canonical columns, a transcript export, a table inside
a DOCX, nested JSON, speaker-prefixed prose). The earlier adapters fused three jobs in one place —
recognise the format, extract the content, interpret the conversation — so every new shape required
a code change and the console's advertised column mapping did not exist.

A model endpoint is available. It can read text and images; it cannot transcribe audio on the
current deployment (`gpt-5.5` returns `OperationNotSupported` for `audioTranscriptions`). The
evaluation plane must stay deterministic: scores, coverage and verdicts are code (ADR 0003, 0005).

## Decision

1. **Split the pipeline at three seams.**
   `FormatDetector` (content, not suffix) → `DocumentDecoder` (`RawDocument`) → `SourceProfile`
   + deterministic `apply_profile` → the existing `build_result` gate → canonical `Conversation`.
   A decoder never interprets a conversation; a profile never parses bytes.
2. **A source profile is data, not code.** It names columns, JSON paths or regex groups, a role
   label map, grouping and ordering, and applies one of a closed transform set (`rename`, `map_value`,
   `to_int`, `to_bool`, `parse_timestamp`, `default`, `strip`, `identity`). Profiles are versioned.
   No expressions, scripts, URLs or model calls are allowed inside a profile.
3. **The model may suggest a profile, never author a transcript.** A bounded, PII-masked sample is
   sent with a fixed schema. The response is validated by the same `profile_from_dict` a human
   profile uses; one repair round is allowed on a validation error. The suggestion is shown with
   confidence and evidence and is applied only after confirmation. The model never rewrites turn
   text, which keeps `verify_citations` honest and the run key reproducible.
4. **Deterministic suggestion is the baseline.** Headers, JSON keys, speaker prefixes and role
   labels are enough for most files. The model is the fallback for ambiguity, not the first step.
5. **Unavailable extraction is a refusal.** A scanned PDF with no text layer and every audio file
   fail closed with a specific reason. Fabricating a transcript would poison the evidence chain.
6. **Provenance is recorded from day one.** `ImportResult` carries profile id/version, source format
   and warnings; conversations carry the same in metadata until typed columns and an extraction
   artifact table exist. The original text is never replaced by a paraphrase.
7. **Evaluation is unchanged.** Once a canonical `Conversation` exists, the existing mask, router,
   judge panel, evidence verification, scoring and verdict run exactly as before.

## Consequences

- A new **format** is one decoder plus a dependency. A new **shape** is a profile, not a deploy.
- The console can show "detected → suggested → preview → confirm" instead of a static note.
- PDF/DOCX text extraction is available with the `extract` extra (`pypdf`, `python-docx`).
- Audio requires a transcription deployment and an explicit PII/consent decision; OCR requires
  Tesseract or a cloud document-intelligence provider. Neither is configured, so both are blocked
  by provider policy, not by architecture.
- A future extraction-artifact table will replace the metadata provenance with a first-class record
  (`file_hash`, decoder/ASR/OCR engine, model, prompt hash, warnings, confidence) and let a run be
  re-evaluated from the stored artifact without re-extracting the file.
- The model provider has two wire formats: chat-completions and the Responses API. A base URL naming
  `/openai/responses` (or `AGENTLENS_MODEL_API=responses`) selects the Responses provider, which is
  what the private `gpt-5.6-sol` endpoint exposes.
- `auto` means "try the built-in adapter first, then the suggestion". A working Maruti XLSX export
  must not be reinterpreted by a generic guess; a cover sheet or a blocked legacy parse must not
  strand a valid transcript. The dispatcher therefore treats the suggestion as a fallback.
- Workbook decoding detects a header row above the data and keeps the sheet name. A profile can name
  the sheet it maps, and `cell` mode handles exports that put one whole transcript in a row.
- Audio has a separate `TranscriptionProvider` (`AGENTLENS_TRANSCRIBE_*`). It requests segment
  timestamps and carries them onto turns; a transcript without speaker labels is refused rather than
  assigned guessed roles.
- The model-assisted suggestion adds one or two bounded calls per new layout, not per conversation.
  The evaluation cost model is unchanged.

## Rejected alternatives

- **Send the whole file to the model and ask for conversations.** Unverifiable quotes, unreproducible
  run keys, unbounded cost, and raw PII leaving the machine.
- **One adapter per format/shape.** The current situation; it makes the console's mapping claim
  false and turns every new export into a code change.
- **Let the model apply its own mapping.** Two runs of one file could disagree silently.
- **Parse an unknown binary as text.** Produces nonsense that looks like a conversation.
