"""Request and response bodies of the HTTP API."""

from typing import Any

from pydantic import BaseModel, Field


class QueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=20)


class EventAccepted(BaseModel):
    event_id: str


class RunStatus(BaseModel):
    status: str
    output: Any = None
