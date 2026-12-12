# production-rag

A production-grade Retrieval-Augmented Generation (RAG) app in Python.

## Stack

- **FastAPI** + **Uvicorn** — API server
- **Inngest** — durable, observable workflows for ingestion and querying
- **LlamaIndex** — PDF loading and chunking
- **OpenAI** — embeddings and answer generation
- **Qdrant** — vector database
- **Streamlit** — frontend

## Project structure

```
.
├── main.py             # FastAPI app and Inngest functions
├── data_loader.py      # PDF loading, chunking, embeddings
├── vector_db.py        # Qdrant storage wrapper
├── custom_types.py     # Pydantic models
├── streamlit_app.py    # Streamlit UI
├── uploads/            # Uploaded PDFs (git-ignored)
├── docker-compose.yml  # Local Qdrant
├── .env.example        # Environment variable template
└── pyproject.toml
```

## Setup

Requires Python 3.13+, [uv](https://docs.astral.sh/uv/), Docker and Node.js (for the Inngest dev server).

```bash
git clone https://github.com/zrajesh/production-rag.git
cd production-rag
uv sync
cp .env.example .env   # then add your OPENAI_API_KEY
```

## Running locally

```bash
# 1. Qdrant
docker compose up -d

# 2. API server
uv run uvicorn main:app --reload

# 3. Inngest dev server
npx inngest-cli@latest dev -u http://127.0.0.1:8000/api/inngest --no-discovery

# 4. Frontend
uv run streamlit run streamlit_app.py
```

## Status

Work in progress.
