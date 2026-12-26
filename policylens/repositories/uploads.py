"""Uploaded files on local disk (an object store replaces this in a later feature)."""

import re
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

from policylens.domain.errors import PayloadTooLarge

# Storage keys are the names save() gives files; nothing else (no path) is ever accepted.
_KEY = re.compile(r"^[0-9a-f]{32}\.pdf$")


def human_size(size: int) -> str:
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):g} MB"
    if size >= 1024:
        return f"{size / 1024:g} KB"
    return f"{size} bytes"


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
                        raise PayloadTooLarge(f"File is larger than {human_size(max_bytes)}")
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

    def path_for(self, storage_key: str) -> Path:
        if not _KEY.match(storage_key):
            raise ValueError("not a storage key")
        return self._root / storage_key

    def delete_key(self, storage_key: str) -> None:
        self.path_for(storage_key).unlink(missing_ok=True)
