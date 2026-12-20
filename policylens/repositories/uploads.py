"""Uploaded files on local disk (an object store replaces this in a later feature)."""

import uuid
from collections.abc import AsyncIterator
from pathlib import Path

from policylens.domain.errors import PayloadTooLarge


class LocalUploadStore:
    def __init__(self, root: Path) -> None:
        self._root = root

    async def save(self, chunks: AsyncIterator[bytes], max_bytes: int) -> Path:
        self._root.mkdir(parents=True, exist_ok=True)
        dest = self._root / f"{uuid.uuid4().hex}.pdf"
        size = 0
        try:
            with dest.open("wb") as out:
                async for chunk in chunks:
                    size += len(chunk)
                    if size > max_bytes:
                        raise PayloadTooLarge(f"File is larger than {max_bytes // (1024 * 1024)} MB")
                    out.write(chunk)
        except BaseException:
            dest.unlink(missing_ok=True)
            raise
        return dest

    def read_head(self, path: Path, size: int) -> bytes:
        with path.open("rb") as f:
            return f.read(size)

    def delete(self, path: Path) -> None:
        path.unlink(missing_ok=True)
