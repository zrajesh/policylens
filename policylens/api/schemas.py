from typing import Any

from pydantic import BaseModel, Field


class RAGChunkAndSrc(BaseModel):
    chunks: list[str]
    source_id: str | None = None


class RAGUpsertResult(BaseModel):
    ingested: int


class RAGSearchResult(BaseModel):
    contexts: list[str]
    sources: list[str]


class RAGQueryResult(BaseModel):
    answer: str
    sources: list[str]
    num_contexts: int


class QueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=20)


class EventAccepted(BaseModel):
    event_id: str


class RunStatus(BaseModel):
    status: str
    output: Any = None
