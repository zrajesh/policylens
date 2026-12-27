"""Interfaces the services depend on. Concrete implementations live in adapters/ and repositories/."""

import uuid
from collections.abc import AsyncIterator, Sequence
from datetime import datetime
from typing import Any, Protocol

from policylens.domain.models import (
    Acceptance,
    AnonymousSession,
    Answer,
    ConversationSummary,
    DocumentStatusView,
    ExistingDocument,
    HistoryMessage,
    IndexTarget,
    NewQuestion,
    OAuthIdentity,
    OwnedConversation,
    OwnedDocument,
    OwnedPolicy,
    PageKey,
    ParsedDocument,
    PendingUpload,
    PolicyView,
    Ranked,
    RateDecision,
    RetryTicket,
    RunState,
    ScanResult,
    StoredDocument,
    StoredFile,
    StoredQuestion,
    StreamedAnswer,
    SummaryField,
)
from policylens.domain.policy import RetryPolicy

ChatMessage = dict[str, str]


class JobQueue(Protocol):
    async def send(self, name: str, data: dict[str, Any]) -> str:
        """Queue a job and return its event id. Raises UpstreamUnavailable."""
        ...

    async def run_state(self, event_id: str, *, user_id: uuid.UUID) -> RunState:
        """Latest run state of an event sent for `user_id`. Raises NotFound when the event is unknown or
        belongs to someone else (the same error either way), and UpstreamUnavailable."""
        ...


class VectorStore(Protocol):
    async def upsert(self, ids: list[str], vectors: list[list[float]], payloads: list[dict[str, Any]]) -> None:
        """Every payload carries user_id, policy_id and document_id."""
        ...

    async def search(
        self,
        vector: list[float],
        top_k: int,
        *,
        user_id: uuid.UUID,
        policy_id: uuid.UUID | None = None,
        documents: list[tuple[uuid.UUID, int]] | None = None,
    ) -> list[dict[str, Any]]:
        """Payloads of the nearest points owned by `user_id` (and in `policy_id`, when given; and of one
        of `documents` at that version, when given), best first. There is deliberately no way to search
        without an owner."""
        ...

    async def delete_for_user(self, user_id: uuid.UUID) -> None:
        """Delete every point owned by `user_id`. Idempotent."""
        ...

    async def delete_for_document(self, user_id: uuid.UUID, document_id: uuid.UUID) -> None:
        """Delete every point of one of the user's documents. Idempotent."""
        ...


class SessionStore(Protocol):
    """Anonymous sessions and the anonymous users that own their data."""

    async def create(self, token_hash: str, expires_at: datetime) -> AnonymousSession:
        """Create an anonymous user and its session in one transaction."""
        ...

    async def find_live(self, token_hash: str, now: datetime) -> AnonymousSession | None:
        """The session with this token hash, unless it has expired."""
        ...

    async def touch(self, session_id: uuid.UUID, now: datetime) -> None:
        """Record that the session was used (it does not extend the session)."""
        ...

    async def policy_count(self, user_id: uuid.UUID) -> int: ...

    async def user_exists(self, user_id: uuid.UUID) -> bool: ...

    async def session_ids(self, user_id: uuid.UUID) -> list[uuid.UUID]: ...

    async def storage_keys(self, user_id: uuid.UUID) -> list[str]:
        """Storage keys of every document the user owns."""
        ...

    async def stale_users(self, created_before: datetime, now: datetime, limit: int) -> list[uuid.UUID]:
        """Anonymous users created before `created_before`, or whose session has expired by `now`."""
        ...

    async def delete_user(self, user_id: uuid.UUID) -> None:
        """Delete the user row; every owned row goes with it (ON DELETE CASCADE). Idempotent."""
        ...


class DocumentUploads(Protocol):
    """Documents declared before their file arrives (1.9). Every method is scoped to `user_id`."""

    async def existing(self, user_id: uuid.UUID, sha256: str) -> ExistingDocument | None:
        """The user's kept document with this hash (not failed, not still awaiting its file), if any."""
        ...

    async def declare(
        self,
        user_id: uuid.UUID,
        policy_id: uuid.UUID,
        *,
        storage_key: str,
        filename: str,
        sha256: str,
        size_bytes: int,
        expires_at: datetime,
        limit: int,
        request_id: str | None,
    ) -> uuid.UUID | None:
        """Insert a document awaiting its file, with a document.create audit entry. None when the
        policy is not the user's. Raises DuplicateDocument (with the existing ids) for a kept file of
        the same hash, and Unauthenticated when the user is gone."""
        ...

    async def pending(self, user_id: uuid.UUID, document_id: uuid.UUID) -> PendingUpload | None: ...

    async def accept(
        self, user_id: uuid.UUID, document_id: uuid.UUID, *, storage_key: str, request_id: str | None
    ) -> Acceptance:
        """Mark a checked upload 'uploaded', kept under `storage_key`, with a document.upload audit
        entry; or, when the user kept a file of the same hash meanwhile, mark it failed and report it."""
        ...

    async def reject(self, user_id: uuid.UUID, document_id: uuid.UUID, reason: str) -> None:
        """Mark a document still awaiting its file as failed, with the reason shown to its owner. A policy
        whose every document failed fails too, which frees its slot."""
        ...

    async def reopen(self, user_id: uuid.UUID, document_id: uuid.UUID) -> None:
        """Undo accept (its audit entry too) when the ingestion event could not be queued."""
        ...


class DocumentRetries(Protocol):
    """Reading a failed document again (1.10). Scoped to `user_id`."""

    async def reopen_failed(self, user_id: uuid.UUID, document_id: uuid.UUID, *, limit: int) -> RetryTicket | None:
        """Mark a failed, retryable document 'uploaded' again and return what it failed with. None when
        the user owns no such document; a ticket with no reason when it isn't failed. Raises
        NotRetryable, PolicyLimitReached (its policy would hold a slot again) and DuplicateDocument."""
        ...

    async def restore_failure(self, user_id: uuid.UUID, ticket: RetryTicket) -> None:
        """Undo reopen_failed when the retry could not be queued."""
        ...


class PolicyFieldStore(Protocol):
    """Summary-card fields of a policy (1.13), read and written through its owner."""

    async def replace(
        self, user_id: uuid.UUID, policy_id: uuid.UUID, document_id: uuid.UUID, version: int, fields: list[SummaryField]
    ) -> bool:
        """Store the fields read from one document as the policy's summary for `version`, replacing any
        earlier ones, and make that version the policy's active one. False if the policy is gone or
        someone else's."""
        ...

    async def current(self, user_id: uuid.UUID, policy_id: uuid.UUID) -> list[SummaryField] | None:
        """The active version's fields in card order ([] before any were read); None if the policy is
        not the user's."""
        ...


class DocumentFiles(Protocol):
    """A ready document's stored file, always through its owner."""

    async def stored(self, user_id: uuid.UUID, document_id: uuid.UUID) -> StoredDocument | None:
        """None for another user's, an unknown or a not-ready document."""
        ...


class DocumentStatuses(Protocol):
    """The library's view of the documents table (1.11). Scoped to `user_id`."""

    async def for_user(self, user_id: uuid.UUID, *, limit: int) -> list[DocumentStatusView]:
        """The user's `limit` newest documents, newest first by (created_at, id)."""
        ...


class AnswerSources(Protocol):
    """What an answer may be drawn from (1.15). Scoped to `user_id`."""

    async def ready_versions(self, user_id: uuid.UUID, policy_id: uuid.UUID | None) -> list[tuple[uuid.UUID, int]]:
        """(document id, version) of the user's ready documents, in one policy or all."""
        ...


class Conversations(Protocol):
    """Conversations for streamed answers (1.15). Every method is scoped to `user_id`."""

    async def get_for_user(self, user_id: uuid.UUID, resource_id: uuid.UUID) -> OwnedConversation | None: ...

    async def create(self, user_id: uuid.UUID, policy_id: uuid.UUID | None) -> OwnedConversation | None:
        """None when `policy_id` is not the user's."""
        ...

    async def add_question(self, user_id: uuid.UUID, conversation_id: uuid.UUID | None, question: str) -> NewQuestion:
        """NotFound unless the user owns the conversation."""
        ...

    async def earlier_questions(
        self, user_id: uuid.UUID, conversation_id: uuid.UUID, before: uuid.UUID, limit: int
    ) -> list[str]: ...

    async def add_streamed_answer(
        self, user_id: uuid.UUID, question: NewQuestion, answer: StreamedAnswer
    ) -> uuid.UUID | None:
        """None when the conversation, or a policy the answer drew from, is gone."""
        ...


class ConversationHistory(Protocol):
    """Listing conversations and reading their history (1.16). Every method is scoped to `user_id`."""

    async def page(
        self, user_id: uuid.UUID, *, policy_id: uuid.UUID | None, after: PageKey | None, size: int
    ) -> list[ConversationSummary] | None:
        """The user's conversations, newest first; about `policy_id` only when given. None when that
        policy is not the user's."""
        ...

    async def summary(self, user_id: uuid.UUID, conversation_id: uuid.UUID) -> ConversationSummary | None: ...

    async def messages(
        self, user_id: uuid.UUID, conversation_id: uuid.UUID, *, after: PageKey | None, size: int
    ) -> list[HistoryMessage] | None:
        """The conversation's messages, oldest first; None unless the user owns it."""
        ...


class PolicyLibrary(Protocol):
    """The policies API's view of the policies table. Every method takes the owner, and a policy that
    belongs to someone else is treated exactly like one that does not exist. Every mutation writes its
    audit entry (actor, action, policy id, request id; never a name) in the same transaction."""

    async def create(self, user_id: uuid.UUID, *, name: str, limit: int, request_id: str | None) -> PolicyView:
        """Raises PolicyLimitReached when the user already has `limit` policies that haven't failed."""
        ...

    async def page(self, user_id: uuid.UUID, *, after: PageKey | None, size: int) -> list[PolicyView]:
        """Up to `size` of the user's policies older than `after`, newest first by (created_at, id)."""
        ...

    async def get(self, user_id: uuid.UUID, policy_id: uuid.UUID) -> PolicyView | None: ...

    async def rename(
        self, user_id: uuid.UUID, policy_id: uuid.UUID, *, name: str, request_id: str | None
    ) -> PolicyView | None: ...

    async def files(self, user_id: uuid.UUID, policy_id: uuid.UUID) -> list[StoredFile] | None:
        """The stored files of the policy's documents, or None when the policy isn't the user's."""
        ...

    async def delete(self, user_id: uuid.UUID, policy_id: uuid.UUID, *, request_id: str | None) -> bool:
        """Delete the policy and its documents (cascade). False when it isn't the user's."""
        ...


class DocumentIndexStore(Protocol):
    async def index_target(self, user_id: uuid.UUID, document_id: uuid.UUID) -> IndexTarget | None:
        """The document's stored file and name, or None if it is gone (or someone else's)."""
        ...

    async def set_status(
        self,
        user_id: uuid.UUID,
        document_id: uuid.UUID,
        status: str,
        error: str | None = None,
        *,
        reason: str | None = None,
        pages: int | None = None,
    ) -> None:
        """Set the document's status (scanning, parsing, indexing, ready, failed with the message shown
        to its owner and a reason code) and its policy's to match. `pages` is recorded when given."""
        ...


class ConversationStore(Protocol):
    async def add_question(self, user_id: uuid.UUID, conversation_id: uuid.UUID | None, question: str) -> NewQuestion:
        """Store and commit the question as a user message, in the given conversation (NotFound unless the
        user owns it) or a new one, before its job is queued."""
        ...

    async def remove_question(self, user_id: uuid.UUID, question: NewQuestion) -> None:
        """Undo add_question (and the conversation it started) when queueing failed."""
        ...

    async def question(self, user_id: uuid.UUID, message_id: uuid.UUID) -> StoredQuestion | None: ...

    async def add_answer(self, user_id: uuid.UUID, question: StoredQuestion, answer: Answer) -> uuid.UUID | None:
        """Store the answer as an assistant message after the question; None if the conversation is gone."""
        ...

    async def answer(self, user_id: uuid.UUID, message_id: uuid.UUID) -> Answer | None:
        """The stored answer, if the user owns it."""
        ...


class OwnedReader[T](Protocol):
    """Session-scoped read: another user's id gives None, exactly like an id that does not exist.
    Endpoints that take a resource id (1.8, 1.9, 1.16) read through one of these."""

    async def get_for_user(self, user_id: uuid.UUID, resource_id: uuid.UUID) -> T | None: ...


PolicyReader = OwnedReader[OwnedPolicy]
DocumentReader = OwnedReader[OwnedDocument]
ConversationReader = OwnedReader[OwnedConversation]


class RateLimiter(Protocol):
    async def hit(self, key: str, limit: int, window_s: int) -> RateDecision:
        """Count one use of `key` in the current fixed window. Keys never hold a raw IP or token."""
        ...


class SessionCache(Protocol):
    async def forget(self, session_ids: Sequence[uuid.UUID]) -> None:
        """Delete every cached value (rate-limit counters included) kept for these sessions."""
        ...


# Provider adapters. Every implementation has a deterministic simulator (adapters/), carries its
# `provider` name, its RetryPolicy as `policy`, and whether it sits on the request path. Every
# method raises UpstreamUnavailable when the provider fails, times out or is unreachable.


class ProviderAdapter(Protocol):
    @property
    def provider(self) -> str:
        """The provider's name, or "simulator"."""
        ...

    @property
    def request_path(self) -> bool:
        """True when users wait on this call; its timeout is then at most 2 s."""
        ...

    @property
    def policy(self) -> RetryPolicy: ...


class LLM(ProviderAdapter, Protocol):
    async def complete(self, messages: list[ChatMessage], max_tokens: int = 1024, temperature: float = 0.2) -> str: ...

    def stream(
        self, messages: list[ChatMessage], max_tokens: int = 1024, temperature: float = 0.2
    ) -> AsyncIterator[str]:
        """Answer text in pieces as the provider produces them."""
        ...


class Embedder(ProviderAdapter, Protocol):
    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class Parser(ProviderAdapter, Protocol):
    async def parse(self, content: bytes, filename: str) -> ParsedDocument: ...


class Reranker(ProviderAdapter, Protocol):
    async def rerank(self, query: str, documents: list[str], top_n: int) -> list[Ranked]:
        """The top_n documents by relevance, best first, as indexes into `documents`."""
        ...


class ObjectStorage(ProviderAdapter, Protocol):
    async def put(self, key: str, content: bytes, content_type: str) -> None: ...

    async def get(self, key: str, max_bytes: int | None = None) -> bytes:
        """Raises NotFound when the key does not exist, and PayloadTooLarge (without reading it all) when
        `max_bytes` is given and the object is larger."""
        ...

    async def delete(self, key: str) -> None:
        """Idempotent: deleting a missing key succeeds."""
        ...

    async def delete_prefix(self, prefix: str) -> None:
        """Delete every object under `prefix` (ending in '/'). Idempotent."""
        ...

    def presign_put(self, key: str, content_type: str, expires_s: int) -> str: ...

    def presign_get(self, key: str, expires_s: int) -> str: ...


class EmailSender(ProviderAdapter, Protocol):
    async def send(self, to: str, subject: str, text: str, idempotency_key: str | None = None) -> str:
        """Send one transactional email and return the provider's message id."""
        ...


class MalwareScanner(ProviderAdapter, Protocol):
    async def scan(self, content: bytes, filename: str) -> ScanResult: ...


class OAuthProvider(ProviderAdapter, Protocol):
    def authorization_url(self, state: str, code_challenge: str, redirect_uri: str) -> str: ...

    async def exchange_code(self, code: str, code_verifier: str, redirect_uri: str) -> OAuthIdentity: ...


class Probe(Protocol):
    async def check(self) -> bool:
        """True when the dependency is reachable and healthy."""
        ...
