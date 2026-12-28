"""In-memory fakes for the service ports. Synthetic data only."""

import uuid
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from policylens.domain.errors import (
    DUPLICATE_MESSAGE,
    DuplicateDocument,
    NotFound,
    PayloadTooLarge,
    Unauthenticated,
    UpstreamUnavailable,
)
from policylens.domain.models import (
    Acceptance,
    AnonymousSession,
    Answer,
    ExistingDocument,
    IndexTarget,
    NewQuestion,
    ParsedDocument,
    PendingUpload,
    RunState,
    ScanResult,
    StoredQuestion,
    SummaryField,
)
from policylens.domain.policy import RetryPolicy

USER_A = uuid.UUID("00000000-0000-4000-8000-0000000000a1")
USER_B = uuid.UUID("00000000-0000-4000-8000-0000000000b2")


def anon_session(user_id: uuid.UUID = USER_A) -> AnonymousSession:
    now = datetime.now(UTC)
    return AnonymousSession(id=uuid.uuid4(), user_id=user_id, created_at=now, expires_at=now + timedelta(days=7))


class FakeQueue:
    """Records sent events; a run is visible only to the user named in its event."""

    def __init__(self, fail: bool = False) -> None:
        self.sent: list[tuple[str, dict[str, Any]]] = []
        self.fail = fail
        self.state = RunState(status="Pending")
        self.lookups: list[tuple[str, uuid.UUID]] = []

    async def send(self, name: str, data: dict[str, Any]) -> str:
        if self.fail:
            raise UpstreamUnavailable("Could not reach the job queue")
        self.sent.append((name, data))
        return "01JABCDEFGHJKMNPQRSTVWXYZ0"

    async def run_state(self, event_id: str, *, user_id: uuid.UUID) -> RunState:
        self.lookups.append((event_id, user_id))
        if self.fail:
            raise UpstreamUnavailable("Could not reach the job queue")
        if not any(data.get("user_id") == str(user_id) for _, data in self.sent):
            raise NotFound("We couldn't find that run.")
        return self.state


async def stream(*parts: bytes) -> AsyncIterator[bytes]:
    for part in parts:
        yield part


class FakeProvider:
    """What every provider adapter exposes besides its calls."""

    provider = "fake"
    request_path = True
    policy = RetryPolicy()


class FakeParser(FakeProvider):
    """Returns `pages` for any file, or raises `error`."""

    request_path = False

    def __init__(self, pages: list[str] | None = None, error: Exception | None = None) -> None:
        self.pages = pages if pages is not None else []
        self.error = error
        self.calls = 0

    async def parse(self, content: bytes, filename: str) -> ParsedDocument:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return ParsedDocument(pages=list(self.pages))


class FakeScanner(FakeProvider):
    request_path = False

    def __init__(self, clean: bool = True, error: Exception | None = None) -> None:
        self.clean = clean
        self.error = error

    async def scan(self, content: bytes, filename: str) -> ScanResult:
        if self.error is not None:
            raise self.error
        return ScanResult(clean=self.clean, signature=None if self.clean else "EICAR-Test-File")


class FakeEmbedder(FakeProvider):
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    async def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(texts)
        return [[float(len(t)), 1.0] for t in texts]


class FakeStore:
    """Returns `results` for any search, and records the owner filter every search used."""

    def __init__(self, results: list[dict[str, Any]] | None = None) -> None:
        self.upserts: list[tuple[list[str], list[list[float]], list[dict[str, Any]]]] = []
        self.results = results or []
        self.searches: list[tuple[list[float], int]] = []
        self.filters: list[tuple[uuid.UUID, uuid.UUID | None]] = []
        self.deleted_for: list[uuid.UUID] = []
        self.deleted_documents: list[tuple[uuid.UUID, uuid.UUID]] = []

    async def upsert(self, ids: list[str], vectors: list[list[float]], payloads: list[dict[str, Any]]) -> None:
        self.upserts.append((ids, vectors, payloads))

    async def search(
        self,
        vector: list[float],
        top_k: int,
        *,
        user_id: uuid.UUID,
        policy_id: uuid.UUID | None = None,
        documents: list[tuple[uuid.UUID, int]] | None = None,
    ) -> list[dict[str, Any]]:
        self.searches.append((vector, top_k))
        self.filters.append((user_id, policy_id))
        return self.results[:top_k]

    async def delete_for_user(self, user_id: uuid.UUID) -> None:
        self.deleted_for.append(user_id)

    async def delete_for_document(self, user_id: uuid.UUID, document_id: uuid.UUID) -> None:
        self.deleted_documents.append((user_id, document_id))


class OwnedMemoryStore:
    """Keeps points in memory and filters searches by owner, like the Qdrant store."""

    def __init__(self) -> None:
        self.points: dict[str, tuple[list[float], dict[str, Any]]] = {}
        self.filters: list[tuple[uuid.UUID, uuid.UUID | None]] = []

    async def upsert(self, ids: list[str], vectors: list[list[float]], payloads: list[dict[str, Any]]) -> None:
        for i, v, p in zip(ids, vectors, payloads, strict=True):
            self.points[i] = (v, p)

    async def search(
        self,
        vector: list[float],
        top_k: int,
        *,
        user_id: uuid.UUID,
        policy_id: uuid.UUID | None = None,
        documents: list[tuple[uuid.UUID, int]] | None = None,
    ) -> list[dict[str, Any]]:
        self.filters.append((user_id, policy_id))

        def score(v: list[float]) -> float:
            return sum(a * b for a, b in zip(vector, v, strict=False))

        mine = [
            (score(v), p)
            for v, p in self.points.values()
            if p.get("user_id") == str(user_id)
            and (policy_id is None or p.get("policy_id") == str(policy_id))
            and (documents is None or (p.get("document_id"), p.get("version")) in {(str(d), v) for d, v in documents})
        ]
        return [p for _, p in sorted(mine, key=lambda sp: -sp[0])[:top_k]]

    async def delete_for_user(self, user_id: uuid.UUID) -> None:
        self.points = {i: vp for i, vp in self.points.items() if vp[1].get("user_id") != str(user_id)}

    async def delete_for_document(self, user_id: uuid.UUID, document_id: uuid.UUID) -> None:
        self.points = {
            i: vp
            for i, vp in self.points.items()
            if not (vp[1].get("user_id") == str(user_id) and vp[1].get("document_id") == str(document_id))
        }


class FakeDocumentUploads:
    """Declared documents in memory, scoped by owner. A kept file's sha256 can't be kept again."""

    def __init__(
        self, policies: Sequence[tuple[uuid.UUID, uuid.UUID]] = (), known_users: Sequence[uuid.UUID] = (USER_A, USER_B)
    ) -> None:
        # policy id -> owner
        self.policies = {policy_id: owner for owner, policy_id in policies}
        self.known_users = set(known_users)
        self.rows: dict[uuid.UUID, dict[str, Any]] = {}
        self.audit: list[tuple[str, uuid.UUID, str | None]] = []

    def kept(self, user_id: uuid.UUID, sha256: str, excluding: uuid.UUID | None = None) -> ExistingDocument | None:
        for document_id, row in self.rows.items():
            if (
                row["user_id"] == user_id
                and row["sha256"] == sha256
                and row["status"] not in ("failed", "awaiting_upload")
                and document_id != excluding
            ):
                return ExistingDocument(policy_id=row["policy_id"], document_id=document_id)
        return None

    async def existing(self, user_id: uuid.UUID, sha256: str) -> ExistingDocument | None:
        return self.kept(user_id, sha256)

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
        if user_id not in self.known_users:
            raise Unauthenticated()
        if self.policies.get(policy_id) != user_id:
            return None
        if (found := self.kept(user_id, sha256)) is not None:
            raise DuplicateDocument.of(found.policy_id, found.document_id)
        document_id = uuid.uuid4()
        self.rows[document_id] = {
            "user_id": user_id,
            "policy_id": policy_id,
            "storage_key": storage_key,
            "filename": filename,
            "sha256": sha256,
            "size_bytes": size_bytes,
            "upload_expires_at": expires_at,
            "status": "awaiting_upload",
            "error": None,
        }
        self.audit.append(("document.create", document_id, request_id))
        return document_id

    async def pending(self, user_id: uuid.UUID, document_id: uuid.UUID) -> PendingUpload | None:
        row = self.rows.get(document_id)
        if row is None or row["user_id"] != user_id:
            return None
        return PendingUpload(
            document_id=document_id, **{k: v for k, v in row.items() if k in PendingUpload.model_fields}
        )

    async def accept(
        self, user_id: uuid.UUID, document_id: uuid.UUID, *, storage_key: str, request_id: str | None
    ) -> Acceptance:
        row = self.rows.get(document_id)
        if row is None or row["user_id"] != user_id or row["status"] != "awaiting_upload":
            return Acceptance(accepted=False)
        if (found := self.kept(user_id, row["sha256"], excluding=document_id)) is not None:
            row["status"], row["error"] = "failed", DUPLICATE_MESSAGE
            return Acceptance(accepted=False, duplicate_of=found)
        row["status"], row["storage_key"] = "uploaded", storage_key
        self.audit.append(("document.upload", document_id, request_id))
        return Acceptance(accepted=True)

    async def reject(self, user_id: uuid.UUID, document_id: uuid.UUID, reason: str) -> None:
        row = self.rows.get(document_id)
        if row is not None and row["user_id"] == user_id and row["status"] == "awaiting_upload":
            row["status"], row["error"] = "failed", reason

    async def reopen(self, user_id: uuid.UUID, document_id: uuid.UUID) -> None:
        row = self.rows.get(document_id)
        if row is not None and row["user_id"] == user_id and row["status"] == "uploaded":
            row["status"] = "awaiting_upload"
            self.audit = [a for a in self.audit if a[:2] != ("document.upload", document_id)]


class FakeDocuments:
    """Document rows for the indexing job: targets by (owner, id) and the statuses they went through."""

    def __init__(self) -> None:
        self.targets: dict[tuple[uuid.UUID, uuid.UUID], IndexTarget] = {}
        self.statuses: list[tuple[uuid.UUID, str, str | None]] = []
        self.reasons: list[str | None] = []
        self.pages: dict[uuid.UUID, int] = {}
        self.vanish_after_first_read = False
        self._reads = 0

    def add(
        self, user_id: uuid.UUID, storage_key: str = "a" * 32 + ".pdf", filename: str | None = "p.pdf"
    ) -> IndexTarget:
        target = IndexTarget(
            user_id=user_id,
            policy_id=uuid.uuid4(),
            document_id=uuid.uuid4(),
            storage_key=storage_key,
            filename=filename,
        )
        self.targets[(user_id, target.document_id)] = target
        return target

    async def index_target(self, user_id: uuid.UUID, document_id: uuid.UUID) -> IndexTarget | None:
        self._reads += 1
        if self.vanish_after_first_read and self._reads > 1:
            return None
        return self.targets.get((user_id, document_id))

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
        key = (user_id, document_id)
        if key in self.targets:
            self.statuses.append((document_id, status, error))
            self.reasons.append(reason)
            if pages is not None:
                self.pages[document_id] = pages
            self.targets[key] = self.targets[key].model_copy(update={"status": status})


class FakeConversations:
    """Questions and answers in memory, owned by a user."""

    def __init__(self) -> None:
        self.questions: dict[uuid.UUID, tuple[uuid.UUID, StoredQuestion]] = {}
        self.answers: dict[uuid.UUID, tuple[uuid.UUID, Answer]] = {}
        self.removed: list[uuid.UUID] = []

    async def add_question(self, user_id: uuid.UUID, conversation_id: uuid.UUID | None, question: str) -> NewQuestion:
        stored = StoredQuestion(
            conversation_id=conversation_id or uuid.uuid4(), message_id=uuid.uuid4(), content=question, policy_id=None
        )
        self.questions[stored.message_id] = (user_id, stored)
        return NewQuestion(
            conversation_id=stored.conversation_id,
            message_id=stored.message_id,
            started_conversation=conversation_id is None,
        )

    async def remove_question(self, user_id: uuid.UUID, question: NewQuestion) -> None:
        self.removed.append(question.message_id)
        self.questions.pop(question.message_id, None)

    async def question(self, user_id: uuid.UUID, message_id: uuid.UUID) -> StoredQuestion | None:
        owner, stored = self.questions.get(message_id, (None, None))
        return stored if owner == user_id else None

    async def add_answer(self, user_id: uuid.UUID, question: StoredQuestion, answer: Answer) -> uuid.UUID | None:
        message_id = uuid.uuid4()
        self.answers[message_id] = (user_id, answer)
        return message_id

    async def answer(self, user_id: uuid.UUID, message_id: uuid.UUID) -> Answer | None:
        owner, answer = self.answers.get(message_id, (None, None))
        return answer if owner == user_id else None


def files_in(path: Path) -> list[Path]:
    return sorted(path.iterdir()) if path.exists() else []


class FakeLLM(FakeProvider):
    def __init__(self, reply: str = "Fake answer") -> None:
        self.reply = reply
        self.calls: list[list[dict[str, str]]] = []

    async def complete(self, messages: list[dict[str, str]], max_tokens: int = 1024, temperature: float = 0.2) -> str:
        self.calls.append(messages)
        return self.reply

    async def stream(
        self, messages: list[dict[str, str]], max_tokens: int = 1024, temperature: float = 0.2
    ) -> AsyncIterator[str]:
        yield self.reply


class FakeSessionStore:
    """Sessions in memory. `calls` records the order of purge steps; `fail_on` makes one step fail."""

    def __init__(self) -> None:
        self.sessions: dict[str, AnonymousSession] = {}
        self.users: dict[uuid.UUID, datetime] = {}
        self.policies: dict[uuid.UUID, int] = {}
        self.keys: dict[uuid.UUID, list[str]] = {}
        self.calls: list[str] = []
        self.created_hashes: list[str] = []
        self.touched: list[tuple[uuid.UUID, datetime]] = []

    async def create(self, token_hash: str, expires_at: datetime) -> AnonymousSession:
        now = expires_at - timedelta(days=7)
        session = AnonymousSession(id=uuid.uuid4(), user_id=uuid.uuid4(), created_at=now, expires_at=expires_at)
        self.sessions[token_hash] = session
        self.users[session.user_id] = now
        self.created_hashes.append(token_hash)
        return session

    async def find_live(self, token_hash: str, now: datetime) -> AnonymousSession | None:
        found = self.sessions.get(token_hash)
        return found if found and found.expires_at > now and found.user_id in self.users else None

    async def touch(self, session_id: uuid.UUID, now: datetime) -> None:
        self.touched.append((session_id, now))

    async def policy_count(self, user_id: uuid.UUID) -> int:
        return self.policies.get(user_id, 0)

    async def user_exists(self, user_id: uuid.UUID) -> bool:
        return user_id in self.users

    async def session_ids(self, user_id: uuid.UUID) -> list[uuid.UUID]:
        self.calls.append("session_ids")
        return [s.id for s in self.sessions.values() if s.user_id == user_id]

    async def storage_keys(self, user_id: uuid.UUID) -> list[str]:
        self.calls.append("storage_keys")
        return list(self.keys.get(user_id, []))

    async def stale_users(self, created_before: datetime, now: datetime, limit: int) -> list[uuid.UUID]:
        expired = {s.user_id for s in self.sessions.values() if s.expires_at <= now}
        stale = [u for u, created in self.users.items() if created < created_before or u in expired]
        return sorted(stale, key=lambda u: self.users[u])[:limit]

    async def delete_user(self, user_id: uuid.UUID) -> None:
        self.calls.append("delete_user")
        self.users.pop(user_id, None)
        self.keys.pop(user_id, None)
        self.sessions = {h: s for h, s in self.sessions.items() if s.user_id != user_id}


class FakeStorage(FakeProvider):
    """Object storage in memory. `fail` makes every delete raise, as an unreachable store would."""

    request_path = False

    def __init__(self, fail: bool = False) -> None:
        self.objects: dict[str, bytes] = {}
        self.deleted: list[str] = []
        self.fail = fail

    async def put(self, key: str, content: bytes, content_type: str) -> None:
        self.objects[key] = content

    async def get(self, key: str, max_bytes: int | None = None) -> bytes:
        if key not in self.objects:
            raise NotFound("Object not found")
        if max_bytes is not None and len(self.objects[key]) > max_bytes:
            raise PayloadTooLarge("Object is larger than allowed", len(self.objects[key]))
        return self.objects[key]

    async def delete(self, key: str) -> None:
        if self.fail:
            raise UpstreamUnavailable("storage unavailable")
        self.objects.pop(key, None)
        self.deleted.append(key)

    async def delete_prefix(self, prefix: str) -> None:
        if self.fail:
            raise UpstreamUnavailable("storage unavailable")
        for key in [k for k in self.objects if k.startswith(prefix)]:
            await self.delete(key)

    def presign_put(self, key: str, content_type: str, expires_s: int) -> str:
        return f"https://storage.test/{key}?method=PUT&expires_s={expires_s}"

    def presign_get(self, key: str, expires_s: int) -> str:
        return f"https://storage.test/{key}?method=GET&expires_s={expires_s}"


class FakeVectors(FakeStore):
    def __init__(self, fail: bool = False) -> None:
        super().__init__()
        self.fail = fail

    async def delete_for_user(self, user_id: uuid.UUID) -> None:
        if self.fail:
            raise UpstreamUnavailable("vector store down")
        await super().delete_for_user(user_id)


class FakeCache:
    def __init__(self) -> None:
        self.forgotten: list[uuid.UUID] = []

    async def forget(self, session_ids: Sequence[uuid.UUID]) -> None:
        self.forgotten.extend(session_ids)


class FakePolicyFields:
    """Summary fields in memory, by (owner, policy)."""

    def __init__(self) -> None:
        self.saved: dict[tuple[uuid.UUID, uuid.UUID], list[SummaryField]] = {}

    async def replace(
        self, user_id: uuid.UUID, policy_id: uuid.UUID, document_id: uuid.UUID, version: int, fields: list[SummaryField]
    ) -> bool:
        self.saved[(user_id, policy_id)] = list(fields)
        return True

    async def current(self, user_id: uuid.UUID, policy_id: uuid.UUID) -> list[SummaryField] | None:
        return self.saved.get((user_id, policy_id))


def answer_prompt_only(llm: Any, fake: Any) -> Any:
    """`llm.stream` with only the answer and rewrite prompts going to `fake` (a misbehaving model): the
    safety classifier's prompts (1.19) still reach the simulator, which applies the rules, so a test of
    the rules is not passed by the classifier failing closed."""
    original = llm.stream

    def stream(messages: Any, *args: Any, **kwargs: Any) -> Any:
        if str(messages[0].get("content", "")).startswith("TASK: safety-"):
            return original(messages, *args, **kwargs)
        return fake(messages, *args, **kwargs)

    return stream
