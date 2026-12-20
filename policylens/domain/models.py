"""Domain values shared by services and workflows. No framework or infrastructure imports."""

from pydantic import BaseModel


class ChunkedDocument(BaseModel):
    chunks: list[str]
    source_id: str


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
