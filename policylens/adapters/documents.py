"""Turn a stored PDF into text chunks: the Parser adapter reads it, a sentence splitter cuts it."""

from llama_index.core.node_parser import SentenceSplitter

from policylens.domain.ports import Parser


class ParsedChunker:
    def __init__(self, parser: Parser, chunk_size: int = 1000, chunk_overlap: int = 200) -> None:
        self._parser = parser
        self._splitter = SentenceSplitter(chunk_size=chunk_size, chunk_overlap=chunk_overlap)

    async def chunk(self, content: bytes, filename: str) -> list[str]:
        parsed = await self._parser.parse(content, filename)
        chunks: list[str] = []
        for page in parsed.pages:
            if page.strip():
                chunks.extend(self._splitter.split_text(page))
        return chunks
