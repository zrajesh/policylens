"""Request and response bodies of the HTTP API."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class QueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=20)
    # Continue one of the session's conversations; a new one is started when this is left out.
    conversation_id: uuid.UUID | None = None


class QueryAccepted(BaseModel):
    event_id: str
    conversation_id: uuid.UUID
    message_id: uuid.UUID


class EventAccepted(BaseModel):
    event_id: str


class UploadAccepted(BaseModel):
    event_id: str
    policy_id: uuid.UUID
    document_id: uuid.UUID


class RunStatus(BaseModel):
    status: str
    output: Any = None


class SessionOut(BaseModel):
    """The visitor's anonymous session. The token itself is only ever in the httpOnly cookie."""

    expires_at: datetime
    retention_days: int
    policy_count: int
    policy_limit: int
