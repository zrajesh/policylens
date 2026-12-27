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


class IndexResult(BaseModel):
    ingested: int


class SearchResult(BaseModel):
    contexts: list[str]
    sources: list[str]
    # The policies the contexts came from, so deleting a policy can find the answers built from it.
    policy_ids: list[uuid.UUID] = []


class Answer(BaseModel):
    answer: str
    sources: list[str]
    num_contexts: int
    # True when a provider failed and this is the fallback reply instead of a real answer.
    degraded: bool = False
    # Stored with the answer, never shown: deleting one of these policies deletes the answer too.
    policy_ids: list[uuid.UUID] = []


class StreamedAnswer(BaseModel):
    """A streamed answer (1.15) as it is stored: the summary as the message text, the whole contract and
    its timings in `details`."""

    summary: str
    details: dict[str, object]
    # Stored with the answer, never shown: deleting one of these policies deletes the answer too.
    policy_ids: list[uuid.UUID]
    model: str | None
    prompt_version: str
    latency_ms: int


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
    # Null when the upload had already been completed: nothing new was queued.
    event_id: str | None
    policy_id: uuid.UUID
    document_id: uuid.UUID


class UploadLink(BaseModel):
    url: str
    method: str
    headers: dict[str, str]
    expires_at: datetime


class StoredDocument(BaseModel):
    """A ready document's stored file, read through its owner (the viewer, 1.18)."""

    document_id: uuid.UUID
    storage_key: str
    filename: str | None
    pages: int | None


class DocumentFileLink(BaseModel):
    """A short-lived signed link to read one of the session's own stored PDFs."""

    url: str
    expires_at: datetime
    filename: str
    pages: int | None


class UploadTicket(BaseModel):
    """A declared document waiting for its file, and where the browser sends the file."""

    document_id: uuid.UUID
    policy_id: uuid.UUID
    status: str
    upload: UploadLink


class PendingUpload(BaseModel):
    """What complete checks the arrived file against."""

    document_id: uuid.UUID
    policy_id: uuid.UUID
    status: str
    storage_key: str
    sha256: str
    size_bytes: int | None
    upload_expires_at: datetime | None
    error: str | None = None


class ExistingDocument(BaseModel):
    """Where a file with the same hash already is, reported with a duplicate."""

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


class PolicyView(BaseModel):
    """What the policies API shows of a policy."""

    id: uuid.UUID
    name: str
    status: str
    insurer: str | None
    plan_name: str | None
    created_at: datetime
    updated_at: datetime


class DocumentStatusView(BaseModel):
    """One document as the library shows it (1.11): where its reading is, and why it failed."""

    id: uuid.UUID
    policy_id: uuid.UUID
    policy_name: str
    filename: str | None
    status: str
    # The plain message shown to the owner when the document failed; None otherwise.
    error: str | None
    # A failed document that Retry can read again (not an unsafe file, nor an upload that never finished).
    retryable: bool
    pages: int | None
    created_at: datetime
    updated_at: datetime


class PageKey(BaseModel):
    """Where a page of policies ends: the list is ordered by (created_at, id), newest first."""

    created_at: datetime
    id: uuid.UUID


class PolicyPage(BaseModel):
    items: list[PolicyView]
    next_cursor: str | None


class StoredFile(BaseModel):
    document_id: uuid.UUID
    storage_key: str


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


class ConversationSummary(BaseModel):
    """A conversation as listed (1.16): named after its first question (null until one is asked), with
    the verdicts of its latest answers, oldest first."""

    id: uuid.UUID
    policy_id: uuid.UUID | None
    title: str | None
    verdicts: list[str]
    created_at: datetime
    updated_at: datetime


class ConversationPage(BaseModel):
    items: list[ConversationSummary]
    next_cursor: str | None


class HistoryMessage(BaseModel):
    """One message of a conversation's history. An answer carries its verified contract exactly as the
    stream's `answer` event sent it; never the policies or passages it drew on."""

    id: uuid.UUID
    role: str
    content: str
    answer: dict[str, object] | None
    reply_to: uuid.UUID | None
    created_at: datetime


class MessagePage(BaseModel):
    items: list[HistoryMessage]
    next_cursor: str | None


class IndexTarget(BaseModel):
    """What the indexing job needs to find a document's stored file, read from its row."""

    user_id: uuid.UUID
    policy_id: uuid.UUID
    document_id: uuid.UUID
    storage_key: str
    filename: str | None
    # The SHA-256 checked when the upload completed: ingestion reads only bytes that match it.
    sha256: str | None = None
    status: str = "uploaded"
    version: int = 1


class AnswerRef(BaseModel):
    """What the answering job reports: the id of the stored answer, never its text."""

    message_id: uuid.UUID | None


class StoredQuestion(BaseModel):
    conversation_id: uuid.UUID
    message_id: uuid.UUID
    content: str
    policy_id: uuid.UUID | None


class NewQuestion(BaseModel):
    conversation_id: uuid.UUID
    message_id: uuid.UUID
    # True when this question started the conversation, so undoing it removes the conversation too.
    started_conversation: bool = False


class QueryAccepted(BaseModel):
    event_id: str
    conversation_id: uuid.UUID
    message_id: uuid.UUID


class Acceptance(BaseModel):
    """The outcome of keeping a checked upload."""

    accepted: bool
    duplicate_of: ExistingDocument | None = None


class RetryTicket(BaseModel):
    """A failed document reopened for another reading."""

    policy_id: uuid.UUID
    document_id: uuid.UUID
    # What it failed with, put back if the retry can't be queued.
    error: str | None
    reason: str | None


class SummaryCitation(BaseModel):
    document_id: uuid.UUID | None
    page: int
    section: str | None
    clause_id: str | None
    quote: str


class SummaryField(BaseModel):
    """One field of a policy's summary card (1.13). `value` is a number, text or a list of texts."""

    key: str
    label: str
    value: int | str | list[str] | None
    unit: str | None
    confidence: float
    needs_review: bool
    citation: SummaryCitation | None


class PolicySummary(BaseModel):
    policy_id: uuid.UUID
    confidence_threshold: float
    fields: list[SummaryField]
