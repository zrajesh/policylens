"""Domain values shared by services and workflows. No framework or infrastructure imports."""

import uuid
from datetime import datetime

from pydantic import BaseModel


class DocumentRef(BaseModel):
    """Who owns a document and where it belongs; carried by ingestion so every chunk is scoped."""

    user_id: uuid.UUID
    policy_id: uuid.UUID
    document_id: uuid.UUID
    source: str


class ChunkedDocument(BaseModel):
    chunks: list[str]
    ref: DocumentRef


class IndexResult(BaseModel):
    ingested: int


class SearchResult(BaseModel):
    contexts: list[str]
    sources: list[str]


class Answer(BaseModel):
    answer: str
    sources: list[str]
    num_contexts: int
    # True when a provider failed and this is the fallback reply instead of a real answer.
    degraded: bool = False


class RunState(BaseModel):
    status: str
    output: object = None


class ParsedDocument(BaseModel):
    """Text of a document, one entry per page, in reading order."""

    pages: list[str]


class Ranked(BaseModel):
    index: int
    score: float


class ScanResult(BaseModel):
    clean: bool
    signature: str | None = None


class OAuthIdentity(BaseModel):
    subject: str
    email: str
    email_verified: bool
    name: str | None = None


class AnonymousSession(BaseModel):
    """An anonymous browser session and the user row that owns its data. Never carries the token."""

    id: uuid.UUID
    user_id: uuid.UUID
    created_at: datetime
    expires_at: datetime


class SessionSummary(BaseModel):
    expires_at: datetime
    retention_days: int
    policy_count: int
    policy_limit: int


class NewUpload(BaseModel):
    policy_id: uuid.UUID
    document_id: uuid.UUID


class UploadAccepted(BaseModel):
    event_id: str
    policy_id: uuid.UUID
    document_id: uuid.UUID


class RateDecision(BaseModel):
    allowed: bool
    retry_after_s: int = 0


class OwnedPolicy(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    status: str
    created_at: datetime


class OwnedDocument(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    policy_id: uuid.UUID
    kind: str
    status: str
    created_at: datetime


class OwnedConversation(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    policy_id: uuid.UUID | None
    title: str | None
    created_at: datetime
