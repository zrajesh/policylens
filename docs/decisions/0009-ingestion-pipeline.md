# 0009: Ingestion pipeline (feature 1.10)

Status: accepted. Reversible choices made while building 1.10.

- **Stages.** `document/uploaded` runs one durable step that scans (malware adapter), parses (parser
  adapter), structures and chunks, embeds (the background-budget embedder, in batches of 64) and
  indexes. The document's status moves `uploaded → scanning → parsing → indexing → ready`, or to
  `failed` with a plain message and a reason code. The step still returns only a count (ids-only rule
  of 0006). `documents.pages` is set when the document is ready.
- **Structure.** `services/structure.py` is pure. A section heading is a whole line naming a known
  section (Definitions, Coverage, Exclusions, Waiting Periods, Claims Procedure, Schedule of Benefits
  and common variants), optionally after `Section N:` or `N.`, or any `Section N: Title` line. A clause
  starts with a number like `4.2` or `4.2.1`; in a numbered section it must carry that section's
  number, so figures such as `1.5 lakh` in running text are not clauses. Text before the first heading
  is the `Preamble` section, with no clause id. Markdown-style `|` rows form a table.
- **Chunks.** Whole clauses of one section are packed into chunks of at most 800 tokens, closing a
  chunk once it reaches 300; a short tail joins the chunk before it when both fit. A clause over 800
  tokens is cut at sentence ends; a table is never cut. A chunk never spans two sections, so a section
  shorter than 300 tokens gives a shorter chunk. Tokens are counted as words plus punctuation marks, a
  close, dependency-free estimate of embedding tokens for English text.
- **Contextualizing and glossary.** Each chunk gets a context line ("From the Exclusions section of
  <file>, clause 3.4."), embedded in front of the chunk text and stored apart from it. Terms defined in
  the Definitions section (`"Term" means ...`) form the glossary; each chunk lists the terms it uses.
  The context line is built from structure, not an LLM call, to keep ingestion cheap and deterministic.
- **Payload.** Every point carries `user_id, policy_id, document_id, version, source, section,
  clause_id, clause_ids, pages, page_start, page_end, position, tokens, chunk_hash, context, terms,
  text`. Point ids are `uuid5(document id, position)`.
- **Idempotency.** The document's old points are deleted before the new ones are written (after all
  embeddings succeeded), so running ingestion again leaves one copy of each chunk. On any failure the
  document's points are dropped. A repeated event for a `failed` document does nothing: only Retry reads
  it again. Inngest runs one ingestion per document at a time (`concurrency` keyed on the document id)
  and drops repeated completes (`rate_limit` keyed on `ingest_key`, the document id for an upload and a
  fresh id for each Retry). A run that times out (15 minutes) or crashes marks the document `failed`
  (`on_failure`), so no document stays half-processed.
- **Failures.** Migration 0006 adds `documents.error_reason`: `unsafe` (malware scan; never retried),
  `parse_failed` (parser, scanner or storage unavailable, or the stored bytes no longer match the
  checked hash), `unreadable` (not a readable PDF, or no text) and `index_failed` (embedding or vector
  store). Uploads turned down before ingestion have no reason.
- **Retry.** `POST /documents/{document_id}/retry` (202 `{event_id, policy_id, document_id}`) reopens a
  failed document of the caller's (`uploaded` again) and queues `document/uploaded`. `event_id` is null
  when the document isn't failed. 404 for another session's or an unknown document, 409 `not_retryable`
  for an unsafe file or an upload that never completed, 409 `policy_limit_reached` when its failed
  policy would take a slot the user has since filled, 409 `duplicate_document` when the same file was
  kept again meanwhile. It counts against the upload rate limit. If the event can't be queued the
  failure is put back.
- **Removed.** `adapters/documents.py` (sentence splitter) and the indexing half of `RagService`, which
  now only searches and answers.
