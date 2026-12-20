# 0004: Provider adapters and simulators

Status: accepted (feature 0.3)

- **One registry decides.** `policylens/adapters/registry.py` builds every adapter from settings. For
  each capability `<CAPABILITY>_PROVIDER` is `auto` (the real provider when its keys are set, else the
  simulator), `simulator`, or the provider's name. Naming a provider without its keys, or an unknown
  name, fails at startup. `APP_ENV=production` refuses any simulator, because a simulated malware
  scanner or Google sign-in would be a hole, not a convenience.
- **Providers chosen** (all reversible, each behind a port in `domain/ports.py`):
  LLM and embeddings: an OpenAI-compatible API (OpenAI, or Azure OpenAI through `OPENAI_BASE_URL`; the
  PRD's zero-retention and region choice is made per deployment). Parser: LlamaParse, the first option
  the PRD names. Reranker: Cohere Rerank (PRD). Storage: any S3-compatible API with SigV4 from botocore
  (R2 in production, MinIO or moto locally). Email: Resend (PRD). Malware: the Cloudmersive scan API
  (the PRD names none; it is key-based like the others). OAuth: Google with PKCE, identity from the
  OpenID Connect userinfo endpoint over TLS.
- **Timeouts and retries.** `adapters/resilience.py` wraps every call: each attempt is cut off at the
  policy timeout, transient failures (timeouts, connection errors, 408, 425, 429, 5xx) get 3 retries
  with exponential backoff and full jitter, anything else fails at once. Failures surface as
  `UpstreamUnavailable` without keys or payloads. Request-path adapters (LLM, embeddings, reranker,
  email, OAuth) use 2 s per attempt. Background adapters that move whole files (parser, storage,
  malware scan) use 30 s per attempt; the parser also has a 300 s deadline for its whole job.
  The acceptance criterion says "3 retries" and the PRD says "3 attempts"; we follow the acceptance
  criterion (1 call + 3 retries).
- **Streaming.** `LLM.stream` retries until the response starts, then bounds each gap between chunks
  by the same 2 s, so a long answer is not cut off but a stalled one is.
- **Email retries are idempotent.** Resend gets one `Idempotency-Key` for all attempts of a send.
- **Simulators are deterministic**: hashed bag-of-words embeddings (similar text, similar vectors),
  an LLM that answers from the first context passage, pypdf text extraction as the parser, word-overlap
  reranking, filesystem storage under `SIM_DIR` with HMAC-signed links for the local upload route
  (added with direct upload, 1.9), an email outbox folder, EICAR detection, and an OAuth simulator that
  skips consent and returns a synthetic account. The test suite clears every provider key
  (`tests/conftest.py`), so it always runs on simulators.
- **Known gap:** moto does not verify S3 signatures, so a tampered presigned URL is only refused by
  MinIO or R2; the integration test covers round trips and presigned PUT/GET only.
