"""The processing status stream (1.11), with a fake list and a fake clock: what is sent, and when it stops."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from policylens.domain.models import AnonymousSession, DocumentStatusView
from policylens.services.statuses import LIST_LIMIT, DocumentStatusService, Heartbeat, Snapshot

NOW = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)


def session(user_id: uuid.UUID | None = None) -> AnonymousSession:
    return AnonymousSession(
        id=uuid.uuid4(), user_id=user_id or uuid.uuid4(), created_at=NOW, expires_at=NOW + timedelta(days=7)
    )


def view(status: str, **kwargs: Any) -> DocumentStatusView:
    values: dict[str, Any] = {
        "id": uuid.UUID(int=1),
        "policy_id": uuid.UUID(int=2),
        "policy_name": "Synthetic",
        "filename": "p.pdf",
        "status": status,
        "error": None,
        "retryable": False,
        "pages": None,
        "created_at": NOW,
        "updated_at": NOW,
    }
    return DocumentStatusView(**(values | kwargs))


class FakeStatuses:
    """Returns the next list on each call (the last one repeats) and records who asked."""

    def __init__(self, *lists: list[DocumentStatusView]) -> None:
        self.lists = list(lists)
        self.calls: list[tuple[uuid.UUID, int]] = []

    async def for_user(self, user_id: uuid.UUID, *, limit: int) -> list[DocumentStatusView]:
        self.calls.append((user_id, limit))
        return self.lists.pop(0) if len(self.lists) > 1 else self.lists[0]


class Clock:
    """Each poll's sleep moves this clock on by the poll interval."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture()
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    fake = Clock()

    async def sleep(seconds: float) -> None:
        fake.now += seconds

    monkeypatch.setattr("policylens.services.statuses.asyncio.sleep", sleep)
    return fake


async def always() -> bool:
    return True


async def collect(service: DocumentStatusService, who: AnonymousSession, live: Any = always) -> list[Any]:
    return [item async for item in service.stream(who, live)]


async def test_list_reads_only_the_sessions_own_documents() -> None:
    fake = FakeStatuses([view("ready")])
    who = session()
    listed = await DocumentStatusService(fake, poll_s=1, max_s=10).list(who)
    assert [d.status for d in listed.items] == ["ready"]
    assert fake.calls == [(who.user_id, LIST_LIMIT)]


async def test_the_stream_sends_the_list_at_once_and_then_only_changes(clock: Clock) -> None:
    fake = FakeStatuses(
        [], [view("uploaded")], [view("uploaded")], [view("parsing")], [view("parsing")], [view("ready")]
    )
    who = session()
    items = await collect(DocumentStatusService(fake, poll_s=1, max_s=6, clock=clock), who)
    snaps = [[d.status for d in item.documents.items] for item in items if isinstance(item, Snapshot)]
    assert snaps == [[], ["uploaded"], ["parsing"], ["ready"]]
    assert {user for user, _ in fake.calls} == {who.user_id}


async def test_a_change_to_anything_shown_is_sent(clock: Clock) -> None:
    fake = FakeStatuses(
        [view("failed", error="Could not read", retryable=True)],
        [view("failed", error="Could not read", retryable=True, policy_name="Renamed")],
    )
    items = await collect(DocumentStatusService(fake, poll_s=1, max_s=2, clock=clock), session())
    names = [item.documents.items[0].policy_name for item in items if isinstance(item, Snapshot)]
    assert names == ["Synthetic", "Renamed"]


async def test_a_quiet_stream_sends_a_heartbeat_every_15_seconds(clock: Clock) -> None:
    fake = FakeStatuses([view("ready")])
    items = await collect(DocumentStatusService(fake, poll_s=1, max_s=40, clock=clock), session())
    assert isinstance(items[0], Snapshot)
    assert [type(item) for item in items[1:]] == [Heartbeat, Heartbeat]


async def test_the_stream_ends_after_its_lifetime(clock: Clock) -> None:
    fake = FakeStatuses([view("ready")])
    await collect(DocumentStatusService(fake, poll_s=1, max_s=5, clock=clock), session())
    assert len(fake.calls) == 6
    assert clock.now == 5


async def test_the_stream_ends_as_soon_as_the_session_is_gone(clock: Clock) -> None:
    fake = FakeStatuses([view("parsing")])
    checks = 0

    async def live() -> bool:
        nonlocal checks
        checks += 1
        return checks <= 2

    items = await collect(DocumentStatusService(fake, poll_s=1, max_s=100, clock=clock), session(), live)
    assert len(items) == 1
    assert len(fake.calls) == 2, "nothing is read once the session has ended"


async def test_a_stream_for_an_ended_session_sends_nothing(clock: Clock) -> None:
    fake = FakeStatuses([view("ready")])

    async def ended() -> bool:
        return False

    assert await collect(DocumentStatusService(fake, poll_s=1, max_s=100, clock=clock), session(), ended) == []
    assert fake.calls == []
