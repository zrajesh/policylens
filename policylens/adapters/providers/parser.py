"""Document parsing: the LlamaParse API (layout-aware, with OCR), and a local pypdf simulator."""

import asyncio
import io

import httpx
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from policylens.adapters.providers._http import client, json_body, malformed
from policylens.adapters.resilience import Retry, RetryPolicy, check_status
from policylens.domain.errors import InvalidInput, UpstreamUnavailable
from policylens.domain.models import ParsedDocument

LLAMAPARSE_URL = "https://api.cloud.llamaindex.ai/api/v1/parsing"


class LlamaParseParser:
    """Runs in ingestion jobs, not on the request path: upload, poll the job, fetch the pages.
    Each HTTP call has the policy timeout and retries; the whole parse has `deadline_s`."""

    provider = "llamaparse"
    request_path = False

    def __init__(
        self,
        api_key: str,
        retry: Retry,
        transport: httpx.AsyncBaseTransport | None = None,
        base_url: str = LLAMAPARSE_URL,
        poll_interval_s: float = 2.0,
        deadline_s: float = 300.0,
    ) -> None:
        self._api_key = api_key
        self._retry = retry
        self._transport = transport
        self._base = base_url.rstrip("/")
        self._poll_interval_s = poll_interval_s
        self._deadline_s = deadline_s

    @property
    def policy(self) -> RetryPolicy:
        return self._retry.policy

    async def parse(self, content: bytes, filename: str) -> ParsedDocument:
        async with client(self._transport, self.policy.timeout_s) as http:
            job = await self._retry.call("parser.upload", lambda: self._upload(http, content, filename))
            try:
                async with asyncio.timeout(self._deadline_s):
                    await self._wait(http, job)
            except TimeoutError as exc:
                raise UpstreamUnavailable("parser did not finish in time") from exc
            return await self._retry.call("parser.result", lambda: self._result(http, job))

    @property
    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}"}

    async def _upload(self, http: httpx.AsyncClient, content: bytes, filename: str) -> str:
        files = {"file": (filename, content, "application/pdf")}
        data = json_body(check_status(await http.post(f"{self._base}/upload", files=files, headers=self._headers)))
        if not isinstance(data, dict) or not data.get("id"):
            raise malformed("id")
        return str(data["id"])

    async def _status(self, http: httpx.AsyncClient, job: str) -> str:
        data = json_body(check_status(await http.get(f"{self._base}/job/{job}", headers=self._headers)))
        if not isinstance(data, dict):
            raise malformed("status")
        return str(data.get("status", "")).upper()

    async def _wait(self, http: httpx.AsyncClient, job: str) -> None:
        while True:
            state = await self._retry.call("parser.status", lambda: self._status(http, job))
            if state == "SUCCESS":
                return
            if state in {"ERROR", "CANCELED", "CANCELLED"}:
                raise UpstreamUnavailable("parser could not read the document")
            await self._retry.sleep(self._poll_interval_s)

    async def _result(self, http: httpx.AsyncClient, job: str) -> ParsedDocument:
        url = f"{self._base}/job/{job}/result/json"
        data = json_body(check_status(await http.get(url, headers=self._headers)))
        try:
            pages = [str(page.get("md") or page.get("text") or "") for page in data["pages"]]
        except (KeyError, TypeError, AttributeError) as exc:
            raise malformed("pages[].md") from exc
        return ParsedDocument(pages=pages)


class SimulatedParser:
    """Extracts the text layer locally with pypdf. Deterministic; no OCR, so scanned pages come back empty."""

    provider = "simulator"
    request_path = False

    def __init__(self, retry: Retry) -> None:
        self._retry = retry

    @property
    def policy(self) -> RetryPolicy:
        return self._retry.policy

    @staticmethod
    def _extract(content: bytes) -> ParsedDocument:
        try:
            reader = PdfReader(io.BytesIO(content))
            return ParsedDocument(pages=[(page.extract_text() or "").strip() for page in reader.pages])
        except (PyPdfError, ValueError, OSError) as exc:
            raise InvalidInput("The file could not be read as a PDF") from exc

    async def parse(self, content: bytes, filename: str) -> ParsedDocument:
        return await asyncio.to_thread(self._extract, content)
