"""Request and response bodies of the HTTP API."""

import uuid
from datetime import datetime
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictStr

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
