"""Object storage: any S3-compatible API (Cloudflare R2 in production, MinIO or moto locally), and a
filesystem simulator. Keys are validated so no key can escape its bucket or prefix."""

import asyncio
import hashlib
import hmac
import re
import shutil
import time
import xml.etree.ElementTree as ET  # noqa: S405 - parses our own storage's list response, no entities
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote, urlencode

import httpx
from botocore.auth import S3SigV4Auth, S3SigV4QueryAuth
from botocore.awsrequest import AWSRequest
from botocore.credentials import Credentials

from policylens.adapters.providers._http import client
from policylens.adapters.resilience import Retry, RetryPolicy, check_status
from policylens.domain.errors import InvalidInput, NotFound, PayloadTooLarge

MAX_KEY_LENGTH = 1024
MAX_PRESIGN_S = 7 * 24 * 3600
_KEY_CHARS = re.compile(r"^[A-Za-z0-9!_.*'()/-]+$")


def validate_key(key: str) -> str:
    """Accept only relative, normalised keys of safe characters: no '..', '.', empty segments or '\\'."""
    if not key or len(key) > MAX_KEY_LENGTH or not _KEY_CHARS.match(key):
        raise InvalidInput("Invalid storage key")
    segments = key.split("/")
    if any(seg in {"", ".", ".."} for seg in segments):
        raise InvalidInput("Invalid storage key")
    return key


def validate_prefix(prefix: str) -> str:
    """A prefix is a valid key ending in '/', so it names a folder and never part of a name."""
    if not prefix.endswith("/"):
        raise InvalidInput("Invalid storage prefix")
    validate_key(prefix.removesuffix("/"))
    return prefix


def _check_expiry(expires_s: int) -> int:
    if not 1 <= expires_s <= MAX_PRESIGN_S:
        raise InvalidInput("Link lifetime must be between 1 second and 7 days")
    return expires_s


class S3Storage:
    provider = "s3"
    request_path = False

    def __init__(
        self,
        endpoint_url: str,
        bucket: str,
        region: str,
        access_key_id: str,
        secret_access_key: str,
        retry: Retry,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._endpoint = endpoint_url.rstrip("/")
        self._bucket = bucket
        self._region = region
        self._credentials = Credentials(access_key_id, secret_access_key)
        self._retry = retry
        self._transport = transport

    @property
    def policy(self) -> RetryPolicy:
        return self._retry.policy

    def _url(self, key: str) -> str:
        return f"{self._endpoint}/{quote(self._bucket)}/{quote(validate_key(key), safe='/')}"

    def _signed(self, method: str, url: str, body: bytes = b"", headers: dict[str, str] | None = None) -> httpx.Request:
        request = AWSRequest(method=method, url=url, data=body, headers=dict(headers or {}))
        request.context["payload_signing_enabled"] = True
        S3SigV4Auth(self._credentials, "s3", self._region).add_auth(request)
        return httpx.Request(method, url, content=body, headers=dict(request.headers.items()))

    async def put(self, key: str, content: bytes, content_type: str) -> None:
        url = self._url(key)
        async with client(self._transport, self.policy.timeout_s) as http:

            async def attempt() -> None:
                check_status(await http.send(self._signed("PUT", url, content, {"Content-Type": content_type})))

            await self._retry.call("storage.put", attempt)

    async def get(self, key: str, max_bytes: int | None = None) -> bytes:
        """With `max_bytes`, a ranged GET asks for at most one byte more than allowed, so an oversized
        object (a signed PUT can't cap its size) is refused without ever being read whole."""
        url = self._url(key)
        headers = {"Range": f"bytes=0-{max_bytes}"} if max_bytes is not None else None
        async with client(self._transport, self.policy.timeout_s) as http:

            async def attempt() -> bytes:
                response = await http.send(self._signed("GET", url, headers=headers))
                if response.status_code == 404:
                    raise NotFound("Object not found")
                if response.status_code == 416:  # an empty object has no byte 0
                    return b""
                content = check_status(response).content
                if max_bytes is not None and len(content) > max_bytes:
                    total = response.headers.get("Content-Range", "").rpartition("/")[2]
                    raise PayloadTooLarge("Object is larger than allowed", int(total) if total.isdigit() else None)
                return content

            return await self._retry.call("storage.get", attempt)

    async def delete(self, key: str) -> None:
        url = self._url(key)
        async with client(self._transport, self.policy.timeout_s) as http:

            async def attempt() -> None:
                response = await http.send(self._signed("DELETE", url))
                if response.status_code != 404:
                    check_status(response)

            await self._retry.call("storage.delete", attempt)

    async def delete_prefix(self, prefix: str) -> None:
        """List the keys under `prefix` (ListObjectsV2, 1000 a page) and delete each one."""
        list_url = f"{self._endpoint}/{quote(self._bucket)}"
        async with client(self._transport, self.policy.timeout_s) as http:
            token: str | None = None
            while True:
                params = {"list-type": "2", "prefix": validate_prefix(prefix)}
                if token:
                    params["continuation-token"] = token
                url = f"{list_url}?{urlencode(sorted(params.items()), quote_via=quote)}"

                async def attempt(url: str = url) -> bytes:
                    return check_status(await http.send(self._signed("GET", url))).content

                body = await self._retry.call("storage.list", attempt)
                keys, token = _listed(body)
                for key in keys:
                    if key.startswith(prefix):
                        await self.delete(key)
                if not token:
                    return

    def _presign(self, method: str, key: str, expires_s: int, headers: dict[str, str]) -> str:
        request = AWSRequest(method=method, url=self._url(key), headers=headers)
        S3SigV4QueryAuth(self._credentials, "s3", self._region, expires=_check_expiry(expires_s)).add_auth(request)
        return str(request.url)

    def presign_put(self, key: str, content_type: str, expires_s: int) -> str:
        return self._presign("PUT", key, expires_s, {"Content-Type": content_type})

    def presign_get(self, key: str, expires_s: int) -> str:
        return self._presign("GET", key, expires_s, {})


def _listed(body: bytes) -> tuple[list[str], str | None]:
    """Keys and the continuation token of a ListObjectsV2 response."""
    try:
        root = ET.fromstring(body)  # noqa: S314 - our own storage's response
    except ET.ParseError as exc:
        raise InvalidInput("Storage returned an unreadable list") from exc
    ns = root.tag.partition("}")[0] + "}" if root.tag.startswith("{") else ""
    keys = [el.text or "" for el in root.iter(f"{ns}Key")]
    truncated = (root.findtext(f"{ns}IsTruncated") or "").lower() == "true"
    return [k for k in keys if k], (root.findtext(f"{ns}NextContinuationToken") if truncated else None)


class SimulatedStorage:
    """Objects live under `root/<bucket>/`. Presigned links point at a local simulator route
    (added with direct upload, 1.9) and carry an HMAC over an absolute expiry, checked by check_link."""

    provider = "simulator"
    request_path = False

    def __init__(
        self,
        root: Path,
        bucket: str,
        public_base_url: str,
        link_secret: bytes,
        retry: Retry,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._root = (root / "storage" / bucket).resolve()
        self._clock = clock
        self._public = public_base_url.rstrip("/")
        self._secret = link_secret
        self._retry = retry

    @property
    def policy(self) -> RetryPolicy:
        return self._retry.policy

    def _path(self, key: str) -> Path:
        path = (self._root / validate_key(key)).resolve()
        if not path.is_relative_to(self._root):
            raise InvalidInput("Invalid storage key")
        return path

    async def put(self, key: str, content: bytes, content_type: str) -> None:
        path = self._path(key)

        def write() -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(f".{path.name}.tmp")
            tmp.write_bytes(content)
            tmp.replace(path)

        await asyncio.to_thread(write)

    async def get(self, key: str, max_bytes: int | None = None) -> bytes:
        path = self._path(key)

        def read() -> bytes:
            if max_bytes is not None and (size := path.stat().st_size) > max_bytes:
                raise PayloadTooLarge("Object is larger than allowed", size)
            return path.read_bytes()

        try:
            return await asyncio.to_thread(read)
        except (FileNotFoundError, IsADirectoryError, NotADirectoryError) as exc:
            raise NotFound("Object not found") from exc

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._path(key).unlink, True)

    async def delete_prefix(self, prefix: str) -> None:
        path = self._path(validate_prefix(prefix).removesuffix("/"))
        await asyncio.to_thread(shutil.rmtree, path, True)

    def signature(self, method: str, key: str, expires_at: int, content_type: str = "") -> str:
        """HMAC over the method, key, absolute expiry (Unix seconds) and, for uploads, the content type."""
        message = f"{method}\n{validate_key(key)}\n{expires_at}\n{content_type}".encode()
        return hmac.new(self._secret, message, hashlib.sha256).hexdigest()

    def check_link(self, method: str, key: str, expires_at: int, signature: str, content_type: str = "") -> bool:
        """True when a link this simulator issued is genuine and not yet expired."""
        if expires_at < self._clock():
            return False
        return hmac.compare_digest(signature, self.signature(method, key, expires_at, content_type))

    def _link(self, method: str, key: str, expires_s: int, content_type: str = "") -> str:
        expires_at = int(self._clock()) + _check_expiry(expires_s)
        sig = self.signature(method, key, expires_at, content_type)
        query = urlencode({"method": method, "expires": expires_at, "sig": sig})
        return f"{self._public}/{quote(validate_key(key), safe='/')}?{query}"

    def presign_put(self, key: str, content_type: str, expires_s: int) -> str:
        return self._link("PUT", key, expires_s, content_type)

    def presign_get(self, key: str, expires_s: int) -> str:
        return self._link("GET", key, expires_s)
