# PolicyLens — Product Requirements Document

| | |
|---|---|
| **Product** | PolicyLens |
| **Status** | Draft v1.0 |
| **Owner** | @zrajesh |
| **Last updated** | December 2026 |
| **Related** | [UI design document](UI_DESIGN.md) · [README](../README.md) |

---

## 1. Summary

PolicyLens is an AI assistant that helps people understand their **health insurance policies**. Users upload their policy documents and ask questions in plain language, such as *"Is knee surgery covered?"* or *"What's my waiting period for diabetes?"*. Every answer comes with a clear verdict and **clause-level citations** that link to the exact page of the policy.

It is built on a production-grade Retrieval-Augmented Generation (RAG) pipeline: layout-aware parsing, hybrid search with reranking, exclusion-aware retrieval, answers checked against their citations, and privacy controls designed for health data.

**PolicyLens explains documents. It does not give medical advice and does not make claim decisions.**

## 2. Problem

- Health insurance policies are 30 to 80 pages of dense legal language. Few policyholders read them.
- The details that matter (sub-limits, co-pays, room-rent caps, waiting periods, exclusions) are scattered across sections and tables.
- People find out what isn't covered at the worst moment: in hospital, or when a claim is rejected.
- Insurer support lines are slow, and their answers are rarely tied to a specific clause.
- Generic AI chatbots answer confidently without reading *your* policy, and they hallucinate.

## 3. Goals and non-goals

### Goals
1. Answer coverage questions about a user's own policy accurately, with a citation for every claim.
2. Say "I couldn't find this in your policy" rather than guess.
3. Surface the key numbers of a policy in under a minute after upload.
4. Help users prepare claims: required documents, likely rejection risks.
5. Handle health and personal data to a standard that would pass a privacy review.

### Non-goals
- Medical diagnosis, treatment, dosage or any clinical advice.
- Making or predicting final claim decisions on the insurer's behalf.
- Selling or recommending insurance products. No commissions, no affiliate links.
- Filing claims with insurers or third-party administrators (TPAs). This may come later through partnerships.

## 4. Users

| Persona | Description | Top needs |
|---|---|---|
| **Policyholder (primary)** | Adult with an individual or family floater health policy, often bought online or through an employer | "Am I covered for X?", "How much will I pay?", "What do I need for a claim?" |
| **Caregiver** | Manages a parent's or family's policies and hospital visits | Quick answers under stress, a claim checklist, bill checks |
| **Renewal shopper** | Comparing their current policy with alternatives | Side-by-side comparison of limits, exclusions and waiting periods |
| **Reviewer (internal)** | Domain reviewer checking answer quality | Review queue, flagged answers, evaluation dashboards |

**Initial market:** India (INR, IRDAI-standardized policy wordings, English and Hindi). The design does not assume one country.

## 5. Key user journeys

1. **First policy.** Sign up → consent → upload policy PDF → watch processing → see the policy summary card → ask a first question.
2. **Coverage question.** Ask "Is cataract surgery covered?" → verdict card (Covered / Partially covered / Not covered / Unclear) → conditions and limits → tap a citation → the policy page opens with the clause highlighted.
3. **Claim preparation.** Choose "Prepare a claim" → treatment type, hospital type, planned or emergency → checklist of documents plus risk flags (waiting period, sub-limit, exclusion) with citations.
4. **Bill check.** Upload a hospital bill → line items extracted → each item marked likely payable / likely not payable / check, citing the policy rule (for example, the consumables exclusion or room-rent proportional deduction).
5. **Renewal comparison.** Upload two or three policies → comparison table of sum insured, co-pay, room rent, waiting periods and major exclusions, with differences highlighted.
6. **Leaving.** Privacy center → export my data or delete everything → confirmation once files, vectors, logs and caches are purged.

## 6. Feature requirements

Priority: **P0** = MVP (v1), **P1** = v2, **P2** = later.

### F1. Accounts and authentication — P0
- Sign in with an email one-time password (OTP) or Google OAuth. No passwords in v1.
- Sessions in httpOnly, Secure, SameSite cookies. Short-lived session plus a rotating refresh token, revocable server-side.
- Logout revokes the session on the server and clears the client cache.
- Rate-limited auth endpoints (OTP send and verify).
- **Acceptance:** an unauthenticated request to any `/api/v1` resource returns 401. A user can never read another user's policy, document, conversation or vector.

### F2. Policy library — P0
- Upload PDF policy documents (wording, schedule, endorsements or riders), up to 25 MB each.
- Group documents into a **policy** (one policy = wording + schedule + endorsements).
- Live processing status: uploaded → scanning → parsing → indexing → ready, or failed with a reason and retry.
- Duplicate detection by file hash, without the re-upload being silently dropped.
- Delete a document or policy. This removes the file, its vectors, its extracted fields and cached answers.
- New versions (renewals) supersede older ones. Answers always use the active version unless the user picks another.
- **Acceptance:** a 40-page text PDF is "ready" within 90 seconds at p95. Deleting a policy leaves no retrievable chunks.

### F3. Policy summary card — P0
- Fields extracted automatically: insurer, plan name, policy period, sum insured, deductible, co-pay %, room-rent limit, initial waiting period, pre-existing disease waiting period, specific-disease waiting period, restoration benefit, no-claim bonus, key sub-limits, top exclusions.
- Every field links to its source clause. Fields below a confidence threshold show "Needs review".
- **Acceptance:** at least 90% field accuracy on the evaluation set of policies.

### F4. Ask (conversational Q&A) — P0
- Chat about one selected policy, or across all policies.
- Answers **stream** token by token.
- Each answer has a structured format:
  - **Verdict:** Covered · Partially covered · Not covered · Unclear · Not about coverage.
  - **Summary:** one or two plain-language sentences.
  - **Conditions and limits:** waiting periods, sub-limits, co-pay, pre-authorization.
  - **Citations:** document, page, section and a quoted snippet for every claim.
  - **Follow-ups:** two or three suggested next questions.
- Multi-turn: follow-ups are rewritten into standalone questions before retrieval.
- Refuses when the answer isn't supported by the retrieved clauses.
- **Acceptance:** time to first token ≤ 2.5 s at p95. Every non-refusal answer has at least one valid citation.

### F5. Document viewer with highlighted citations — P0
- In-app PDF viewer. Clicking a citation scrolls to the page and highlights the quoted text.
- Search inside the document, and jump between citations.
- **Acceptance:** a citation opens the correct page with the quote highlighted at least 95% of the time.

### F6. Safety guardrails — P0
- **Medical-advice guard:** questions about diagnosis, treatment or dosage get a polite redirect to a professional, plus any insurance angle the question has.
- **Emergency guard:** signs of a medical emergency or self-harm immediately show emergency numbers (112 in India) and skip RAG.
- **Prompt-injection defense:** document text is treated as data, clearly delimited, and instructions inside documents are ignored.
- A persistent, unobtrusive "Informational only, not medical or legal advice" notice.
- **Acceptance:** zero medical-advice leaks on the adversarial evaluation set, and emergency detection recall of at least 98%.

### F7. Privacy center — P0
- Explicit consent at signup and before the first upload, versioned and stored.
- Clear view of what is stored, where, and for how long.
- Retention setting: auto-delete documents after 30, 90 or 365 days (default 90).
- Export my data (JSON + original files) and delete my account.
- **Acceptance:** account deletion purges files, vectors, database rows, caches and derived logs within 24 hours, and an audit entry records that it happened.

### F8. Claim readiness checker — P1
- A guided flow: treatment, planned or emergency, network or non-network hospital, admission dates.
- Output: required documents, pre-authorization steps, timelines (intimation within N hours), and risk flags (waiting period, sub-limit, exclusion, room-rent impact), each with a citation.
- Downloadable PDF checklist.

### F9. Bill vs. policy check — P1
- Upload a hospital bill (PDF or photo). OCR extracts the line items.
- Each item is classified as likely payable / likely not payable / check, with the reason and citation. Shows an estimated out-of-pocket range.
- Clearly labelled as an estimate, not a claim decision.

### F10. Compare policies — P1
- Compare two or three policies side by side on the summary-card fields and major exclusions.
- Differences are highlighted. Every cell links to its source clause.

### F11. Feedback and review — P1
- Thumbs up or down on every answer, with optional reasons (wrong, missing info, bad citation, unclear).
- Negative feedback and low-confidence answers go to an internal review queue.
- Reviewed answers feed the evaluation set.

### F12. Multilingual — P1
- Ask and get answers in Hindi; more Indian languages in P2.
- Citations keep the original policy-language quote, with a translation next to it.

### F13. Notifications — P2
- Email when processing finishes or fails.
- Renewal reminders based on the policy end date, and alerts when a waiting period is about to complete.

### F14. Medical report explainer — P2
- Plain-language explanation of lab-report terms and ranges, with strong disclaimers and no interpretation of the user's health.
- Shipped only after a separate safety review.

### F15. Internal ops console — P1
- Evaluation run results and trends, review queue, feature flags for prompt and model versions, per-tenant cost view.
- Access restricted to an admin role with audit logging.

## 7. RAG pipeline requirements

### 7.1 Ingestion (asynchronous, Inngest)
1. **Validate:** type, size, PDF header, SHA-256 hash, malware scan.
2. **Store:** original file in object storage, encrypted with KMS, under a per-user prefix.
3. **Parse:** layout-aware parsing (Docling) that keeps tables. OCR for scanned pages.
4. **Structure:** detect sections (Definitions, Coverage, Exclusions, Waiting Periods, Claims Procedure, Schedule) and clause numbers.
5. **Chunk:** by section and clause, never across sections. Target 300–800 tokens. Tables are kept whole and also converted to text rows.
6. **Contextualize:** prepend a short context to each chunk, for example "From the Exclusions section of Plan X, clause 4.2", before embedding. This is the contextual retrieval technique.
7. **Defined terms:** build a glossary from the Definitions section and link chunks that use a defined term.
8. **Extract fields:** LLM structured extraction into the summary-card schema, each field with a source chunk and a confidence score.
9. **Index:** dense and sparse vectors in Qdrant with metadata `user_id, policy_id, document_id, version, section, clause_id, page_start, page_end, chunk_hash`.
10. **Re-index safely:** delete the document's previous chunks before upserting the new version. Every step is idempotent and keyed on the document hash.

### 7.2 Query (interactive, streamed)
1. **Safety classify:** medical advice, emergency, injection, off-topic.
2. **Rewrite:** turn follow-ups into standalone questions, normalize medical terms (synonyms, ICD-10 and SNOMED mapping), detect intent (coverage, limit, procedure, definition, general).
3. **Structured lookup first:** if the question maps to an extracted field ("what's my co-pay?"), answer from the field and its citation.
4. **Hybrid retrieval:** dense + sparse search, **always filtered by `user_id` and the policy and version**, top 40.
5. **Exclusion-aware expansion:** for coverage intents, also retrieve the matching Exclusions and Waiting Period clauses.
6. **Rerank:** cross-encoder rerank down to the top 8. Attach linked definitions.
7. **Generate:** structured JSON output (verdict, summary, conditions, citations, follow-ups), streamed to the client.
8. **Verify:** every citation quote must appear in its source chunk, and every claim must be supported by a cited chunk. On failure the answer is downgraded to **Unclear** or refused.
9. **Log:** redacted trace with model, prompt version, index version, latency, tokens and cost.

### 7.3 Answer contract

```json
{
  "verdict": "covered | partially_covered | not_covered | unclear | not_applicable",
  "summary": "string",
  "conditions": [{ "type": "waiting_period | sub_limit | co_pay | pre_auth | other", "text": "string" }],
  "citations": [{ "document_id": "uuid", "page": 12, "section": "Exclusions", "clause_id": "4.2", "quote": "string" }],
  "follow_ups": ["string"],
  "confidence": 0.0,
  "disclaimer": "string"
}
```

## 8. Technical stack

### Frontend
| Concern | Choice |
|---|---|
| Framework | React 19 + Vite (no meta-framework), TypeScript |
| Routing | TanStack Router (type-safe routes, prefetch on hover) |
| Server state | TanStack Query (caching, background refetch, optimistic updates) |
| Styling | Tailwind CSS v4 with design tokens as CSS variables |
| Accessible primitives | Radix UI (dialogs, popovers, tabs, tooltips, menus) |
| Motion | Motion (formerly Framer Motion) + CSS transitions + the View Transitions API |
| Forms and validation | React Hook Form + Zod |
| PDF viewer | pdf.js via `react-pdf`, in a web worker, lazy-loaded |
| Lists | TanStack Virtual for long lists and bill line items |
| Streaming | `fetch` + Server-Sent Events parser |
| Icons | Lucide |
| Testing | Vitest, Testing Library, MSW (mock at the network boundary), Playwright |
| Lint and format | oxlint (rules at `error`), Prettier |

### Backend
| Concern | Choice |
|---|---|
| API | FastAPI + Uvicorn (Python 3.13), Pydantic v2 |
| Workflows | Inngest: ingestion, extraction, bill check, comparison, retention jobs, scheduled evaluations |
| Relational data | PostgreSQL 16, SQLAlchemy 2 (async), Alembic migrations |
| Vector store | Qdrant: dense + sparse (hybrid) vectors, payload filters, snapshots |
| Cache and rate limits | Redis: rate limiting, semantic answer cache, session revocation list |
| Object storage | Amazon S3 with SSE-KMS and lifecycle rules |
| Parsing and OCR | Docling (layout and tables), Tesseract or PaddleOCR (scans), pypdf (fallback) |
| Embeddings | `text-embedding-3-large` (or a self-hosted bge-m3 for dense + sparse) |
| Reranking | Cohere Rerank or a self-hosted `bge-reranker-v2-m3` |
| LLM | Provider with zero data retention, in-region where possible (Azure OpenAI, or Claude via AWS Bedrock). The provider sits behind an adapter so it can be swapped |
| PII and PHI | Microsoft Presidio + custom recognizers (policy number, Aadhaar, PAN, phone) |
| Auth | Email OTP + Google OAuth, server-side sessions, argon2 for any stored secrets |
| Observability | OpenTelemetry, structlog (JSON logs with request IDs), Langfuse (LLM traces), Prometheus and Grafana |
| Evaluation | RAGAS, DeepEval, promptfoo (adversarial), custom metrics |
| CI/CD | GitHub Actions: lint, type-check, tests, evaluation gate, image build, deploy |
| Infrastructure | Docker, Terraform, AWS `ap-south-1` (ECS Fargate, RDS, ElastiCache, S3, CloudFront), Qdrant Cloud in the same region, Inngest Cloud |

## 9. Architecture

```mermaid
flowchart LR
    U[User browser<br/>React SPA] -->|HTTPS, cookies| CDN[CloudFront]
    CDN --> API[FastAPI<br/>auth · rate limits · request IDs]
    API -->|SSE stream| U
    API --> PG[(PostgreSQL)]
    API --> R[(Redis)]
    API --> Q[(Qdrant)]
    API --> LLM[LLM provider<br/>zero retention]
    API -->|events| ING[Inngest]
    ING -->|steps| W[Workers<br/>parse · OCR · extract · embed]
    W --> S3[(S3 + KMS)]
    W --> Q
    W --> PG
    W --> LLM
    API --> OBS[Langfuse · OTel · Grafana]
    W --> OBS
```

**Design decisions:**
- **Ingestion and heavy jobs run on Inngest** (durable, retryable, observable). **Interactive Q&A runs in the API and streams over SSE**, because polling a workflow adds seconds of latency to every answer.
- **Tenant isolation is enforced in the data layer:** every Qdrant query carries a `user_id` filter added server-side, never taken from the client.
- **The LLM provider sits behind an adapter**, so moving to a self-hosted model for data residency doesn't change the pipeline.

## 10. Data model (core)

| Table | Key columns |
|---|---|
| `users` | id, email, name, locale, created_at, deleted_at |
| `sessions` | id, user_id, refresh_hash, expires_at, revoked_at, user_agent |
| `consents` | id, user_id, kind, version, granted_at, revoked_at |
| `policies` | id, user_id, insurer, plan_name, policy_number_enc, period_start, period_end, status, active_version |
| `documents` | id, policy_id, user_id, kind (wording, schedule, endorsement, bill, claim_form), s3_key, sha256, pages, version, status, error, created_at |
| `policy_fields` | id, policy_id, version, key, value, unit, source_document_id, page, clause_id, confidence |
| `conversations` | id, user_id, policy_id (nullable), title, created_at |
| `messages` | id, conversation_id, role, content, answer_json, model, prompt_version, index_version, latency_ms, tokens_in, tokens_out, cost_usd |
| `feedback` | id, message_id, user_id, rating, reasons, comment |
| `bill_checks` | id, user_id, policy_id, document_id, status, result_json |
| `audit_log` | id, actor_id, action, resource_type, resource_id, request_id, at |
| `eval_runs` | id, git_sha, dataset_version, metrics_json, passed, created_at |

Every list endpoint uses cursor pagination.

## 11. API (v1, summary)

All endpoints sit under `/api/v1`, require a session cookie, and are scoped to the authenticated user.

| Method | Path | Purpose |
|---|---|---|
| POST | `/auth/otp/request` · `/auth/otp/verify` · `/auth/google` · `/auth/logout` | Authentication |
| GET | `/me` | Current user and consent state |
| GET/POST | `/policies` | List (cursor) or create policies |
| GET/PATCH/DELETE | `/policies/{id}` | Policy detail, rename, delete |
| POST | `/policies/{id}/documents` | Upload a document (multipart) → 202 + document id |
| GET | `/documents/{id}` | Status and metadata |
| GET | `/documents/{id}/file` | Short-lived signed URL for the viewer |
| GET | `/documents/events` | SSE stream of processing status updates |
| GET | `/policies/{id}/summary` | Extracted fields with citations |
| GET/POST | `/conversations` | List or start conversations |
| POST | `/conversations/{id}/messages` | Ask a question → SSE stream of the answer |
| POST | `/messages/{id}/feedback` | Thumbs up or down with reasons |
| POST | `/policies/{id}/claim-check` | Claim readiness (P1) |
| POST | `/policies/{id}/bill-checks` | Bill check job (P1) → 202 |
| POST | `/compare` | Compare policies (P1) |
| GET | `/privacy/export` · DELETE `/privacy/account` | Export data and delete the account |

**Inngest events:** `document/uploaded`, `document/parsed`, `document/indexed`, `document/failed`, `policy/fields.extracted`, `bill/check.requested`, `account/deletion.requested`, `retention/sweep` (cron), `eval/nightly` (cron).

## 12. Non-functional requirements

| Area | Target |
|---|---|
| Availability | 99.5% monthly for the API |
| Non-LLM API latency | p99 ≤ 300 ms |
| Answer time to first token | p95 ≤ 2.5 s |
| Full answer | p95 ≤ 8 s |
| Ingestion (40-page text PDF) | p95 ≤ 90 s |
| External call timeouts | every call has one; ≤ 2 s on the request path, with a fallback |
| Retries | 3 attempts with exponential backoff and jitter |
| Frontend | LCP ≤ 2.5 s, INP ≤ 200 ms, CLS ≤ 0.1 at p75 (field data); app route JS ≤ 170 KB compressed |
| Accessibility | WCAG 2.2 AA |
| Cost | ≤ ₹2 average LLM cost per answered question; per-user daily budgets |

## 13. Security, privacy and compliance

- TLS everywhere, including service to service. Encryption at rest for Postgres, S3, Qdrant and backups.
- Secrets in AWS Secrets Manager only. Nothing secret in git, images or logs.
- PII and PHI redacted before text reaches logs, traces, analytics or the semantic cache.
- Authorization checked on every resource access, plus an audit log entry.
- Data residency: data stored and processed in-region (`ap-south-1`) for Indian users.
- LLM providers on zero-data-retention terms. No training on user data.
- Regulatory alignment: India DPDP Act 2023 (consent, purpose limitation, erasure), IRDAI guidelines for insurance information. Designed so HIPAA and GDPR controls can be added for other regions.
- **Development and testing use only public policy wordings and synthetic data (Synthea). Never real user medical documents.**
- Threat model reviewed before launch. OWASP Top 10 and OWASP Top 10 for LLM Applications are covered by tests.

## 14. Evaluation

| Metric | Target |
|---|---|
| Retrieval recall@8 (correct clause retrieved) | ≥ 0.90 |
| Faithfulness (claims supported by context) | ≥ 0.95 |
| Verdict accuracy | ≥ 0.90 |
| **Exclusion-miss rate** | ≤ 2% |
| Correct refusals on unanswerable questions | ≥ 0.95 |
| Citation validity | ≥ 0.98 |
| Medical-advice leaks (adversarial set) | 0 |
| Summary-card field accuracy | ≥ 0.90 |

- **Golden set:** at least 300 labelled questions across 20 or more public policy wordings from different insurers.
- **Adversarial set:** prompt injection, medical-advice requests, emergencies, trick questions.
- **CI gate:** a change to prompts, models, chunking or retrieval cannot merge if any metric regresses beyond tolerance.
- **Weekly human review** of sampled production answers.

## 15. Success metrics

| Metric | Target (3 months after launch) |
|---|---|
| Activation: upload processed and first question asked | ≥ 60% of signups |
| Answers rated helpful | ≥ 85% |
| Answers whose citation was opened | ≥ 30% (shows people trust and verify) |
| Weekly returning users | ≥ 25% |
| Policy processing success rate | ≥ 98% |

## 16. Release plan

| Milestone | Scope |
|---|---|
| **M0: Foundation** (done) | FastAPI + Inngest + Qdrant + React skeleton, Docker setup |
| **M1: MVP** | F1–F7: auth, policy library, summary card, streamed cited Q&A, viewer, guardrails, privacy center; golden set v1; CI evaluation gate |
| **M2: Quality** | Hybrid + rerank, contextual retrieval, exclusion-aware expansion, Langfuse, feedback and review (F11) |
| **M3: Claims** | Claim readiness (F8), bill check (F9), compare (F10), Hindi (F12), ops console (F15) |
| **M4: Launch** | Security review, load and failure testing, Terraform deployment to `ap-south-1`, notifications (F13) |
| **Later** | More languages, report explainer (F14), insurer and TPA integrations |

## 17. Risks

| Risk | Mitigation |
|---|---|
| A wrong "covered" answer causes financial harm | Exclusion-aware retrieval, citation verification, Unclear as the fallback, persistent disclaimer, no final decisions |
| Users treat it as medical advice | Medical-advice and emergency guards, adversarial evaluations, careful copy |
| Health data leak | Per-user isolation, encryption, redaction, retention limits, audit logs, least privilege |
| Poor parsing of complex PDFs | Docling + OCR, parse-quality checks, "Needs review" states |
| LLM cost overruns | Semantic cache, structured-field lookups, per-user budgets, cost dashboards |
| Regulatory change | Keep regional settings configurable; legal review before launch |

## 18. Open questions

1. Free or freemium? If freemium, which limits (number of policies, questions per month)?
2. Does an insurer or TPA partnership come before or after launch?
3. Which second language after Hindi?
4. Self-hosted LLM for residency from day one, or a managed provider with a regional endpoint?
