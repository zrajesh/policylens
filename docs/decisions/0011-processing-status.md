# 0011: Processing status (feature 1.11)

Status: accepted. Reversible choices made while building 1.11.

- **List.** `GET /api/v1/documents` returns the session's 100 newest documents, newest first:
  `id, policy_id, policy_name, filename, status, error, retryable, pages, created_at, updated_at`.
  `error` is the plain message of a failed document (null otherwise); `retryable` is true for a failed
  reading (`parse_failed`, `unreadable`, `index_failed`), never for an unsafe file or an upload that
  never finished. An upload whose link ran out shows as failed with the expired-link message, so the
  library never shows "Uploading" for a file that can no longer arrive. Scoped to the owner in SQL like
  every other document query.
- **Live stream.** `GET /api/v1/documents/events` is server-sent events: `retry: 3000`, then a
  `documents` event with the same list at once and again whenever anything in it changes, and a
  `: keep-alive` comment after 15 quiet seconds. The server polls the session's own documents
  (`STATUS_POLL_S`, 1 s), so it needs no pub/sub and any instance can serve any stream. A stream lasts
  `STATUS_STREAM_MAX_S` (300 s) and then ends; it also ends as soon as the session is gone (checked on
  every poll). Headers: `Cache-Control: no-store`, `X-Accel-Buffering: no`.
- **Browser.** The stream is read with `fetch` (not `EventSource`), so it shares the API's cookie and
  headers and its states can be tested by controlling the network. Each event replaces the cached list
  (`['documents']`); the stream opens only once the list has loaded, so an error state is never covered
  over. It reconnects after the server's delay, with backoff after failures (up to 30 s), treats 45 s of
  silence as a dropped connection, and on 401 checks the session again.
- **Library UI.** On `/policies`, below the upload form: policies grouped from the documents, each
  document with its stage ("Waiting to be read", "Checking the file", "Reading pages", "Finding
  sections", "Ready", "Couldn't read"), a four-step meter while it is read, its failure reason, and a
  Retry for a retryable failure (a second press sends nothing; a refused retry explains why). Loading
  is a skeleton, empty is the design's copy with a link to the upload form, error has Retry, and a
  refetch keeps the list with a slim progress bar. A polite live region says when a reading ends.
- **Not now.** No limit on open streams per session, and no per-page progress ("Reading page 12 of
  48"): the pipeline does not report pages as it goes. Both are in hardening.md.
