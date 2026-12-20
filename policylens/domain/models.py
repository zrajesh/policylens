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


class RunState(BaseModel):
    status: str
    output: object = None
