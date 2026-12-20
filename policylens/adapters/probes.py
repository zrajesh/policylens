"""HTTP reachability probe used by the health service."""

import httpx


class HttpProbe:
    def __init__(self, url: str, timeout_s: float) -> None:
        self._url = url
        self._timeout_s = timeout_s

    async def check(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=self._timeout_s) as client:
                res = await client.get(self._url)
        except httpx.HTTPError:
            return False
        return res.status_code < 500
