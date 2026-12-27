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
- **Two keys per file.** The browser PUTs to `uploads/<user_id>/<random hex>.pdf`. Complete checks the
  bytes it read and writes exactly those bytes to `documents/<user_id>/<random hex>.pdf`, which no link
  can write to, records that key, and deletes the upload object. A PUT to the still-valid link after
  complete only creates an object nobody reads. Ingestion also re-checks the SHA-256 of what it reads
  and fails the document on a mismatch. Keys carry the user id as a per-user prefix (PRD 7.1), never a
  name. Ingestion, policy delete and session purge read and delete files through the storage adapter,
  so files live in R2 (or the simulator), not on the API's disk. `UPLOAD_DIR` is gone.
- **Failed and abandoned uploads free their slot.** A policy whose every document failed (rejected,
  duplicate, or expired) is marked `failed`, and failed policies don't count toward the cap. An upload
  whose link expired without complete is failed under the owner's lock before every cap check
  (create policy, declare), so a closed tab or a dropped connection never locks a session out. A failed
  policy given a new file counts again and is checked against the cap. A policy that got no file
  within 10 minutes of being created (its create response lost, for example) is failed the same way. A
  policy's status follows all of its documents: ready while any is ready, processing while any other
  is alive, failed only when every one failed. So one unreadable extra file never frees the slot of a
  policy that has a ready one.
- **In the app.** Only a definite refusal (a 4xx) is undone: the policy the attempt added is deleted.
  An unknown outcome (offline, a lost response, a 5xx) undoes nothing. The next attempt for the same
  file resumes the declared upload: complete again (idempotent), or PUT again if the file never
  arrived. If deleting fails, the next attempt reuses and renames that policy. A duplicate that points
  at the attempt's own policy never deletes it.
- **Simulator.** Locally the storage simulator stands in for R2 at `/_sim/storage/{key}` (PUT and GET).
  It is mounted outside `/api/v1`, only when storage runs on its simulator, and checks the link's HMAC,
  expiry, method and content type the way R2 checks a presigned URL. `SIM_STORAGE_URL` defaults to the
  relative `/_sim/storage`, so the browser sends the file to its own origin and the Vite dev and preview
  servers proxy `/_sim` to the API process. Storage takes objects up to 4 × the upload limit, so
  complete is what refuses an oversized file with a clear reason.
- **Deployment.** The R2 bucket needs a CORS rule allowing `PUT` with `Content-Type` from the app's
  origin, and lifecycle rules expiring `uploads/` objects after a day.
- **Size cap at complete.** A presigned PUT can't cap the size in R2, so complete reads the object with
  a ranged GET of at most `MAX_UPLOAD_BYTES + 1` bytes: anything larger is refused (413
  `file_too_large`, with the real size from `Content-Range`) and deleted without ever being read whole.
  The simulator checks the file's size before reading it.
- **Clean-up.** Ingestion is queued before the upload object is deleted, and that delete is best effort;
  a retried complete re-queues a kept document that is not yet being read. "Delete my data" and the
  sweep delete every object under the user's `uploads/` and `documents/` prefixes, so an upload object
  no row points at never outlives the session's data.
- **Browser timeouts.** Every API call ends after 30 s, in an error with Retry. A PUT may take as long
  as its file needs at about 48 KB/s (below Fast 3G), never less than 3 minutes and never past its link:
  the link's 10 minutes are counted from when the browser received the ticket, on its monotonic clock,
  so a wrong device clock never shortens an upload. Cancel stops any step at once (hashing, an API call
  or the PUT). A cancelled or timed-out attempt is resumed, not undone.
- **Known limits.** Complete hashes up to 25 MB under the background storage budget (30 s per attempt),
  not the 2 s request-path budget. A PUT that lands after complete, after its policy was deleted or after
  "Delete my data" leaves an orphan under `uploads/` until the lifecycle rule removes it a day later (the
  simulator keeps it).
