# production-rag

A production-grade Retrieval-Augmented Generation (RAG) app. Upload PDFs, then ask questions answered from their content.

## Stack

- **FastAPI** + **Uvicorn**: API server
- **Inngest**: durable, observable workflows for ingestion and querying (throttling, rate limits, retries)
- **LlamaIndex**: PDF loading and chunking
- **OpenAI**: embeddings (`text-embedding-3-small`) and answers (`gpt-4o-mini`)
- **Qdrant**: vector database
- **React** (Vite): frontend

## How it works

1. The frontend uploads a PDF to `POST /api/upload`. The backend stores it and sends a `rag/ingest_pdf` event.
2. Inngest runs the ingest function: load and chunk the PDF, embed the chunks, upsert them into Qdrant.
3. A question goes to `POST /api/query`, which sends a `rag/query_pdf_ai` event.
4. Inngest runs the query function: embed the question, search Qdrant, and ask the LLM using the retrieved context.
5. The frontend polls `GET /api/runs/{event_id}` until the run finishes and shows the result.

## Project structure

```
.
├── main.py             # FastAPI app and Inngest functions
├── api.py              # Upload, query and run status endpoints
├── data_loader.py      # PDF loading, chunking, embeddings
├── vector_db.py        # Qdrant storage wrapper
├── custom_types.py     # Pydantic models
├── frontend/           # React app (Vite), served by nginx in Docker
├── Dockerfile          # Backend image
├── docker-compose.yml  # Qdrant, Inngest dev server, backend, frontend
└── .env.example        # Environment variable template
```

## Run with Docker

```bash
git clone https://github.com/zrajesh/production-rag.git
cd production-rag
cp .env.example .env        # add your OPENAI_API_KEY
docker compose up -d --build
```

| Service | URL |
|---|---|
| App | http://localhost:8080 |
| API | http://localhost:8000/docs |
| Inngest dashboard | http://localhost:8288 |
| Qdrant dashboard | http://localhost:6333/dashboard |

## Run without Docker

Requires Python 3.13+, [uv](https://docs.astral.sh/uv/) and Node.js.

```bash
uv sync
cp .env.example .env                        # add your OPENAI_API_KEY
docker run -d -p 6333:6333 qdrant/qdrant    # Qdrant

uv run uvicorn main:app --reload            # API on :8000
npx inngest-cli@latest dev -u http://127.0.0.1:8000/api/inngest --no-discovery

cd frontend && npm install && npm run dev   # UI on :5173, proxies /api to :8000
```
