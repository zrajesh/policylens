# 0004: Provider adapters and simulators

Status: accepted (feature 0.3)

- **One registry decides.** `policylens/adapters/registry.py` builds every adapter from settings. For
  each capability `<CAPABILITY>_PROVIDER` is `auto` (the real provider when its keys are set, else the
  simulator), `simulator`, or the provider's name. Naming a provider without its keys, or an unknown
  name, or only some of a provider's keys, fails at startup. Simulators run only when `APP_ENV` is
  `development` or `test` (matched case-insensitively); any other value refuses them, and an unknown
  `APP_ENV` fails startup. `APP_ENV` has no default: a missing value fails startup, so a deployment
  that forgets it cannot quietly run simulated sign-in or malware scanning. `init.sh`, the smoke test
  and `.env.example` set `development`; the test suite sets `test`. A key that is empty or only
  whitespace counts as missing. The container image sets `APP_ENV=production`, so it fails closed; the local
  Compose app profile sets `development`. A simulated malware scanner or Google sign-in in a deployed
  environment would be a hole, not a convenience.
- **Providers chosen** (all reversible, each behind a port in `domain/ports.py`):
  LLM and embeddings: an OpenAI-compatible API (OpenAI, or Azure OpenAI through `OPENAI_BASE_URL`; the
  PRD's zero-retention and region choice is made per deployment). Parser: LlamaParse, the first option
  the PRD names. Reranker: Cohere Rerank (PRD). Storage: any S3-compatible API with SigV4 from botocore
  (R2 in production, MinIO or moto locally). Email: Resend (PRD). Malware: the Cloudmersive scan API
  (the PRD names none; it is key-based like the others). OAuth: Google with PKCE, identity from the
  OpenID Connect userinfo endpoint over TLS.
- **Timeouts and retries.** `adapters/resilience.py` wraps every call: each attempt is cut off at the
  policy timeout and the whole call at the policy deadline; transient failures (timeouts, connection
  errors, 408, 425, 429, every 5xx) get 3 retries with exponential backoff and full jitter, honouring
  a numeric `Retry-After` up to the backoff cap; anything else (other 4xx, malformed or undecodable
  responses) fails at once. Failures surface as `UpstreamUnavailable` without keys or payloads.
  Request-path adapters (LLM, embeddings, reranker, email, OAuth) get 2 s for the whole call, retries
  included, with up to 1.5 s per attempt. Background adapters that move whole files (parser, storage,
  malware scan) get 30 s per attempt and 180 s per call; the parser's 300 s deadline covers its whole
  job (upload, polling, result). An operation made of several calls shares one budget: Google
  sign-in's token and userinfo requests together stay within 2 s (`Retry.deadline()` and
  `deadline_at`).
- **Questions and ingestion embed under different budgets.** `Providers.embeddings` (2 s) embeds
  questions; `Providers.bulk_embeddings`, the same provider under the background policy, embeds whole
  documents in the ingestion step, so a large batch is not cut off at the request-path budget.
- **No retries on top of retries.** Inngest steps turn a provider failure into `NonRetriableError`,
  because the adapter already retried; otherwise Inngest's own retries multiply the calls.
- **Fallback.** `RagService.ask` replies with a fixed "can't answer right now" message, marked
  `degraded`, when search or the LLM fails, instead of failing the request.
  The acceptance criterion says "3 retries" and the PRD says "3 attempts"; we follow the acceptance
  criterion (1 call + 3 retries).
- **Streaming.** Every LLM call streams (`complete()` collects the stream), so the 2 s budget bounds
  the time until the answer starts (the response headers and the first chunk together), not the
  whole generation. After that each gap between chunks is
  bounded by the attempt timeout and the whole streamed answer by 60 s. `complete()` collects the
  stream, so no one sees anything until it ends: its whole call is capped at `LLM_COMPLETE_TIMEOUT_S`
  (default 20 s, between 1 and 300 or startup fails). Running out is logged and gives the fallback reply. `complete()` runs only in the ask
  workflow (a background Inngest step); the HTTP request that starts it returns 202 at once. An answer
  cannot be generated in 2 s, so the 2 s request-path rule applies to time to first token. A server that ignores `stream` and
  sends one JSON body is read within the attempt.
- **Email retries are idempotent.** Resend gets one `Idempotency-Key` for all attempts of a send.
- **Simulators are deterministic**: hashed bag-of-words embeddings (similar text, similar vectors),
  an LLM that answers from the first context passage, pypdf text extraction as the parser, word-overlap
  reranking, filesystem storage under `SIM_DIR` with links signed by a per-process HMAC key over the
  method, key, absolute expiry and content type (checked by the local upload route, 1.9), an email outbox folder, EICAR detection, and an OAuth simulator that
  skips consent and returns a synthetic account. The test suite clears every provider key
  (`tests/conftest.py`), so it always runs on simulators.
- **Known gap:** moto does not verify S3 signatures, so a tampered presigned URL is only refused by
  MinIO or R2; the integration test covers round trips and presigned PUT/GET only.
- **Follow-ups (not in 0.3):** a circuit breaker so a provider that is down doesn't cost every request
  the full 2 s; an idempotency key or duplicate check for LlamaParse uploads before they are retried;
  giving up early when `Retry-After` is longer than the time left, instead of capping it at the
  backoff ceiling. Each belongs with the feature that first depends on it (1.10, 2.3, 4.3).
