# 0008: Direct upload to storage (feature 1.9)

Status: accepted. Reversible choices made while building 1.9. Replaces the `POST /upload` route of
0006: the API no longer accepts file bytes at all.

- **Flow.** `POST /policies/{policy_id}/documents {filename, size_bytes, sha256, content_type}` (201)
  declares a file for one of the session's policies and returns `{document_id, policy_id, status:
  "awaiting_upload", upload: {url, method: "PUT", headers, expires_at}}`. The link is signed for 10
  minutes and covers the method, key and `Content-Type: application/pdf`. The browser PUTs the file to
  that URL with exactly those headers and no cookie, then calls `POST /documents/{document_id}/complete`
  (202 `{event_id, policy_id, document_id}`), which emits `document/uploaded` with ids only (it replaces
  `rag/ingest_pdf`). The app's upload panel adds a policy named after the file first, and removes that
  policy again when the upload is refused, so a refused upload uses no slot.
- **Checks.** At declaration: the name must end in `.pdf` and the type be `application/pdf` (else 422
  `not_a_pdf`), and the declared size must be within `MAX_UPLOAD_BYTES` (else 413 `file_too_large`). A
  bad hash or size is a plain 422 `validation_error`. At complete, on the bytes that arrived, in this
  order: over the limit (413 `file_too_large`), not the declared size (422 `size_mismatch`), no `%PDF-`
  header (422 `not_a_pdf`), not the declared SHA-256 (422 `hash_mismatch`). A rejected file is deleted
  from storage and its document is marked `failed`, with the message as its `error`. Complete before the
  file arrived is 409 `upload_missing` and changes nothing, unless the link has expired: then the
  document fails. Completing a kept document again returns 202 with `event_id: null` and queues nothing.
  Completing a failed one is 409 `upload_closed`.
- **Duplicates.** A file whose hash matches one of the user's kept documents (any status but `failed`
  or `awaiting_upload`) is 409 `duplicate_document`, with `details: {policy_id, document_id}` of the kept
  one. This is checked at declaration (before the upload counts against the rate limit) and again at
  complete, under the owner's row lock, so two tabs that declared the same file can't both keep it: the
  second fails. Other sessions' files never count.
- **Schema.** Migration 0005 adds the status `awaiting_upload`, plus `documents.size_bytes` (as
  declared) and `documents.upload_expires_at`. Audit actions are `document.create` and
  `document.upload`, with `resource_type 'document'`, ids only. If the event can't be queued, complete
  is undone (status back to `awaiting_upload`, audit entry removed), so it can be retried.
- **Storage keys** are `documents/<random hex>.pdf` and hold no user id or name. Ingestion, policy
  delete and session purge read and delete files through the storage adapter, so files live in R2 (or
  the simulator), not on the API's disk. `UPLOAD_DIR` is gone.
- **Simulator.** Locally the storage simulator stands in for R2 at `/_sim/storage/{key}` (PUT and GET).
  It is mounted outside `/api/v1`, only when storage runs on its simulator, and checks the link's HMAC,
  expiry, method and content type the way R2 checks a presigned URL. `SIM_STORAGE_URL` defaults to the
  relative `/_sim/storage`, so the browser sends the file to its own origin and the Vite dev and preview
  servers proxy `/_sim` to the API process. Storage takes objects up to 4 × the upload limit, so
  complete is what refuses an oversized file with a clear reason.
- **Known limits.** Complete reads the whole object (up to 25 MB) to hash it, under the background
  storage budget (30 s per attempt), not the 2 s request-path budget. A PUT that lands after its policy
  was deleted leaves an orphan object with no row; in R2 a lifecycle rule on `documents/` (objects older
  than a day without a row) is the follow-up, with the deployment configuration (4.x). A presigned PUT
  can't cap the size in R2, which is why complete re-checks it.
