"""Health: report each dependency's state; a down dependency degrades, never crashes, the endpoint."""

import asyncio
from collections.abc import Mapping

from policylens.domain.ports import Probe


async def check_health(service: str, probes: Mapping[str, Probe]) -> dict[str, object]:
    names = list(probes)
    results = await asyncio.gather(*(probes[name].check() for name in names), return_exceptions=True)
    deps = {name: "up" if result is True else "down" for name, result in zip(names, results, strict=True)}
    status = "ok" if all(v == "up" for v in deps.values()) else "degraded"
    return {"status": status, "service": service, "dependencies": deps}
