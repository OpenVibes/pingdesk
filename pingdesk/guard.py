"""ASGI guard for write requests: authentication, CSRF header on cookie writes, read-only keys, body size caps."""

from __future__ import annotations

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from .deps import COOKIE, CSRF_HEADER

KB = 1024
MB = 1024 * 1024
OPEN_WRITES = ("/api/v1/auth/login", "/api/v1/auth/register")
WRITES = ("POST", "PUT", "PATCH", "DELETE")


class Guard:
    def __init__(self, app: ASGIApp, fastapi_app: object) -> None:
        self.app = app
        self.fastapi_app = fastapi_app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] in WRITES and scope["path"].startswith("/api/v1/"):
            no = self.refuse(Request(scope))
            if no is not None:
                await no(scope, receive, send)
                return
        await self.app(scope, receive, send)

    def cap(self, path: str) -> int:
        if path == "/api/v1/alerts":
            return 1 * MB
        return 256 * KB

    def refuse(self, r: Request) -> JSONResponse | None:
        def say(status: int, detail: str) -> JSONResponse:
            return JSONResponse({"detail": detail}, status_code=status, headers={"Connection": "close"})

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
        cap = self.cap(path)
        length = r.headers.get("content-length")
        if length is not None and (not length.isdigit() or int(length) > cap):
            label = "1 MB" if cap == MB else f"{cap // KB} KB"
            return say(413, f"Request body is larger than {label}.")
        return None
