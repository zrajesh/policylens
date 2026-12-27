"""The storage simulator's HTTP face, for local development and tests only.

It stands in for R2: the browser PUTs a file to the signed link the API handed out, and this route checks
the link's signature, expiry and content type the way R2 checks a presigned URL. It is mounted outside
/api/v1, never needs a session, and is only mounted when storage runs on its simulator.
"""

from fastapi import APIRouter, Request, Response

from policylens.adapters.providers.storage import SimulatedStorage
from policylens.core.errors import envelope
from policylens.domain.errors import InvalidInput, NotFound

PREFIX = "/_sim/storage"
_DENIED = "This storage link is not valid. Ask for a new one."


def object_cap(max_upload_bytes: int) -> int:
    """Storage takes files well over the upload limit, so complete is what refuses an oversized one."""
    return max_upload_bytes * 4


async def _read(storage: SimulatedStorage, key: str) -> Response:
    try:
        content = await storage.get(key)
    except NotFound:
        return envelope("not_found", "This file is no longer stored.", 404)
    # A signed read is for one browser: never kept by a shared cache.
    return Response(content, media_type="application/pdf", headers={"Cache-Control": "private, no-store"})


def build_sim_storage_router(storage: SimulatedStorage, max_object_bytes: int) -> APIRouter:
    router = APIRouter()

    def allowed(request: Request, method: str, key: str, content_type: str = "") -> bool:
        query = request.query_params
        if query.get("method") != method:
            return False
        try:
            expires_at = int(query.get("expires", ""))
            return storage.check_link(method, key, expires_at, query.get("sig", ""), content_type)
        except (ValueError, InvalidInput):
            return False

    @router.put("/{key:path}", include_in_schema=False)
    async def put_object(key: str, request: Request) -> Response:
        if not allowed(request, "PUT", key, request.headers.get("content-type", "")):
            return envelope("forbidden", _DENIED, 403)
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > max_object_bytes:
                return envelope("payload_too_large", "This file is too large to store.", 413)
        await storage.put(key, bytes(body), request.headers["content-type"])
        return Response(status_code=200)

    @router.get("/{key:path}", include_in_schema=False)
    async def get_object(key: str, request: Request) -> Response:
        if not allowed(request, "GET", key):
            return envelope("forbidden", _DENIED, 403)
        return await _read(storage, key)

    return router
