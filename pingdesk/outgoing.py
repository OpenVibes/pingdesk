"""Outgoing HTTP with one deadline for the whole request and a cap on how much of the answer is read."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx

from . import __version__

# What a request can raise when the address or a header is unusable: trying again won't help.
UNUSABLE = (httpx.InvalidURL, httpx.UnsupportedProtocol, httpx.LocalProtocolError, UnicodeEncodeError)


def send(
    method: str,
    url: str,
    *,
    deadline: float,
    body: Any = None,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    read_up_to: int = 0,
) -> tuple[int, bytes]:
    """Return (status, answer). The answer stays unread unless `read_up_to` is set. Never follows redirects."""

    async def go() -> tuple[int, bytes]:
        async with httpx.AsyncClient(timeout=deadline, follow_redirects=False) as client:
            head = {"User-Agent": f"Pingdesk/{__version__}", **(headers or {})}
            async with client.stream(method, url, json=body, params=params, headers=head) as resp:
                data = bytearray()
                if read_up_to:
                    async for chunk in resp.aiter_bytes():
                        data += chunk
                        if len(data) > read_up_to:
                            raise httpx.DecodingError("The answer is too large.")
                return int(resp.status_code), bytes(data)

    async def within_deadline() -> tuple[int, bytes]:
        try:
            return await asyncio.wait_for(go(), deadline)
        except asyncio.TimeoutError as e:
            raise httpx.ReadTimeout("No complete answer in time.") from e

    return asyncio.run(within_deadline())


def send_for_json(method: str, url: str, *, deadline: float, **kwargs: Any) -> tuple[int, Any]:
    """Like `send`, with a small JSON answer parsed (ValueError when a 2xx answer isn't JSON)."""
    status, raw = send(method, url, deadline=deadline, read_up_to=1024 * 1024, **kwargs)
    return status, json.loads(raw) if 200 <= status < 300 else None
