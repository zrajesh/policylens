"""Reranking: the Cohere Rerank API, and a word-overlap simulator."""

import httpx

from policylens.adapters.providers._http import client, json_body, malformed, words
from policylens.adapters.resilience import Retry, RetryPolicy, check_status
from policylens.domain.models import Ranked

COHERE_URL = "https://api.cohere.com/v2/rerank"


class CohereReranker:
    provider = "cohere"
    request_path = True

    def __init__(
        self,
        api_key: str,
        model: str,
        retry: Retry,
        transport: httpx.AsyncBaseTransport | None = None,
        url: str = COHERE_URL,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._retry = retry
        self._transport = transport
        self._url = url

    @property
    def policy(self) -> RetryPolicy:
        return self._retry.policy

    async def rerank(self, query: str, documents: list[str], top_n: int) -> list[Ranked]:
        if not documents or top_n <= 0:
            return []
        body = {"model": self._model, "query": query, "documents": documents, "top_n": min(top_n, len(documents))}
        async with client(self._transport, self.policy.timeout_s) as http:

            async def attempt() -> list[Ranked]:
                headers = {"Authorization": f"Bearer {self._api_key}"}
                data = json_body(check_status(await http.post(self._url, json=body, headers=headers)))
                try:
                    ranked = [Ranked(index=int(r["index"]), score=float(r["relevance_score"])) for r in data["results"]]
                except (KeyError, TypeError, ValueError) as exc:
                    raise malformed("results[]") from exc
                if any(not 0 <= r.index < len(documents) for r in ranked):
                    raise malformed("results[].index out of range")
                if len({r.index for r in ranked}) != len(ranked):
                    raise malformed("results[].index repeated")
                return ranked

            return await self._retry.call("reranker.rerank", attempt)


class SimulatedReranker:
    """Score = share of the query's distinct words found in the document; ties keep input order."""

    provider = "simulator"
    request_path = True

    def __init__(self, retry: Retry) -> None:
        self._retry = retry

    @property
    def policy(self) -> RetryPolicy:
        return self._retry.policy

    async def rerank(self, query: str, documents: list[str], top_n: int) -> list[Ranked]:
        wanted = set(words(query))
        scored = []
        for i, doc in enumerate(documents):
            found = wanted & set(words(doc))
            scored.append(Ranked(index=i, score=len(found) / len(wanted) if wanted else 0.0))
        scored.sort(key=lambda r: (-r.score, r.index))
        return scored[: max(top_n, 0)]
