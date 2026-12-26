# PolicyLens

**Understand your health insurance policy in seconds.** Upload your policy, ask questions in plain language, and get clear answers that cite the exact clause they come from.

> **Status:** early development. The core RAG pipeline (PDF ingestion, vector search, Q&A) runs end to end. The full product described below is being built in milestones. See the [roadmap](#roadmap).

> **Disclaimer:** PolicyLens explains insurance documents. It does not provide medical advice and does not make claim decisions. Always confirm coverage with your insurer.

---


> **Status: building the MVP.** The first version needs no account: anyone can open it, upload a
> policy, see its summary card, and ask questions with cited answers. Each browser gets a private
> anonymous session, and files are deleted after 7 days. Accounts, Google sign-in and the v2 features
> come after the MVP. Progress: [PROGRESS.md](PROGRESS.md).

## Why PolicyLens

Health insurance policies run to 30–80 pages of legal language. The details that decide what you actually pay (sub-limits, co-pays, room-rent caps, waiting periods, exclusions) are scattered across sections and tables. Most people find out what isn't covered when a claim is rejected.

PolicyLens reads your policy for you:

- **Ask anything:** *"Is cataract surgery covered?"*, *"What's my waiting period for diabetes?"*, *"Do I pay anything for a private room?"*
- **Get a clear verdict:** Covered · Partially covered · Not covered · Unclear.
- **Verify every claim:** each answer cites the page and clause, and opens the policy with the text highlighted.
- **No guessing:** if the policy doesn't answer the question, PolicyLens says so instead of making something up.

## Features

| Feature | Description | Status |
|---|---|---|
| PDF ingestion | Upload policy PDFs; parsed, chunked, embedded and indexed through durable workflows | ✅ Working |
| Q&A over your documents | Retrieval-augmented answers with sources | ✅ Working |
| Accounts and privacy | Email + password and Google sign-in, per-user isolation, consent, retention, export and delete | 🛠 Planned (M1) |
| Policy summary card | Key numbers (sum insured, co-pay, room rent, waiting periods) extracted automatically with sources | 🛠 Planned (M1) |
| Cited, streamed answers | Verdict + conditions + clause-level citations, streamed token by token | 🛠 Planned (M1) |
| Document viewer | Click a citation to open the page with the clause highlighted | 🛠 Planned (M1) |
| Safety guardrails | Medical-advice redirect, emergency detection, prompt-injection defense | 🛠 Planned (M1) |
| Hybrid search + reranking | Dense + sparse retrieval, cross-encoder reranking, exclusion-aware retrieval | 🛠 Planned (M2) |
| Claim readiness checker | Required documents, timelines and risk flags for a planned treatment | 🗓 M3 |
| Bill vs. policy check | Upload a hospital bill; see which items are likely payable and why | 🗓 M3 |
| Compare policies | Side-by-side limits, waiting periods and exclusions | 🗓 M3 |
| Hindi support | Ask and get answers in Hindi | 🗓 M3 |

## How it works

### Ingestion

```mermaid
flowchart LR
    A[Upload PDF] --> B[Validate + scan]
    B --> C[Layout-aware parse + OCR]
    C --> D[Detect sections + clauses]
    D --> E[Chunk by clause + add context]
    E --> F[Embed dense + sparse]
    F --> G[(Qdrant)]
    D --> H[Extract key fields]
    H --> I[(PostgreSQL)]
```

Each step runs as a retryable, idempotent [Inngest](https://www.inngest.com/) step, so a failure in one stage never leaves a policy half-indexed.

### Answering a question

```mermaid
flowchart LR
    Q[Question] --> S{Safety check}
    S -->|emergency / medical advice| R[Redirect]
    S -->|ok| W[Rewrite + normalize terms]
    W --> H[Hybrid search<br/>scoped to your policy]
    H --> X[Add exclusions +<br/>waiting periods]
    X --> K[Rerank]
    K --> L[LLM: structured answer]
    L --> V{Citations verified?}
    V -->|yes| A[Stream answer + citations]
    V -->|no| U[Unclear / refuse]
```

The answer is checked against its citations before it's shown. The most common failure in insurance Q&A, finding the coverage clause but missing the exclusion that overrides it, is handled by always pulling the relevant exclusion and waiting-period clauses into context.

## Architecture

```mermaid
flowchart LR
    U[React SPA] -->|HTTPS| API[FastAPI<br/>on Vercel Functions]
    API -->|SSE| U
    U -->|signed upload| R2[(Cloudflare R2)]
    API --> PG[(Neon Postgres)]
    API --> RD[(Upstash Redis)]
    API --> QD[(Qdrant Cloud)]
    API --> LLM[LLM provider]
    API -->|events| ING[Inngest Cloud]
    ING -->|runs steps| API
    API --> P[Parsing, OCR<br/>and rerank APIs]
```

- **Ingestion and heavy jobs** run on Inngest: durable, retryable and observable.
- **Interactive Q&A** runs in the API and streams over Server-Sent Events.
- **Tenant isolation** is enforced server-side: every vector search is filtered by the authenticated user's ID.
- **Every external service sits behind an adapter** (LLM, parser, reranker, storage), so providers can be swapped.

## Deployment (planned)

PolicyLens is designed to run on **Vercel**, with **Cloudflare** for storage and edge security:

| Part | Platform |
|---|---|
| Frontend (React SPA) | Vercel |
| API + Inngest functions (FastAPI) | Vercel Python Functions (Fluid compute) |
| File storage | Cloudflare R2 (direct uploads with signed URLs) |
| Postgres · Redis · vectors | Neon · Upstash · Qdrant Cloud |
| Workflows | Inngest Cloud |
| DNS, WAF | Cloudflare |
| Heavy parsing fallback | Cloudflare Containers (Docling + Tesseract), only if managed parsing APIs fall short |

Parsing, OCR and reranking use managed APIs so the functions stay within Vercel's size and runtime limits. Full reasoning is in the [PRD deployment section](docs/PRD.md#9-deployment).

## Tech stack

**Backend:** Python 3.13 · FastAPI · Inngest · Qdrant · LlamaIndex · OpenAI · PostgreSQL on Neon *(planned)* · Upstash Redis *(planned)* · managed parsing and rerank APIs *(planned)* · Presidio *(planned)* · Langfuse *(planned)* · argon2id + Google OAuth *(planned)*

**Frontend:** React · Vite · TanStack Query & Router *(planned)* · Tailwind CSS *(planned)* · Radix UI *(planned)* · Motion *(planned)* · pdf.js *(planned)*

**Infrastructure:** Docker Compose for local development · Vercel *(planned)* · Cloudflare R2, DNS and WAF *(planned)* · GitHub Actions *(planned)*

The full stack rationale is in the [product requirements](docs/PRD.md#8-technical-stack).

## Project structure

```
.
├── main.py               # Composition root: settings, logging, routes, Inngest functions
├── policylens/
│   ├── api/              # HTTP handlers and request/response schemas (/api/v1)
│   ├── services/         # Business logic: ingest, query, RAG, health
│   ├── domain/           # Models, errors and the interfaces services depend on
│   ├── repositories/     # Storage: uploads on disk, vectors in Qdrant
│   ├── db/               # Postgres tables (SQLAlchemy 2, async) and the engine
│   ├── adapters/         # External services: Inngest queue, PDF chunking, embeddings, probes
│   ├── core/             # Settings, JSON logging, request ids, error envelope
│   └── workflows.py      # Inngest durable functions (thin glue over RagService)
├── migrations/           # Alembic migrations
├── scripts/              # services.sh (local services), smoke test, git hooks
├── tests/                # pytest suite (synthetic data only); tests/integration uses real Postgres
├── frontend/             # React + TypeScript app (Vite), served by nginx in Docker
├── docs/
│   ├── PRD.md            # Product requirements
│   └── UI_DESIGN.md      # Design system, screens, motion, accessibility
├── Dockerfile            # Backend image
├── docker-compose.yml    # Postgres, Redis, Qdrant, MinIO, Inngest dev server (+ app profile)
└── .env.example          # Environment variable template
```

## Getting started

### Prerequisites
- Python 3.13+, [uv](https://docs.astral.sh/uv/) and Node.js 22
- Docker with Compose, or without Docker: Postgres 16 and Redis installed locally
  (`apt-get install postgresql-16 redis-server`); Qdrant and the Inngest dev server are fetched
  automatically.

### Start everything

```bash
git clone https://github.com/zrajesh/policylens.git
cd policylens
cp .env.example .env
./init.sh            # installs dependencies, starts services, migrates, runs the smoke test
```

`./init.sh` runs `scripts/services.sh`, which starts Postgres 16, Redis, Qdrant, S3-compatible object
storage and the Inngest dev server (Docker Compose when available, local installs otherwise), then
`alembic upgrade head`. `PG_PORT=55432 ./init.sh` runs Postgres on another port; `DATABASE_URL` and
`TEST_DATABASE_URL` follow it unless set.

```bash
uv run uvicorn main:app --reload            # API on :8000
cd frontend && npm run dev                  # UI on :5173, proxies /api to :8000
uv run pytest                               # unit + integration tests (needs the services above)
```

| Service | URL |
|---|---|
| API docs | http://localhost:8000/docs |
| Inngest dashboard | http://localhost:8288 |
| Qdrant dashboard | http://localhost:6333/dashboard |
| Object storage (S3 API) | http://localhost:9000 |

To run the app itself in containers too: `docker compose --profile app up -d --build`.

No provider keys are needed. Every external provider (LLM, embeddings, parsing, reranking, object
storage, email, malware scan, Google sign-in) has a deterministic simulator that is used until its key
is set in `.env`; `<CAPABILITY>_PROVIDER=simulator` forces one. The smoke test prints which
provider each capability uses. `APP_ENV` must be set (`.env.example` sets `development`);
simulators run only in `development` and `test`. Simulated emails land in `.local/sim/outbox/`. See
[ADR 0004](docs/decisions/0004-provider-adapters.md).

## Roadmap

| Milestone | Scope |
|---|---|
| **M0: Foundation** ✅ | FastAPI + Inngest + Qdrant + React skeleton, Docker setup |
| **M1: MVP** | Auth, policy library, summary card, streamed cited answers, document viewer, guardrails, privacy center, evaluation set v1 |
| **M2: Quality** | Hybrid search + reranking, contextual retrieval, exclusion-aware retrieval, tracing, feedback loop |
| **M3: Claims** | Claim readiness, bill check, policy comparison, Hindi, ops console |
| **M4: Launch** | Security review, load testing, deployment on Vercel + Cloudflare, notifications |

## Quality and evaluation

Changes to prompts, models, chunking or retrieval are gated by an evaluation suite:

| Metric | Target |
|---|---|
| Retrieval recall@8 | ≥ 0.90 |
| Faithfulness | ≥ 0.95 |
| Verdict accuracy | ≥ 0.90 |
| Exclusion-miss rate | ≤ 2% |
| Correct refusals | ≥ 0.95 |
| Medical-advice leaks | 0 |

## Privacy and security

- **MVP: no accounts.** Each browser gets an anonymous session in an httpOnly, Secure, SameSite=Lax
  cookie; only a hash of its token is stored. Every policy, document, chunk and run belongs to a
  session and every query is scoped to it. Data is deleted 7 days after the session started, or at
  once with "Delete my data". Uploads, questions and new sessions are rate limited per session and
  per IP, and a session keeps at most 3 policies. Details: [ADR 0006](docs/decisions/0006-anonymous-sessions-implementation.md).
- Every user's documents and vectors are isolated, with authorization checked on every request.
- Encryption in transit and at rest. Personal and health information is redacted from logs and traces.
- Passwords hashed with argon2id, breached-password checks, rate-limited sign-in, and sessions in httpOnly cookies.
- Data is stored in the region closest to users where providers allow it, and users control retention, export and deletion.
- Development uses only public policy wordings and synthetic data.

## Documentation

- [Product requirements (PRD)](docs/PRD.md): problem, users, features, RAG pipeline, deployment, API, data model, NFRs, evaluation, roadmap
- [UI design document](docs/UI_DESIGN.md): design principles, tokens, screens, motion, performance budgets, accessibility
