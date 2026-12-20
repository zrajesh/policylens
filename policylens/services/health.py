"""Health: report each dependency's state; a down dependency degrades, never crashes, the endpoint."""

import asyncio

import httpx

from policylens.core.settings import Settings


async def _probe(url: str, timeout: float) -> str:
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            res = await client.get(url)
        return "up" if res.status_code < 500 else "down"
    except httpx.HTTPError:
        return "down"


async def check_health(settings: Settings) -> dict[str, object]:
    qdrant, inngest = await asyncio.gather(
        _probe(f"{settings.qdrant_url}/readyz", settings.health_timeout_s),
        _probe(settings.inngest_api_base.removesuffix("/v1"), settings.health_timeout_s),
    )
    deps = {"qdrant": qdrant, "inngest": inngest}
    status = "ok" if all(v == "up" for v in deps.values()) else "degraded"
    return {"status": status, "service": settings.service_name, "dependencies": deps}
