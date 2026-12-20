"""PDF chunking and OpenAI embeddings. Configuration is passed in; nothing is read from the environment."""

from llama_index.core.node_parser import SentenceSplitter
from llama_index.readers.file import PDFReader
from openai import OpenAI

EMBED_BATCH_SIZE = 100


class PdfChunker:
    def __init__(self, chunk_size: int = 1000, chunk_overlap: int = 200) -> None:
        self._splitter = SentenceSplitter(chunk_size=chunk_size, chunk_overlap=chunk_overlap)

    def chunk(self, path: str) -> list[str]:
        docs = PDFReader().load_data(file=path)
        chunks: list[str] = []
        for doc in docs:
            text = doc.text
            if text and text.strip():
                chunks.extend(self._splitter.split_text(text))
        return chunks


class OpenAIEmbedder:
    def __init__(self, model: str, api_key: str | None) -> None:
        self._model = model
        self._api_key = api_key
        self._client: OpenAI | None = None

    def _openai(self) -> OpenAI:
        if self._client is None:
            self._client = OpenAI(api_key=self._api_key, timeout=30.0, max_retries=3)
        return self._client

    def embed(self, texts: list[str]) -> list[list[float]]:
        client = self._openai()
        vectors: list[list[float]] = []
        for start in range(0, len(texts), EMBED_BATCH_SIZE):
            res = client.embeddings.create(model=self._model, input=texts[start : start + EMBED_BATCH_SIZE])
            vectors.extend(item.embedding for item in res.data)
        return vectors
