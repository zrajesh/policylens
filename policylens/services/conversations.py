"""Listing conversations and reading their history (feature 1.16). Every read goes through the owner:
another session's conversation, or a filter by another session's policy, is the same 404 as an unknown
id. Pages are keyset on (created_at, id) with the policies API's opaque cursor (ADR 0007)."""

import uuid

from policylens.domain.errors import NotFound
from policylens.domain.models import (
    AnonymousSession,
    ConversationPage,
    ConversationSummary,
    MessagePage,
    PageKey,
)
from policylens.domain.ports import ConversationHistory
from policylens.repositories.resources import CONVERSATION_NOT_FOUND
from policylens.services.policies import POLICY_NOT_FOUND, decode_cursor, encode_cursor

CONVERSATIONS_DEFAULT = 20
MESSAGES_DEFAULT = 50


class ConversationService:
    def __init__(self, conversations: ConversationHistory) -> None:
        self._conversations = conversations

    async def list(
        self, session: AnonymousSession, policy_id: uuid.UUID | None, cursor: str | None, size: int
    ) -> ConversationPage:
        after = decode_cursor(cursor) if cursor else None
        # One extra row tells whether another page follows.
        rows = await self._conversations.page(session.user_id, policy_id=policy_id, after=after, size=size + 1)
        if rows is None:
            raise NotFound(POLICY_NOT_FOUND)
        items, more = rows[:size], len(rows) > size
        last = items[-1] if items else None
        next_cursor = encode_cursor(PageKey(created_at=last.created_at, id=last.id)) if more and last else None
        return ConversationPage(items=items, next_cursor=next_cursor)

    async def get(self, session: AnonymousSession, conversation_id: uuid.UUID) -> ConversationSummary:
        found = await self._conversations.summary(session.user_id, conversation_id)
        if found is None:
            raise NotFound(CONVERSATION_NOT_FOUND)
        return found

    async def history(
        self, session: AnonymousSession, conversation_id: uuid.UUID, cursor: str | None, size: int
    ) -> MessagePage:
        after = decode_cursor(cursor) if cursor else None
        rows = await self._conversations.messages(session.user_id, conversation_id, after=after, size=size + 1)
        if rows is None:
            raise NotFound(CONVERSATION_NOT_FOUND)
        items, more = rows[:size], len(rows) > size
        last = items[-1] if items else None
        next_cursor = encode_cursor(PageKey(created_at=last.created_at, id=last.id)) if more and last else None
        return MessagePage(items=items, next_cursor=next_cursor)
