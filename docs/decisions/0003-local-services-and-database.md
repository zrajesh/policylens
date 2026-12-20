# 0003: Local services and database

Status: accepted (feature 0.2)

- **One script starts every service.** `scripts/services.sh` (run by `./init.sh`) uses Docker Compose
  when Docker works and otherwise starts local installs: a dedicated Postgres 16 cluster (under
  `.local/pgdata`, or `/var/tmp/policylens-pg/` when run as root, since Postgres runs as `postgres`), `redis-server`, the official Qdrant release binary and the Inngest CLI via `npx`.
  Anything already listening on its port is reused, which is how CI combines job service containers
  (Postgres, Redis, Qdrant) with the local path for the rest.
- **No database password anywhere.** Local and CI Postgres use trust auth bound to localhost, so
  connection strings in the repository carry no credentials. Deployed environments set
  `DATABASE_URL` from their secret store.
- **Object storage stand-in.** The upstream `minio/minio` image is no longer published on Docker
  Hub, so Compose uses Chainguard's MinIO build pinned by digest. Without Docker, MinIO is used if
  installed; otherwise the moto S3 server (`uvx moto[server]`) stands in, because the MinIO download
  host is not reachable from the build environment. Both speak the S3 API the storage adapter (0.3)
  targets, and R2 is the production backend. Reversible.
- **Schema conventions.** UUID keys from `gen_random_uuid()`; `timestamptz` everywhere; every foreign
  key indexed (alone or as the leading column of a composite index) with an explicit `ON DELETE`.
  User-owned rows cascade from `users`, so account deletion (F7) removes them in one statement;
  `audit_log.actor_id` is `SET NULL` so the audit trail outlives the account. Email uniqueness is
  case-insensitive and ignores soft-deleted accounts.
- **Ownership is enforced by the database.** `documents`, `bill_checks` and `conversations` keep their
  own `user_id` (PRD section 11) on purpose: it lets every query filter by owner without a join. So
  that the copy can never disagree with the parent, they reference their policy through composite
  foreign keys on `(policy_id, user_id)`; a bill check references its document through
  `(document_id, policy_id, user_id)`, and a summary field's source document must belong to the
  same policy. `messages` carry no `user_id`, so a trigger (`feedback_owner_check`) rejects feedback
  from anyone but the conversation's owner. Deleting a policy unlinks conversations
  (`SET NULL (policy_id)`), and deleting a document unlinks the summary fields that cite it.
  Ownership links are immutable after insert (trigger `forbid_owner_change`): policies, documents,
  conversations, bill checks, feedback, sessions, auth tokens, OAuth accounts and consents never
  change user; a document or summary field never moves to another policy; a message never moves to
  another conversation. So no UPDATE can carry rows across users.
- **Consents:** at most one live (not revoked) grant per user, kind and version; kind and version
  must not be empty.
- **CHECK constraints only where the PRD fixes the values:** document kinds and statuses, token
  purposes, message roles, locales (`en`, `hi`), feedback rating (-1 or 1), confidence in [0, 1].
  `policies.status` and `bill_checks.status` are plain text until their features define the states.
- **Additions not named in PRD section 11:** `updated_at` on every mutable table, kept by a
  database trigger (`set_updated_at`) so raw SQL updates can't leave it stale, `created_at` where the PRD omitted it, and
  `bigint GENERATED ALWAYS AS IDENTITY` keys for the append-only `login_attempts` and `audit_log`.
- **Health probe.** The database probe opens a fresh unpooled connection per check with a 1 s
  timeout, so it reports whether a new connection works now and never a stale pooled one.
- **Integration tests fail, not skip, without Postgres**, so a missing database can never turn into
  a green run. Each test runs in a rolled-back transaction on `policylens_test`.
