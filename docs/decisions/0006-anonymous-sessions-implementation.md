# 0006: Anonymous sessions, how they are built

Status: accepted (feature 1.0). Builds on [0001](0001-mvp-anonymous-sessions.md).

## Data
- **One anonymous user per session.** `users.is_anonymous` (default false) and a nullable
  `users.email` with `CHECK (is_anonymous or email is not null)`. Each session owns one anonymous
  users row, so every per-user composite foreign key and the `forbid_owner_change` triggers from
  0003 protect session data exactly as they will an account's, and v2 can turn that row into an
  account when someone signs in on the session.
- **`anon_sessions`**: `id`, `user_id` (unique, `ON DELETE CASCADE`, immutable by trigger),
  `token_hash` (unique, `CHECK ~ '^[0-9a-f]{64}$'`), `created_at`, `last_seen_at`, `expires_at`
  (`CHECK expires_at > created_at`), `updated_at` (kept by the database). Indexes on `expires_at` and
  a partial index on anonymous users' `created_at` serve the sweep. Migration 0002 is reversible; its
  downgrade deletes anonymous users first, because 0001 requires an email.

## Token and cookie
- `secrets.token_urlsafe(32)` (256 bits) is sent once, in `Set-Cookie`; only its sha256 is stored and
  looked up. Tokens longer than 128 characters are refused without hashing.
- Cookie `pl_session`: `HttpOnly; Secure; SameSite=Lax; Path=/api; Max-Age=604800`. A session expires
  7 days after it was created, fixed: using it does not extend it, so "deleted after 7 days" is true.
  Browsers treat `http://localhost` as secure, so the Secure cookie works in local development.
- The token is never in a response body, a URL or a log line (tested by capturing every log record
  and every request line during create, use and delete).

## Endpoints
- `POST /api/v1/session` keeps a live session (200) or starts one (201, rate limited per IP). `GET`
  describes it; `DELETE` is "Delete my data" (204, purges at once and clears the cookie). The body is
  `{expires_at, retention_days: 7, policy_count, policy_limit: 3}`.
- **Default deny.** Every route except `GET /health` and `POST /session` sits on a router whose
  route class authenticates before FastAPI reads the request body, so an anonymous caller gets 401 at
  once and can't make the server spool an upload or see a validation error. Handlers get the
  session from a dependency. A meta-test walks every route under `/api/v1` and fails if any route
  outside that allowlist answers without a valid session, so a new endpoint can't forget it.
- **CSRF.** Unsafe methods under `/api/v1` need `X-Requested-With: policylens` (403 otherwise). A
  cross-site form can't set it and a cross-site script would need a CORS preflight the API never
  grants; with `SameSite=Lax` this closes cross-site writes. `/api/inngest` is outside the rule.
- **No existence leaks.** Someone else's resource gets the same 404 body as an id that does not
  exist. `GET /runs/{event_id}` reads the event from the Inngest REST API (`GET /events/{id}`) and
  answers only if its `data.user_id` is the caller's; it retries the lookup briefly (4 tries, 150 ms
  apart) because Inngest stores an event shortly after accepting it.

## Ownership through ingestion and search
- `POST /upload` saves the file, then in one transaction locks the user row (`SELECT ... FOR UPDATE`),
  enforces the cap of 3 policies (409 `policy_limit_reached`), inserts the policy and its wording
  document, and sends the ingestion event; the rows commit only if the event was queued, and any
  failure removes the file. Event data carries `user_id`, `policy_id`, `document_id`, `pdf_path`
  and the display name, never the token.
- Every chunk's payload carries `user_id`, `policy_id`, `document_id`; chunk ids derive from the
  document id (two people's `policy.pdf` no longer overwrite each other). Inngest's ingestion rate
  limit is keyed on `document_id`.
- `VectorStore.search(..., *, user_id, policy_id=None)`: the owner is a required keyword and always a
  Qdrant `must` filter, with payload indexes on `user_id`, `policy_id` and `document_id`. Tests check
  the signatures, scan the source for any search call without an owner, and use a fake store that
  records every filter. Query events carry `user_id`; a job without a valid owner is refused.
- After indexing, ingestion checks the owner still exists and drops the chunks if the data was
  deleted meanwhile, so a deletion racing an ingestion leaves no vectors.
- Session-scoped readers `get_for_user(user_id, id)` exist for policies, documents and conversations
  and return None for anyone else's row. **Features 1.8, 1.9 and 1.16 each add their endpoints to
  the cross-session acceptance test** (`test_session_b_gets_404_for_session_a_resources_on_every_endpoint`
  fails for a route parameter it has no id for, so it can't be skipped) and read only through these.

## Deletion and the sweep
- One `SessionService.purge(user_id)` serves both: stored files, then Qdrant points with that
  `user_id`, then Redis counters of the session, then the users row (cascading to every owned row).
  It is idempotent, and the rows go last so a failed step leaves the user to be found and retried.
- `sweep(now)` purges anonymous users created more than 7 days before `now`, or whose session has
  expired, in batches; one failure is logged and does not stop the rest. An Inngest cron function
  runs it hourly, so data is gone at most an hour after its 7 days.
- Known gap: an upload whose transaction commits between a purge reading the storage keys and
  deleting the rows can leave its file on disk (no row points to it). It needs a concurrent upload
  and deletion on one session; an orphan-file sweep can close it when files move to object storage.

## Rate limits
- A `RateLimiter` port with a Redis fixed window (`SET NX EX` + `INCR` + `TTL` in one transaction, which works on any Redis version,
  0.5 s timeout) and an in-memory version for unit tests. Keys are `pl:rl:s:{session_id}:{bucket}` or
  `pl:rl:ip:{sha256(ip)}:{bucket}`, never a raw IP or token. The sha256 of an IPv4 address is
  pseudonymous rather than anonymous; the counters expire with their window.
- Defaults (Settings, `RATE_*`): uploads 10/hour per session and 30/hour per IP, questions 60 and
  200, new sessions 20/hour per IP. Over the limit: 429 `rate_limited` with `Retry-After` = seconds
  left in the window.
- **Redis fails open.** If Redis is slow or down the request goes through and a warning is logged:
  rate limiting must not take the app down. The policy cap is enforced by Postgres and still holds;
  this trades cost protection for availability during a Redis outage. Clearing a session's counters
  also carries on when Redis is down, since they hold no personal data and expire within the hour.
- Client IP: `request.client.host`, or the last `X-Forwarded-For` entry only with `TRUST_PROXY=1`
  (the entry our own proxy added; earlier ones are client-controlled).

## Jobs in development and tests
- `JOBS_PROVIDER=simulator` (development and test only; startup refuses it elsewhere) runs jobs
  in-process through the same job functions the Inngest workflows call, so an upload is indexed by
  the time its request returns. The backend acceptance tests and the Playwright run use it, so no
  test reaches an Inngest server and the e2e suite needs only Postgres, Qdrant and Redis.

## Frontend
- The app starts its session through React Query (`POST /session`) before rendering: a calm loading
  state, an error with Retry, then the app, which stays on screen while the session is checked again.
  A 401 from any request checks the session again, which starts a fresh one.
- No sign-in screen in the MVP: `/` and the account pages (`/login`, `/signup`, `/forgot-password`,
  `/reset-password`, `/verify-email`, and `/onboarding`, whose consent step belongs to accounts)
  redirect to Home. Their route definitions stay, so v2 restores them by removing one `beforeLoad`.
  The header's "Sign in" link is gone and the sidebar menu is called "Me", like the tab.
- Home, Privacy and Settings show the notice: no account needed, files deleted after 7 days, data
  private to this browser. Privacy and Settings hold "Delete my data": a Radix dialog with focus on
  Cancel, one request at a time, errors with Retry; success drops every cached query and finished
  mutation, starts a fresh session and announces "Your data was deleted." in a polite live region.
- `request()` always sends `X-Requested-With: policylens` and `credentials: 'same-origin'`; script
  never reads the cookie, and nothing about the session is put in local or session storage.
