"""Policies, documents and conversations in Postgres, always read through their owner.

Every getter takes the caller's user id and returns None for a row that belongs to someone else, the
same as for a row that does not exist, so no endpoint can tell the two apart.
"""

import json
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, delete, exists, func, insert, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from policylens.db.tables import AuditLog, Conversation, Document, Message, Policy, PolicyField, User
from policylens.domain.errors import (
    DUPLICATE_MESSAGE,
    LINK_EXPIRED_MESSAGE,
    DuplicateDocument,
    NotFound,
    NotRetryable,
    PolicyLimitReached,
    Unauthenticated,
)
from policylens.domain.models import (
    Acceptance,
    Answer,
    ConversationSummary,
    DocumentStatusView,
    ExistingDocument,
    HistoryMessage,
    IndexTarget,
    NewQuestion,
    NewUpload,
    OwnedConversation,
    OwnedDocument,
    OwnedPolicy,
    PageKey,
    PendingUpload,
    PolicyView,
    RetryTicket,
    StoredDocument,
    StoredFile,
    StoredQuestion,
    StreamedAnswer,
    SummaryCitation,
    SummaryField,
)
from policylens.domain.summary_fields import CONFIDENCE_THRESHOLD, FIELD_KEYS, LABELS

# A failed ingestion does not hold a policy slot, and its file may be uploaded again.
FAILED = "failed"
# Declared, but the file has not been checked yet (1.9): not a duplicate of anything.
AWAITING_UPLOAD = "awaiting_upload"
CONVERSATION_NOT_FOUND = "We couldn't find that conversation."
# A conversation is named after its first question, cut at a word to at most this many characters.
TITLE_MAX = 80
# How many of a conversation's latest verdicts the list shows.
LISTED_VERDICTS = 5


def conversation_title(question: str) -> str:
    text = " ".join(question.split())
    if len(text) <= TITLE_MAX:
        return text
    cut = text[: TITLE_MAX - 1]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,.;:") + "…"


UNSAFE_NOT_RETRYABLE = "This file was flagged by our virus scan, so it can't be read again. Add a clean copy."
UPLOAD_NOT_RETRYABLE = "This upload never finished, so there is nothing to read again. Add the file again."
# Policy status that follows each document status.
# An empty policy (its create response lost, or never given a file) stops holding a slot after this.
EMPTY_POLICY_GRACE = timedelta(minutes=10)


def policy_limit_message(limit: int) -> str:
    return f"You can keep up to {limit} policies at a time. To add another, delete one of them first."


def counted_policies(user_id: uuid.UUID) -> ColumnElement[bool]:
    """The policies that count toward a session's cap: all but the failed ones."""
    return (Policy.user_id == user_id) & (Policy.status != FAILED)


def _kept(user_id: uuid.UUID, sha256: str) -> ColumnElement[bool]:
    """The user's documents with this hash whose file was checked and kept."""
    return (
        (Document.user_id == user_id) & (Document.sha256 == sha256) & Document.status.not_in((FAILED, AWAITING_UPLOAD))
    )


async def _existing(
    s: AsyncSession, user_id: uuid.UUID, sha256: str, excluding: uuid.UUID | None = None
) -> ExistingDocument | None:
    query = select(Document.policy_id, Document.id.label("document_id")).where(_kept(user_id, sha256))
    if excluding is not None:
        query = query.where(Document.id != excluding)
    row = (await s.execute(query.order_by(Document.created_at, Document.id).limit(1))).one_or_none()
    return ExistingDocument.model_validate(row, from_attributes=True) if row else None


async def _check_can_add(s: AsyncSession, user_id: uuid.UUID, sha256: str, limit: int) -> None:
    if await s.scalar(select(exists().where(_kept(user_id, sha256)))):
        raise DuplicateDocument(DUPLICATE_MESSAGE)
    await _check_cap(s, user_id, limit)


_POLICY_VIEW = (
    Policy.id,
    Policy.name,
    Policy.status,
    Policy.insurer,
    Policy.plan_name,
    Policy.created_at,
    Policy.updated_at,
)


def _view(row: Any) -> PolicyView:
    return PolicyView.model_validate(row, from_attributes=True)


async def _audit(
    s: AsyncSession,
    user_id: uuid.UUID,
    action: str,
    resource_id: uuid.UUID,
    request_id: str | None,
    resource_type: str = "policy",
) -> None:
    # Ids only: the audit trail outlives the session, so it never holds a name or any content.
    await s.execute(
        insert(AuditLog).values(
            actor_id=user_id,
            action=action,
            resource_type=resource_type,
            resource_id=str(resource_id),
            request_id=request_id,
        )
    )


async def _lock_owner(s: AsyncSession, user_id: uuid.UUID) -> None:
    # The row lock serialises one user's additions, so concurrent requests can't pass the cap together.
    if await s.scalar(select(User.id).where(User.id == user_id).with_for_update()) is None:
        raise Unauthenticated()


async def _check_cap(s: AsyncSession, user_id: uuid.UUID, limit: int) -> None:
    count = await s.scalar(select(func.count()).select_from(Policy).where(counted_policies(user_id)))
    if int(count or 0) >= limit:
        raise PolicyLimitReached(policy_limit_message(limit))


async def _settle_policies(s: AsyncSession, user_id: uuid.UUID) -> None:
    """A policy whose every document failed is failed too, so it no longer holds a slot."""
    any_document = exists().where(Document.policy_id == Policy.id, Document.user_id == user_id)
    any_alive = exists().where(Document.policy_id == Policy.id, Document.user_id == user_id, Document.status != FAILED)
    await s.execute(
        update(Policy)
        .where(Policy.user_id == user_id, Policy.status != FAILED, any_document, ~any_alive)
        .values(status=FAILED)
    )


async def _derive_policy_status(s: AsyncSession, user_id: uuid.UUID, policy_id: uuid.UUID) -> None:
    """A policy follows all of its documents, not the one that changed last: ready while any is ready,
    processing while any other is alive, failed only when every one failed. A policy with no documents
    keeps its status."""
    statuses = set(
        (
            await s.scalars(select(Document.status).where(Document.policy_id == policy_id, Document.user_id == user_id))
        ).all()
    )
    if not statuses:
        return
    derived = "ready" if "ready" in statuses else "processing" if statuses - {FAILED} else FAILED
    await s.execute(update(Policy).where(Policy.id == policy_id, Policy.user_id == user_id).values(status=derived))


async def _expire_abandoned(s: AsyncSession, user_id: uuid.UUID) -> None:
    """Uploads whose link expired before complete was called fail, and free their policy's slot.
    Run under the owner's lock before every cap check, so an abandoned upload never locks anyone out."""
    await s.execute(
        update(Document)
        .where(
            Document.user_id == user_id,
            Document.status == AWAITING_UPLOAD,
            Document.upload_expires_at <= func.now(),
        )
        .values(status=FAILED, error=LINK_EXPIRED_MESSAGE)
    )
    await _settle_policies(s, user_id)
    # A policy that never got a file within the grace period stops holding a slot too. Giving it a file
    # later checks the cap again (declare).
    no_document = ~exists().where(Document.policy_id == Policy.id, Document.user_id == user_id)
    await s.execute(
        update(Policy)
        .where(
            Policy.user_id == user_id,
            Policy.status != FAILED,
            Policy.created_at <= func.now() - EMPTY_POLICY_GRACE,
            no_document,
        )
        .values(status=FAILED)
    )


class SqlPolicyLibrary:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def create(self, user_id: uuid.UUID, *, name: str, limit: int, request_id: str | None) -> PolicyView:
        async with self._sessions.begin() as s:
            await _lock_owner(s, user_id)
            await _expire_abandoned(s, user_id)
            await _check_cap(s, user_id, limit)
            row = (await s.execute(insert(Policy).values(user_id=user_id, name=name).returning(*_POLICY_VIEW))).one()
            await _audit(s, user_id, "policy.create", row.id, request_id)
        return _view(row)

    async def page(self, user_id: uuid.UUID, *, after: PageKey | None, size: int) -> list[PolicyView]:
        query = select(*_POLICY_VIEW).where(Policy.user_id == user_id)
        if after is not None:
            query = query.where(tuple_(Policy.created_at, Policy.id) < tuple_(after.created_at, after.id))
        query = query.order_by(Policy.created_at.desc(), Policy.id.desc()).limit(size)
        async with self._sessions() as s:
            rows = (await s.execute(query)).all()
        return [_view(row) for row in rows]

    async def get(self, user_id: uuid.UUID, policy_id: uuid.UUID) -> PolicyView | None:
        async with self._sessions() as s:
            row = (
                await s.execute(select(*_POLICY_VIEW).where(Policy.id == policy_id, Policy.user_id == user_id))
            ).one_or_none()
        return _view(row) if row else None

    async def rename(
        self, user_id: uuid.UUID, policy_id: uuid.UUID, *, name: str, request_id: str | None
    ) -> PolicyView | None:
        async with self._sessions.begin() as s:
            row = (
                await s.execute(
                    update(Policy)
                    .where(Policy.id == policy_id, Policy.user_id == user_id)
                    .values(name=name)
                    .returning(*_POLICY_VIEW)
                )
            ).one_or_none()
            if row is None:
                return None
            await _audit(s, user_id, "policy.rename", policy_id, request_id)
        return _view(row)

    async def files(self, user_id: uuid.UUID, policy_id: uuid.UUID) -> list[StoredFile] | None:
        async with self._sessions() as s:
            owned = await s.scalar(select(Policy.id).where(Policy.id == policy_id, Policy.user_id == user_id))
            if owned is None:
                return None
            rows = (
                await s.execute(
                    select(Document.id, Document.storage_key).where(
                        Document.policy_id == policy_id, Document.user_id == user_id
                    )
                )
            ).all()
        return [StoredFile(document_id=row.id, storage_key=row.storage_key) for row in rows]

    async def delete(self, user_id: uuid.UUID, policy_id: uuid.UUID, *, request_id: str | None) -> bool:
        async with self._sessions.begin() as s:
            owned_policy = await s.scalar(
                select(Policy.id).where(Policy.id == policy_id, Policy.user_id == user_id).with_for_update()
            )
            if owned_policy is None:
                return False
            # Nothing built from the policy stays readable. Its own conversations go first (their messages
            # cascade): once the policy row is gone the foreign key would set their policy_id to null.
            await s.execute(
                delete(Conversation).where(Conversation.policy_id == policy_id, Conversation.user_id == user_id)
            )
            await _delete_answers_citing(s, user_id, policy_id)
            await s.execute(delete(Policy).where(Policy.id == policy_id, Policy.user_id == user_id))
            await _audit(s, user_id, "policy.delete", policy_id, request_id)
        return True


async def _delete_answers_citing(s: AsyncSession, user_id: uuid.UUID, policy_id: uuid.UUID) -> None:
    """Delete the user's answers that drew on the policy, and the questions they replied to."""
    owned = select(Conversation.id).where(Conversation.user_id == user_id)
    replied_to = (
        await s.execute(
            delete(Message)
            .where(
                Message.conversation_id.in_(owned),
                Message.role == "assistant",
                Message.answer_json["policy_ids"].contains([str(policy_id)]),
            )
            .returning(Message.answer_json["reply_to"].astext)
        )
    ).scalars()
    questions = [uuid.UUID(q) for q in replied_to if q]
    if questions:
        await s.execute(
            delete(Message).where(Message.id.in_(questions), Message.conversation_id.in_(owned), Message.role == "user")
        )


class SqlPolicyRepository:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def get_for_user(self, user_id: uuid.UUID, resource_id: uuid.UUID) -> OwnedPolicy | None:
        async with self._sessions() as s:
            row = (
                await s.execute(
                    select(Policy.id, Policy.user_id, Policy.status, Policy.created_at).where(
                        Policy.id == resource_id, Policy.user_id == user_id
                    )
                )
            ).one_or_none()
        return OwnedPolicy.model_validate(row, from_attributes=True) if row else None

    async def check_can_add(self, user_id: uuid.UUID, *, sha256: str, limit: int) -> None:
        async with self._sessions() as s:
            await _check_can_add(s, user_id, sha256, limit)

    async def add_policy_with_document(
        self,
        user_id: uuid.UUID,
        *,
        storage_key: str,
        sha256: str,
        filename: str,
        limit: int,
        name: str | None = None,
        request_id: str | None = None,
    ) -> NewUpload:
        async with self._sessions.begin() as s:
            await _lock_owner(s, user_id)
            await _check_can_add(s, user_id, sha256, limit)
            policy_id = (
                await s.execute(
                    insert(Policy).values(user_id=user_id, **({"name": name} if name else {})).returning(Policy.id)
                )
            ).scalar_one()
            await _audit(s, user_id, "policy.create", policy_id, request_id)
            document_id = (
                await s.execute(
                    insert(Document)
                    .values(
                        user_id=user_id,
                        policy_id=policy_id,
                        kind="wording",
                        storage_key=storage_key,
                        filename=filename,
                        sha256=sha256,
                        status="uploaded",
                    )
                    .returning(Document.id)
                )
            ).scalar_one()
        return NewUpload(policy_id=policy_id, document_id=document_id)

    async def remove_upload(self, user_id: uuid.UUID, policy_id: uuid.UUID) -> None:
        """Undo the upload as if it never happened, its policy.create audit entry included."""
        async with self._sessions.begin() as s:
            removed = await s.scalar(
                delete(Policy).where(Policy.id == policy_id, Policy.user_id == user_id).returning(Policy.id)
            )
            if removed is not None:
                await s.execute(
                    delete(AuditLog).where(
                        AuditLog.actor_id == user_id,
                        AuditLog.resource_type == "policy",
                        AuditLog.resource_id == str(policy_id),
                    )
                )


class SqlDocumentUploads:
    """Documents declared before their file arrives (1.9), checked on complete, always through the owner."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def existing(self, user_id: uuid.UUID, sha256: str) -> ExistingDocument | None:
        async with self._sessions() as s:
            return await _existing(s, user_id, sha256)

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
        """A new document waiting for its file, or None when the policy is not this user's. A failed
        policy given a new file holds a slot again, so it is checked against the cap first."""
        async with self._sessions.begin() as s:
            await _lock_owner(s, user_id)
            await _expire_abandoned(s, user_id)
            status = await s.scalar(
                select(Policy.status).where(Policy.id == policy_id, Policy.user_id == user_id).with_for_update()
            )
            if status is None:
                return None
            if (found := await _existing(s, user_id, sha256)) is not None:
                raise DuplicateDocument.of(found.policy_id, found.document_id)
            if status == FAILED:
                await _check_cap(s, user_id, limit)
                await s.execute(
                    update(Policy).where(Policy.id == policy_id, Policy.user_id == user_id).values(status="processing")
                )
            document_id: uuid.UUID = (
                await s.execute(
                    insert(Document)
                    .values(
                        user_id=user_id,
                        policy_id=policy_id,
                        kind="wording",
                        storage_key=storage_key,
                        filename=filename,
                        sha256=sha256,
                        size_bytes=size_bytes,
                        upload_expires_at=expires_at,
                        status=AWAITING_UPLOAD,
                    )
                    .returning(Document.id)
                )
            ).scalar_one()
            await _audit(s, user_id, "document.create", document_id, request_id, "document")
        return document_id

    async def pending(self, user_id: uuid.UUID, document_id: uuid.UUID) -> PendingUpload | None:
        columns = (
            Document.id.label("document_id"),
            Document.policy_id,
            Document.status,
            Document.storage_key,
            Document.sha256,
            Document.size_bytes,
            Document.upload_expires_at,
            Document.error,
        )
        async with self._sessions() as s:
            row = (
                await s.execute(select(*columns).where(Document.id == document_id, Document.user_id == user_id))
            ).one_or_none()
        return PendingUpload.model_validate(row, from_attributes=True) if row else None

    async def accept(
        self, user_id: uuid.UUID, document_id: uuid.UUID, *, storage_key: str, request_id: str | None
    ) -> Acceptance:
        """Keep a checked file under `storage_key` (where the checked bytes were copied, out of reach of
        the upload link), unless the user already kept one with the same hash: then this one fails.
        The owner's row lock orders concurrent completes, so two copies can't both be kept."""
        async with self._sessions.begin() as s:
            await _lock_owner(s, user_id)
            row = (
                await s.execute(
                    select(Document.sha256, Document.status)
                    .where(Document.id == document_id, Document.user_id == user_id)
                    .with_for_update()
                )
            ).one_or_none()
            if row is None or row.status != AWAITING_UPLOAD:
                return Acceptance(accepted=False)
            if (found := await _existing(s, user_id, row.sha256, excluding=document_id)) is not None:
                await s.execute(
                    update(Document)
                    .where(Document.id == document_id, Document.user_id == user_id)
                    .values(status=FAILED, error=DUPLICATE_MESSAGE, upload_expires_at=None)
                )
                await _settle_policies(s, user_id)
                return Acceptance(accepted=False, duplicate_of=found)
            await s.execute(
                update(Document)
                .where(Document.id == document_id, Document.user_id == user_id)
                .values(status="uploaded", error=None, storage_key=storage_key)
            )
            await _audit(s, user_id, "document.upload", document_id, request_id, "document")
        return Acceptance(accepted=True)

    async def reject(self, user_id: uuid.UUID, document_id: uuid.UUID, reason: str) -> None:
        async with self._sessions.begin() as s:
            await s.execute(
                update(Document)
                .where(Document.id == document_id, Document.user_id == user_id, Document.status == AWAITING_UPLOAD)
                .values(status=FAILED, error=reason, upload_expires_at=None)
            )
            await _settle_policies(s, user_id)

    async def reopen(self, user_id: uuid.UUID, document_id: uuid.UUID) -> None:
        """Undo an accept whose ingestion event could not be queued, its audit entry included, so
        complete can be called again."""
        async with self._sessions.begin() as s:
            reopened = await s.scalar(
                update(Document)
                .where(Document.id == document_id, Document.user_id == user_id, Document.status == "uploaded")
                .values(status=AWAITING_UPLOAD)
                .returning(Document.id)
            )
            if reopened is not None:
                await s.execute(
                    delete(AuditLog).where(
                        AuditLog.actor_id == user_id,
                        AuditLog.action == "document.upload",
                        AuditLog.resource_id == str(document_id),
                    )
                )


def _field_value(raw: str | None) -> int | str | list[str] | None:
    if raw is None:
        return None
    value = json.loads(raw)
    return value if isinstance(value, int | str | list) else None


class SqlPolicyFields:
    """Summary-card fields (1.13). The table has no owner column: every query goes through the policy's
    owner, so another user's policy reads as not found."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def replace(
        self, user_id: uuid.UUID, policy_id: uuid.UUID, document_id: uuid.UUID, version: int, fields: list[SummaryField]
    ) -> bool:
        async with self._sessions.begin() as s:
            owned = await s.scalar(
                select(Policy.id).where(Policy.id == policy_id, Policy.user_id == user_id).with_for_update()
            )
            if owned is None:
                return False
            await s.execute(
                delete(PolicyField).where(PolicyField.policy_id == policy_id, PolicyField.version == version)
            )
            if fields:
                await s.execute(
                    insert(PolicyField),
                    [
                        {
                            "policy_id": policy_id,
                            "version": version,
                            "key": f.key,
                            "value": None if f.value is None else json.dumps(f.value),
                            "unit": f.unit,
                            "source_document_id": document_id if f.citation else None,
                            "page": f.citation.page if f.citation else None,
                            "section": f.citation.section if f.citation else None,
                            "clause_id": f.citation.clause_id if f.citation else None,
                            "quote": f.citation.quote if f.citation else None,
                            "confidence": f.confidence,
                        }
                        for f in fields
                    ],
                )
            named = {f.key: f for f in fields if isinstance(f.value, str) and not f.needs_review}
            values: dict[str, Any] = {"active_version": version}
            if "insurer" in named:
                values["insurer"] = named["insurer"].value
            if "plan_name" in named:
                values["plan_name"] = named["plan_name"].value
            await s.execute(update(Policy).where(Policy.id == policy_id, Policy.user_id == user_id).values(**values))
            return True

    async def current(self, user_id: uuid.UUID, policy_id: uuid.UUID) -> list[SummaryField] | None:
        async with self._sessions() as s:
            policy = (
                await s.execute(select(Policy.active_version).where(Policy.id == policy_id, Policy.user_id == user_id))
            ).one_or_none()
            if policy is None:
                return None
            if policy.active_version is None:
                return []
            rows = (
                await s.execute(
                    select(PolicyField).where(
                        PolicyField.policy_id == policy_id, PolicyField.version == policy.active_version
                    )
                )
            ).scalars()
            found = {row.key: row for row in rows}
        fields: list[SummaryField] = []
        for key in FIELD_KEYS:
            row = found.get(key)
            if row is None:
                continue
            value = _field_value(row.value)
            confidence = float(row.confidence or 0.0)
            citation = (
                None
                if row.page is None or row.quote is None
                else SummaryCitation(
                    document_id=row.source_document_id,
                    page=row.page,
                    section=row.section,
                    clause_id=row.clause_id,
                    quote=row.quote,
                )
            )
            fields.append(
                SummaryField(
                    key=key,
                    label=LABELS[key],
                    value=value,
                    unit=row.unit,
                    confidence=confidence,
                    needs_review=value is None or confidence < CONFIDENCE_THRESHOLD,
                    citation=citation,
                )
            )
        return fields


class SqlDocumentRetries:
    """Reopening failed documents for another reading (1.10). Scoped to the owner like every other
    document query."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def reopen_failed(self, user_id: uuid.UUID, document_id: uuid.UUID, *, limit: int) -> RetryTicket | None:
        """Mark a document whose ingestion failed 'uploaded' again, so it can be read again. Returns None
        for an id the user doesn't own, a ticket with no reason for one that isn't failed (nothing to do),
        and raises NotRetryable for an unsafe file or an upload that never completed. A failed policy
        holds a slot again, so the cap is checked first, and a file kept again meanwhile is a duplicate."""
        async with self._sessions.begin() as s:
            await _lock_owner(s, user_id)
            await _expire_abandoned(s, user_id)
            row = (
                await s.execute(
                    select(Document.policy_id, Document.status, Document.error, Document.error_reason, Document.sha256)
                    .where(Document.id == document_id, Document.user_id == user_id)
                    .with_for_update()
                )
            ).one_or_none()
            if row is None:
                return None
            if row.status != FAILED:
                return RetryTicket(policy_id=row.policy_id, document_id=document_id, error=None, reason=None)
            if row.error_reason is None or row.error_reason == "unsafe":
                raise NotRetryable(UNSAFE_NOT_RETRYABLE if row.error_reason == "unsafe" else UPLOAD_NOT_RETRYABLE)
            found = await _existing(s, user_id, row.sha256)
            if found is not None and found.document_id != document_id:
                raise DuplicateDocument.of(found.policy_id, found.document_id)
            policy_status = await s.scalar(
                select(Policy.status).where(Policy.id == row.policy_id, Policy.user_id == user_id).with_for_update()
            )
            if policy_status == FAILED:
                await _check_cap(s, user_id, limit)
            await s.execute(
                update(Document)
                .where(Document.id == document_id, Document.user_id == user_id)
                .values(status="uploaded", error=None, error_reason=None)
            )
            await _derive_policy_status(s, user_id, row.policy_id)
            return RetryTicket(
                policy_id=row.policy_id, document_id=document_id, error=row.error, reason=row.error_reason
            )

    async def restore_failure(self, user_id: uuid.UUID, ticket: RetryTicket) -> None:
        """Undo reopen_failed when the retry could not be queued."""
        async with self._sessions.begin() as s:
            policy_id = await s.scalar(
                update(Document)
                .where(Document.id == ticket.document_id, Document.user_id == user_id, Document.status == "uploaded")
                .values(status=FAILED, error=ticket.error, error_reason=ticket.reason)
                .returning(Document.policy_id)
            )
            if policy_id is not None:
                await _derive_policy_status(s, user_id, policy_id)


class SqlDocumentRepository:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def get_for_user(self, user_id: uuid.UUID, resource_id: uuid.UUID) -> OwnedDocument | None:
        columns = (
            Document.id,
            Document.user_id,
            Document.policy_id,
            Document.kind,
            Document.status,
            Document.created_at,
        )
        async with self._sessions() as s:
            row = (
                await s.execute(select(*columns).where(Document.id == resource_id, Document.user_id == user_id))
            ).one_or_none()
        return OwnedDocument.model_validate(row, from_attributes=True) if row else None

    async def stored(self, user_id: uuid.UUID, document_id: uuid.UUID) -> StoredDocument | None:
        """A ready document's stored file (the viewer, 1.18); None for anyone else's or one not ready."""
        query = select(Document.id, Document.storage_key, Document.filename, Document.pages).where(
            Document.id == document_id, Document.user_id == user_id, Document.status == "ready"
        )
        async with self._sessions() as s:
            row = (await s.execute(query)).one_or_none()
        if row is None or not row.storage_key:
            return None
        return StoredDocument(document_id=row.id, storage_key=row.storage_key, filename=row.filename, pages=row.pages)

    async def ready_versions(self, user_id: uuid.UUID, policy_id: uuid.UUID | None) -> list[tuple[uuid.UUID, int]]:
        """(document id, version) of the user's ready documents, in one policy or all: what answers may
        be drawn from."""
        query = select(Document.id, Document.version).where(Document.user_id == user_id, Document.status == "ready")
        if policy_id is not None:
            query = query.where(Document.policy_id == policy_id)
        async with self._sessions() as s:
            rows = (await s.execute(query)).all()
        return [(row.id, row.version) for row in rows]

    async def index_target(self, user_id: uuid.UUID, document_id: uuid.UUID) -> IndexTarget | None:
        columns = (
            Document.user_id,
            Document.policy_id,
            Document.id,
            Document.storage_key,
            Document.filename,
            Document.sha256,
            Document.status,
            Document.version,
        )
        async with self._sessions() as s:
            row = (
                await s.execute(select(*columns).where(Document.id == document_id, Document.user_id == user_id))
            ).one_or_none()
        # A document still waiting for its file (or turned down) is never indexed.
        if row is None or row.status == AWAITING_UPLOAD:
            return None
        return IndexTarget(
            user_id=row.user_id,
            policy_id=row.policy_id,
            document_id=row.id,
            storage_key=row.storage_key,
            filename=row.filename,
            sha256=row.sha256,
            status=row.status,
            version=row.version,
        )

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
        values: dict[str, Any] = {"status": status, "error": error, "error_reason": reason}
        if pages is not None and pages > 0:
            values["pages"] = pages
        async with self._sessions.begin() as s:
            policy_id = await s.scalar(
                update(Document)
                # Ingestion moves a document on only once its file was kept; it never revives an
                # upload still waiting for its file.
                .where(Document.id == document_id, Document.user_id == user_id, Document.status != AWAITING_UPLOAD)
                .values(**values)
                .returning(Document.policy_id)
            )
            if policy_id is not None:
                await _derive_policy_status(s, user_id, policy_id)


# What a document's status says when Retry can read it again: only a reading that failed, and not an
# unsafe file (reason "unsafe") or an upload that never finished (no reason).
_RETRYABLE_REASONS = ("parse_failed", "unreadable", "index_failed")


class SqlDocumentStatuses:
    """Documents as the library shows them (1.11), always through their owner."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def for_user(self, user_id: uuid.UUID, *, limit: int) -> list[DocumentStatusView]:
        # An upload whose link ran out is shown as the failure it becomes at the next cap check, so the
        # library never shows "uploading" for a file that can no longer arrive.
        expired = (Document.status == AWAITING_UPLOAD) & (Document.upload_expires_at <= func.now())
        query = (
            select(
                Document.id,
                Document.policy_id,
                Policy.name.label("policy_name"),
                Document.filename,
                Document.status,
                Document.error,
                Document.error_reason,
                Document.pages,
                Document.created_at,
                Document.updated_at,
                expired.label("expired"),
            )
            .join(Policy, (Policy.id == Document.policy_id) & (Policy.user_id == user_id))
            .where(Document.user_id == user_id)
            .order_by(Document.created_at.desc(), Document.id.desc())
            .limit(limit)
        )
        async with self._sessions() as s:
            rows = (await s.execute(query)).all()
        return [_status_view(row) for row in rows]


def _status_view(row: Any) -> DocumentStatusView:
    status = FAILED if row.expired else row.status
    error = LINK_EXPIRED_MESSAGE if row.expired else row.error if status == FAILED else None
    return DocumentStatusView(
        id=row.id,
        policy_id=row.policy_id,
        policy_name=row.policy_name,
        filename=row.filename,
        status=status,
        error=error,
        retryable=status == FAILED and not row.expired and row.error_reason in _RETRYABLE_REASONS,
        pages=row.pages,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


_CONVERSATION_VIEW = (
    Conversation.id,
    Conversation.policy_id,
    Conversation.title,
    Conversation.created_at,
    Conversation.updated_at,
)


async def _latest_verdicts(s: AsyncSession, conversation_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[str]]:
    """The verdicts of each conversation's latest answers (1.15 answers only), oldest first."""
    if not conversation_ids:
        return {}
    verdict = Message.answer_json["answer"]["verdict"].astext
    ranked = (
        select(
            Message.conversation_id,
            verdict.label("verdict"),
            Message.created_at,
            Message.id,
            func.row_number()
            .over(partition_by=Message.conversation_id, order_by=(Message.created_at.desc(), Message.id.desc()))
            .label("rank"),
        )
        .where(Message.conversation_id.in_(conversation_ids), Message.role == "assistant", verdict.is_not(None))
        .subquery()
    )
    rows = (
        await s.execute(
            select(ranked.c.conversation_id, ranked.c.verdict)
            .where(ranked.c.rank <= LISTED_VERDICTS)
            .order_by(ranked.c.created_at, ranked.c.id)
        )
    ).all()
    found: dict[uuid.UUID, list[str]] = {}
    for row in rows:
        found.setdefault(row.conversation_id, []).append(row.verdict)
    return found


def _history(row: Any) -> HistoryMessage:
    """A stored message as the history shows it: only the answer contract and what it replied to."""
    details: dict[str, Any] = row.answer_json or {}
    contract = details.get("answer")
    reply_to = details.get("reply_to")
    return HistoryMessage(
        id=row.id,
        role=row.role,
        content=row.content,
        answer=contract if isinstance(contract, dict) else None,
        reply_to=uuid.UUID(reply_to) if isinstance(reply_to, str) else None,
        created_at=row.created_at,
    )


async def _can_answer(
    s: AsyncSession, user_id: uuid.UUID, conversation_id: uuid.UUID, policy_ids: list[uuid.UUID]
) -> bool:
    """The conversation is still the user's and every policy the answer drew from still exists. An answer
    drawn from a policy deleted meanwhile is dropped: the share lock orders this with a delete, which
    locks the policy for update, so whichever runs second sees the other's result."""
    owned = await s.scalar(
        select(Conversation.id)
        .where(Conversation.id == conversation_id, Conversation.user_id == user_id)
        .with_for_update()
    )
    if owned is None:
        return False
    if policy_ids:
        live = (
            await s.scalars(
                select(Policy.id).where(Policy.id.in_(policy_ids), Policy.user_id == user_id).with_for_update(read=True)
            )
        ).all()
        if len(set(live)) < len(set(policy_ids)):
            return False
    return True


class SqlConversationRepository:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def get_for_user(self, user_id: uuid.UUID, resource_id: uuid.UUID) -> OwnedConversation | None:
        columns = (
            Conversation.id,
            Conversation.user_id,
            Conversation.policy_id,
            Conversation.title,
            Conversation.created_at,
        )
        async with self._sessions() as s:
            row = (
                await s.execute(select(*columns).where(Conversation.id == resource_id, Conversation.user_id == user_id))
            ).one_or_none()
        return OwnedConversation.model_validate(row, from_attributes=True) if row else None

    async def add_question(self, user_id: uuid.UUID, conversation_id: uuid.UUID | None, question: str) -> NewQuestion:
        started = conversation_id is None
        async with self._sessions.begin() as s:
            title = conversation_title(question)
            if conversation_id is None:
                conversation_id = (
                    await s.execute(
                        insert(Conversation).values(user_id=user_id, title=title).returning(Conversation.id)
                    )
                ).scalar_one()
            else:
                # Named after its first question; every question moves it up the recent list.
                owned = await s.scalar(
                    update(Conversation)
                    .where(Conversation.id == conversation_id, Conversation.user_id == user_id)
                    .values(title=func.coalesce(Conversation.title, title), updated_at=func.now())
                    .returning(Conversation.id)
                )
                if owned is None:
                    raise NotFound(CONVERSATION_NOT_FOUND)
            message_id = (
                await s.execute(
                    insert(Message)
                    .values(conversation_id=conversation_id, role="user", content=question)
                    .returning(Message.id)
                )
            ).scalar_one()
        return NewQuestion(conversation_id=conversation_id, message_id=message_id, started_conversation=started)

    async def remove_question(self, user_id: uuid.UUID, question: NewQuestion) -> None:
        async with self._sessions.begin() as s:
            owned = select(Conversation.id).where(
                Conversation.id == question.conversation_id, Conversation.user_id == user_id
            )
            if question.started_conversation:
                await s.execute(delete(Conversation).where(Conversation.id.in_(owned)))
            else:
                await s.execute(
                    delete(Message).where(Message.id == question.message_id, Message.conversation_id.in_(owned))
                )

    def _owned_message(self, user_id: uuid.UUID, message_id: uuid.UUID, role: str) -> Any:
        return (
            select(Message.id, Message.conversation_id, Message.content, Message.answer_json, Conversation.policy_id)
            .join(Conversation, Conversation.id == Message.conversation_id)
            .where(Message.id == message_id, Message.role == role, Conversation.user_id == user_id)
        )

    async def question(self, user_id: uuid.UUID, message_id: uuid.UUID) -> StoredQuestion | None:
        async with self._sessions() as s:
            row = (await s.execute(self._owned_message(user_id, message_id, "user"))).one_or_none()
        if row is None:
            return None
        return StoredQuestion(
            conversation_id=row.conversation_id, message_id=row.id, content=row.content, policy_id=row.policy_id
        )

    async def add_answer(self, user_id: uuid.UUID, question: StoredQuestion, answer: Answer) -> uuid.UUID | None:
        details = {
            "reply_to": str(question.message_id),
            "sources": answer.sources,
            "num_contexts": answer.num_contexts,
            "degraded": answer.degraded,
            "policy_ids": [str(p) for p in answer.policy_ids],
        }
        async with self._sessions.begin() as s:
            if not await _can_answer(s, user_id, question.conversation_id, answer.policy_ids):
                return None
            message_id: uuid.UUID = (
                await s.execute(
                    insert(Message)
                    .values(
                        conversation_id=question.conversation_id,
                        role="assistant",
                        content=answer.answer,
                        answer_json=details,
                    )
                    .returning(Message.id)
                )
            ).scalar_one()
        return message_id

    async def create(self, user_id: uuid.UUID, policy_id: uuid.UUID | None) -> OwnedConversation | None:
        """A new conversation, about one of the user's policies or all of them. None when the policy is
        not the user's."""
        async with self._sessions.begin() as s:
            if policy_id is not None:
                owned = await s.scalar(select(Policy.id).where(Policy.id == policy_id, Policy.user_id == user_id))
                if owned is None:
                    return None
            row = (
                await s.execute(
                    insert(Conversation)
                    .values(user_id=user_id, policy_id=policy_id)
                    .returning(
                        Conversation.id,
                        Conversation.user_id,
                        Conversation.policy_id,
                        Conversation.title,
                        Conversation.created_at,
                    )
                )
            ).one()
        return OwnedConversation.model_validate(row, from_attributes=True)

    async def earlier_questions(
        self, user_id: uuid.UUID, conversation_id: uuid.UUID, before: uuid.UUID, limit: int
    ) -> list[str]:
        """The user's questions in the conversation asked before message `before`, oldest first."""
        mine = select(Conversation.id).where(Conversation.id == conversation_id, Conversation.user_id == user_id)
        cutoff = select(Message.created_at).where(Message.id == before).scalar_subquery()
        query = (
            select(Message.content)
            .where(
                Message.conversation_id.in_(mine),
                Message.role == "user",
                Message.id != before,
                Message.created_at <= cutoff,
            )
            .order_by(Message.created_at.desc(), Message.id.desc())
            .limit(limit)
        )
        async with self._sessions() as s:
            found = list((await s.scalars(query)).all())
        return list(reversed(found))

    async def add_streamed_answer(
        self, user_id: uuid.UUID, question: NewQuestion, answer: StreamedAnswer
    ) -> uuid.UUID | None:
        """Store a streamed answer (1.15) after its question; None when the conversation, or a policy it
        drew from, is gone."""
        details = {
            "reply_to": str(question.message_id),
            **answer.details,
            "policy_ids": [str(p) for p in answer.policy_ids],
        }
        async with self._sessions.begin() as s:
            if not await _can_answer(s, user_id, question.conversation_id, answer.policy_ids):
                return None
            await s.execute(
                update(Conversation).where(Conversation.id == question.conversation_id).values(updated_at=func.now())
            )
            message_id: uuid.UUID = (
                await s.execute(
                    insert(Message)
                    .values(
                        conversation_id=question.conversation_id,
                        role="assistant",
                        content=answer.summary,
                        answer_json=details,
                        model=answer.model,
                        prompt_version=answer.prompt_version,
                        latency_ms=answer.latency_ms,
                    )
                    .returning(Message.id)
                )
            ).scalar_one()
        return message_id

    async def page(
        self, user_id: uuid.UUID, *, policy_id: uuid.UUID | None, after: PageKey | None, size: int
    ) -> list[ConversationSummary] | None:
        query = select(*_CONVERSATION_VIEW).where(Conversation.user_id == user_id)
        async with self._sessions() as s:
            if policy_id is not None:
                owned = await s.scalar(select(Policy.id).where(Policy.id == policy_id, Policy.user_id == user_id))
                if owned is None:
                    return None
                query = query.where(Conversation.policy_id == policy_id)
            if after is not None:
                query = query.where(
                    tuple_(Conversation.created_at, Conversation.id) < tuple_(after.created_at, after.id)
                )
            query = query.order_by(Conversation.created_at.desc(), Conversation.id.desc()).limit(size)
            rows = (await s.execute(query)).all()
            verdicts = await _latest_verdicts(s, [row.id for row in rows])
        return [ConversationSummary(**row._asdict(), verdicts=verdicts.get(row.id, [])) for row in rows]

    async def summary(self, user_id: uuid.UUID, conversation_id: uuid.UUID) -> ConversationSummary | None:
        async with self._sessions() as s:
            row = (
                await s.execute(
                    select(*_CONVERSATION_VIEW).where(
                        Conversation.id == conversation_id, Conversation.user_id == user_id
                    )
                )
            ).one_or_none()
            if row is None:
                return None
            verdicts = await _latest_verdicts(s, [row.id])
        return ConversationSummary(**row._asdict(), verdicts=verdicts.get(row.id, []))

    async def messages(
        self, user_id: uuid.UUID, conversation_id: uuid.UUID, *, after: PageKey | None, size: int
    ) -> list[HistoryMessage] | None:
        async with self._sessions() as s:
            owned = await s.scalar(
                select(Conversation.id).where(Conversation.id == conversation_id, Conversation.user_id == user_id)
            )
            if owned is None:
                return None
            query = select(Message.id, Message.role, Message.content, Message.answer_json, Message.created_at).where(
                Message.conversation_id == owned
            )
            if after is not None:
                query = query.where(tuple_(Message.created_at, Message.id) > tuple_(after.created_at, after.id))
            query = query.order_by(Message.created_at, Message.id).limit(size)
            rows = (await s.execute(query)).all()
        return [_history(row) for row in rows]

    async def answer(self, user_id: uuid.UUID, message_id: uuid.UUID) -> Answer | None:
        async with self._sessions() as s:
            row = (await s.execute(self._owned_message(user_id, message_id, "assistant"))).one_or_none()
        if row is None:
            return None
        details = row.answer_json or {}
        return Answer(
            answer=row.content,
            sources=list(details.get("sources") or []),
            num_contexts=int(details.get("num_contexts") or 0),
            degraded=bool(details.get("degraded")),
            policy_ids=[uuid.UUID(p) for p in details.get("policy_ids") or []],
        )
