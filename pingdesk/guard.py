"""ASGI guard for write requests: authentication, CSRF header on cookie writes, read-only keys, body size caps."""

from __future__ import annotations

import asyncio

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .deps import COOKIE, CSRF_HEADER

KB = 1024
MB = 1024 * 1024
OPEN_WRITES = ("/api/v1/auth/login", "/api/v1/auth/register")
WRITES = ("POST", "PUT", "PATCH", "DELETE")
GUARDED = ("/api/v1/", "/mcp")


def say(status: int, detail: str) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=status, headers={"Connection": "close"})


def too_large(cap: int) -> JSONResponse:
    return say(413, f"Request body is larger than {'1 MB' if cap == MB else f'{cap // KB} KB'}.")


def over(length: str | None, cap: int) -> bool:
    return length is not None and (not length.isdigit() or int(length) > cap)


async def read_capped(receive: Receive, cap: int) -> bytes | None:
    """Read a body sent without a length, or return None as soon as it passes the cap."""
    body = bytearray()
    while True:
        msg = await receive()
        if msg["type"] != "http.request":
            return bytes(body)
        body += msg.get("body", b"")
        if len(body) > cap:
            return None
        if not msg.get("more_body"):
            return bytes(body)


def replay(body: bytes, receive: Receive) -> Receive:
    given = False

    async def again() -> Message:
        nonlocal given
        if given:
            return await receive()
        given = True
        return {"type": "http.request", "body": body, "more_body": False}

    return again


class Guard:
    def __init__(self, app: ASGIApp, fastapi_app: object) -> None:
        self.app = app
        self.fastapi_app = fastapi_app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in WRITES or not scope["path"].startswith(GUARDED):
            await self.app(scope, receive, send)
            return
        r = Request(scope)
        cap = self.cap(scope["path"])
        no = too_large(cap) if over(r.headers.get("content-length"), cap) else None
        if no is None and scope["path"].startswith("/api/v1/"):
            # Off the event loop: the check can wait for the database.
            no = await asyncio.to_thread(self.refuse, r)
        if no is None and ("content-length" not in r.headers or "transfer-encoding" in r.headers):
            body = await read_capped(receive, cap)
            if body is None:
                no = too_large(cap)
            else:
                receive = replay(body, receive)
        await (no or self.app)(scope, receive, send)

    def cap(self, path: str) -> int:
        return 256 * KB if path.startswith("/api/v1/") and path != "/api/v1/alerts" else 1 * MB

    def refuse(self, r: Request) -> JSONResponse | None:
        path = r.url.path
        h = r.headers.get("authorization", "")
        bearer = h[7:].strip() if h.lower().startswith("bearer ") else None
        if path not in OPEN_WRITES:
            got = self.fastapi_app.state.auth.check(bearer or r.cookies.get(COOKIE))  # type: ignore[attr-defined]
            if not got:
                return say(401, "Sign in first.")
            if bearer is None and r.headers.get(CSRF_HEADER) != "1":
                return say(403, "Missing the X-Pingdesk: 1 header.")
            if got[1]["kind"] == "key" and got[1]["scope"] == "read":
                return say(403, "This API key is read-only.")
        return None
