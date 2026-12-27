# Hardening backlog

Minor findings from evaluations, to handle after the MVP (feature M.1 reviews this list).

## 1.9 Direct upload
- No per-file progress bar.
- Focus drops to the page body while uploading; at 320 px the file input overflows.
- A lost create response leaves an extra "processing" policy for 10 minutes.
- A 500 shows "Request failed (500)"; the duplicate message doesn't name its policy.
- Retry after a run-status poll error uploads again.
- An object PUT after "Delete my data" stays until the 1-day storage lifecycle rule removes it.
- The storage simulator logs client disconnects as unhandled errors.
- Business rules in `repositories/resources.py`; chained property access in `ingest/api.ts`.
- The link's time left is measured with `performance.now()`, which may stop while the device sleeps: a
  long sleep mid-upload ends in the generic "couldn't upload" error rather than "link expired".
- A PUT to the signed link after complete still succeeds (an orphan object only; the checked copy is safe).

## 1.10 Ingestion pipeline
- A Retry sent within a moment of a failure can be undone by the failed run's on_failure handler
  (`ingestion_failed` / `JobRunner.abandon`), leaving the document failed; it should check the run's ingest key.
- The upload screen offers Retry for an infected file, which the API refuses with 409 `not_retryable` (1.11 UI).
- "Read 70 sections from …" counts chunks, not sections.
- Ingestion throttle (2/min) is app-wide, not per user.
- Section detection is heuristic (known headings, "Section N: Title"); headings like "PART A - …" are missed.
- Re-indexing deletes then upserts, so for a moment a document has no chunks.
- With `.env.example` copied to `.env`, the empty `INNGEST_EVENT_KEY=` makes the SDK post to `/e/` and every
  complete fails against the dev server; empty keys should be treated as unset.
