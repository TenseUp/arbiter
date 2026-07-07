"""Tiny shared HTTP helper with retry/backoff."""
import asyncio
import logging

log = logging.getLogger("arbiter.http")

HEADERS = {"User-Agent": "arbiter-scanner/0.1 (research)"}


async def get_json(session, url, params=None, retries=3, timeout=20):
    last = None
    for attempt in range(retries):
        try:
            async with session.get(url, params=params, headers=HEADERS, timeout=timeout) as resp:
                if resp.status == 429 or resp.status >= 500:
                    last = RuntimeError("HTTP %d from %s" % (resp.status, url))
                    await asyncio.sleep(1.5 * (attempt + 1))
                    continue
                resp.raise_for_status()
                return await resp.json()
        except Exception as e:  # noqa: BLE001 — network layer, retry everything
            last = e
            await asyncio.sleep(1.0 * (attempt + 1))
    raise last if last else RuntimeError("get_json: no attempt made")
