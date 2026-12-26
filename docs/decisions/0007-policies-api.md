# 0007: The policies API (feature 1.8)

Status: accepted. Reversible choices made while building 1.8.

- **Name.** `policies.name` (migration 0004): text, 1 to 120 characters, default "Untitled policy".
  Input is trimmed, control characters become spaces and runs of whitespace collapse; blank or over
  120 characters is a 422. An upload names its policy after the file, without `.pdf`.
- **Endpoints.** `GET /policies?cursor=&limit=` (newest first, `limit` 1 to 100, default 20; anything
  outside is a 422, not clamped), `POST /policies {name}` (201), `GET`, `PATCH {name}` and `DELETE`
  `/policies/{policy_id}` (204). The body is `{id, name, status, insurer, plan_name, created_at,
  updated_at}`; a page is `{items, next_cursor}`. The id is read as text, so a malformed id gets the
  same 404 as an unknown one and someone else's.
- **Cursor.** Keyset on `(created_at, id)` descending, with an index on `(user_id, created_at, id)`.
  The cursor is base64url of `[created_at, id]` and is treated as opaque by clients; anything else is
  a 422. A policy created while someone pages through appears before their cursor, so later pages
  neither repeat nor skip rows; ties on `created_at` are broken by `id`.
- **Cap.** `POST /policies` holds a slot like an upload does: it is refused with 409
  `policy_limit_reached` at the session cap (3), under the same user-row lock.
- **Audit.** Create (including the policy an upload creates), rename and delete each write
  `audit_log (actor_id, action, resource_type 'policy', resource_id, request_id)` in the same
  transaction as the change. Actions are `policy.create`, `policy.rename`, `policy.delete`. Entries
  hold ids only, never a name, because the trail outlives the session (actor set null on purge).
  A refused or invalid request writes nothing.
- **Delete order.** Vectors and files of the policy's documents go first, then the rows (documents
  cascade, conversations keep their messages with `policy_id` set null), then vectors once more in case
  ingestion was writing meanwhile. A failure part way leaves the policy listed, so deleting it again
  finishes the job. Ingestion already drops its chunks when it finds its document gone.
