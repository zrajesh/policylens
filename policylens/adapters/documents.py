import os

from dotenv import load_dotenv
from llama_index.core.node_parser import SentenceSplitter
from llama_index.readers.file import PDFReader
from openai import OpenAI

load_dotenv()

EMBED_MODEL = os.getenv("EMBED_MODEL", "text-embedding-3-small")
EMBED_DIM = int(os.getenv("EMBED_DIM", "1536"))
EMBED_BATCH_SIZE = 100

_client: OpenAI | None = None
_splitter = SentenceSplitter(chunk_size=1000, chunk_overlap=200)


def load_and_chunk_pdf(path: str) -> list[str]:
    docs = PDFReader().load_data(file=path)
    texts = [d.text for d in docs if d.text and d.text.strip()]
    chunks = []
    for text in texts:
        chunks.extend(_splitter.split_text(text))
    return chunks


def _openai() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI(timeout=30.0, max_retries=3)
    return _client


def embed_texts(texts: list[str]) -> list[list[float]]:
    client = _openai()
    vectors: list[list[float]] = []
    for start in range(0, len(texts), EMBED_BATCH_SIZE):
        batch = texts[start : start + EMBED_BATCH_SIZE]
        res = client.embeddings.create(model=EMBED_MODEL, input=batch)
        vectors.extend(item.embedding for item in res.data)
    return vectors
