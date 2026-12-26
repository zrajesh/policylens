"""Text embeddings: the OpenAI embeddings API, and a deterministic hashing simulator."""

import hashlib
import math
from typing import Any

import httpx

from policylens.adapters.providers._http import client, json_body, malformed, words
from policylens.adapters.resilience import Retry, RetryPolicy, check_status

BATCH_SIZE = 100


class OpenAIEmbedder:
    provider = "openai"
    request_path = True

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str,
        dim: int,
        retry: Retry,
        transport: httpx.AsyncBaseTransport | None = None,
        request_path: bool = True,
    ) -> None:
        self.request_path = request_path
        self._api_key = api_key
        self._model = model
        self._dim = dim
        self._url = f"{base_url.rstrip('/')}/embeddings"
        self._retry = retry
        self._transport = transport

    @property
    def policy(self) -> RetryPolicy:
        return self._retry.policy

    async def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        async with client(self._transport, self.policy.timeout_s) as http:
            for start in range(0, len(texts), BATCH_SIZE):
                batch = texts[start : start + BATCH_SIZE]

                async def attempt(batch: list[str] = batch) -> list[list[float]]:
                    response = await http.post(
                        self._url,
                        json={"model": self._model, "input": batch},
                        headers={"Authorization": f"Bearer {self._api_key}"},
                    )
                    data = json_body(check_status(response))
                    return self._vectors(data, len(batch))

                vectors.extend(await self._retry.call("embeddings.embed", attempt))
        return vectors

    def _vectors(self, data: Any, expected: int) -> list[list[float]]:
        """One finite vector of the configured size per input, in input order, or a malformed error."""
        try:
            items = sorted(data["data"], key=lambda item: int(item["index"]))
            vectors = [[float(x) for x in item["embedding"]] for item in items]
            indexes = [int(item["index"]) for item in items]
        except (KeyError, TypeError, ValueError) as exc:
            raise malformed("data[].embedding") from exc
        if indexes != list(range(expected)):
            raise malformed(f"expected {expected} embeddings in order")
        if any(len(v) != self._dim or not all(math.isfinite(x) for x in v) for v in vectors):
            raise malformed(f"embeddings must have {self._dim} finite values")
        return vectors


class SimulatedEmbedder:
    """Feature hashing of lower-cased words into `dim` buckets, L2-normalised. Texts sharing words
    get similar vectors, so retrieval behaves sensibly in tests and local runs."""

    provider = "simulator"
    request_path = True

    def __init__(self, dim: int, retry: Retry) -> None:
        self._dim = dim
        self._retry = retry

    @property
    def policy(self) -> RetryPolicy:
        return self._retry.policy

    def _vector(self, text: str) -> list[float]:
        vec = [0.0] * self._dim
        for word in words(text):
            h = int.from_bytes(hashlib.blake2b(word.encode(), digest_size=8).digest(), "big")
            vec[h % self._dim] += 1.0 if (h >> 63) == 0 else -1.0
        norm = math.sqrt(sum(x * x for x in vec))
        if norm == 0:
            vec[0] = 1.0
            return vec
        return [x / norm for x in vec]

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]
