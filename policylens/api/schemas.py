"""Request and response bodies of the HTTP API."""

import uuid
from datetime import datetime
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictInt, StrictStr

from policylens.services.policies import NAME_MAX, clean_name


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
    # Null when the upload had already been completed: nothing new was queued.
    event_id: str | None
    policy_id: uuid.UUID
    document_id: uuid.UUID


class UploadStartIn(BaseModel):
    """What the browser declares about a file before uploading it straight to storage."""

    model_config = ConfigDict(extra="forbid")

    filename: StrictStr = Field(min_length=1, max_length=1024)
    size_bytes: StrictInt = Field(ge=1, le=2**53)
    sha256: StrictStr = Field(pattern=r"^[0-9a-f]{64}$")
    content_type: StrictStr = Field(min_length=1, max_length=255)


class UploadLinkOut(BaseModel):
    url: str
    method: str
    # Send exactly these headers with the upload; the signature covers them.
    headers: dict[str, str]
    expires_at: datetime


class DocumentFileOut(BaseModel):
    # A signed GET link to the stored PDF, valid until expires_at; it needs no cookie.
    url: str
    expires_at: datetime
    filename: str
    pages: int | None


class UploadTicketOut(BaseModel):
    document_id: uuid.UUID
    policy_id: uuid.UUID
    status: str
    upload: UploadLinkOut


class RunStatus(BaseModel):
    status: str
    output: Any = None


class SessionOut(BaseModel):
    """The visitor's anonymous session. The token itself is only ever in the httpOnly cookie."""

    expires_at: datetime
    retention_days: int
    policy_count: int
    policy_limit: int


def _policy_name(value: str) -> str:
    name = clean_name(value)
    if not name:
        raise ValueError("Give the policy a name.")
    if len(name) > NAME_MAX:
        raise ValueError(f"Keep the name to {NAME_MAX} characters or fewer.")
    return name


class PolicyNameIn(BaseModel):
    """Body of create and rename. The name is trimmed; blank or longer than 120 characters is refused."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[StrictStr, AfterValidator(_policy_name)]


class PolicyOut(BaseModel):
    id: uuid.UUID
    name: str
    status: str
    insurer: str | None
    plan_name: str | None
    created_at: datetime
    updated_at: datetime


class PolicyPageOut(BaseModel):
    items: list[PolicyOut]
    # Pass back as ?cursor= for the next page; null on the last page.
    next_cursor: str | None


class SummaryCitationOut(BaseModel):
    document_id: uuid.UUID | None
    page: int
    section: str | None
    clause_id: str | None
    quote: str


class SummaryFieldOut(BaseModel):
    key: str
    label: str
    # A number (rupees, percent, days or months, as `unit` says), a text, or a list of texts.
    value: int | str | list[str] | None
    unit: str | None
    confidence: float
    needs_review: bool
    citation: SummaryCitationOut | None


class PolicySummaryOut(BaseModel):
    policy_id: uuid.UUID
    confidence_threshold: float
    # Card order; empty until the policy's document has been read.
    fields: list[SummaryFieldOut]


class DocumentStatusOut(BaseModel):
    id: uuid.UUID
    policy_id: uuid.UUID
    policy_name: str
    filename: str | None
    # awaiting_upload, uploaded, scanning, parsing, indexing, ready or failed.
    status: str
    # Why it failed, in plain words; null unless failed.
    error: str | None
    # Whether POST /documents/{id}/retry can read it again.
    retryable: bool
    pages: int | None
    created_at: datetime
    updated_at: datetime


class DocumentListOut(BaseModel):
    # Newest first.
    items: list[DocumentStatusOut]


class ConversationIn(BaseModel):
    """Start a conversation about one of the session's policies, or all of them (no policy_id)."""

    model_config = ConfigDict(extra="forbid")

    policy_id: uuid.UUID | None = None


class ConversationOut(BaseModel):
    id: uuid.UUID
    policy_id: uuid.UUID | None
    title: str | None
    created_at: datetime


class ConversationSummaryOut(BaseModel):
    id: uuid.UUID
    policy_id: uuid.UUID | None
    # The first question, cut to 80 characters; null until a question is asked.
    title: str | None
    # Verdicts of the latest answers (up to five), oldest first.
    verdicts: list[str]
    created_at: datetime
    updated_at: datetime


class ConversationPageOut(BaseModel):
    items: list[ConversationSummaryOut]
    next_cursor: str | None


class HistoryMessageOut(BaseModel):
    id: uuid.UUID
    # user or assistant.
    role: str
    # The question, or the answer's summary.
    content: str
    # The verified answer contract (PRD 7.3) exactly as streamed; null for a question.
    answer: dict[str, Any] | None
    # The question an answer replies to.
    reply_to: uuid.UUID | None
    created_at: datetime


class MessagePageOut(BaseModel):
    items: list[HistoryMessageOut]
    next_cursor: str | None


class AskIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: StrictStr = Field(min_length=1, max_length=2000)
