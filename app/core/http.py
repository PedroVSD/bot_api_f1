"""Cliente HTTP compartilhado pelos providers."""

import httpx

TIMEOUT = 15.0
HEADERS = {"User-Agent": "Mozilla/5.0 (RaceHub F1 API)"}


async def _get(url: str, params: dict | None = None) -> httpx.Response:
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True, headers=HEADERS) as client:
        resp = await client.get(url, params=params)
        resp.raise_for_status()
        return resp


async def get_json(url: str, params: dict | None = None):
    return (await _get(url, params)).json()


async def get_text(url: str, params: dict | None = None) -> str:
    return (await _get(url, params)).text
