"""Request context and scope/session helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from fastapi import Request

from .auth import OWNER_ONLY
from .db import Forbidden, Unauthorized

COOKIE = "pds"
CSRF_HEADER = "x-pingdesk"


@dataclass(frozen=True)
class Ctx:
    user: dict[str, Any]
    token: dict[str, Any]
    via: str = "api"

    @property
    def uid(self) -> int:
        return int(self.user["id"])

    @property
    def is_session(self) -> bool:
        return self.token["kind"] == "session"

    @property
    def is_owner(self) -> bool:
        return self.user.get("role") == "owner"

    @property
    def scope(self) -> str:
        return "full" if self.is_session else str(self.token["scope"])

    @property
    def app_scope(self) -> str | None:
        return self.token.get("app_scope") if not self.is_session else None

    @property
    def key_id(self) -> int | None:
        return None if self.is_session else int(self.token["id"])

    @property
    def actor_name(self) -> str:
        if self.is_session:
            return self.user.get("name") or self.user["email"].split("@")[0]
        return self.token.get("name") or self.token["prefix"]

    @property
    def actor_type(self) -> str:
        return "me" if self.is_session else "agent"


def current(request: Request, *, owner_only: bool = True) -> Ctx:
    h = request.headers.get("authorization", "")
    bearer = h[7:].strip() if h.lower().startswith("bearer ") else None
    raw = bearer or request.cookies.get(COOKIE)
    got = request.app.state.auth.check(raw)
    if not got:
        raise Unauthorized("Sign in first.")
    c = Ctx(user=got[0], token=got[1], via="api" if bearer is not None else "web")
    if owner_only and not c.is_owner:
        raise Forbidden(OWNER_ONLY)
    return c


def need_session(request: Request, *, owner_only: bool = True) -> Ctx:
    c = current(request, owner_only=owner_only)
    if not c.is_session:
        raise Forbidden("This action requires a signed-in browser session.")
    return c


def need_scope(request: Request, allowed: tuple[str, ...]) -> Ctx:
    c = current(request)
    if c.is_session:
        return c
    if c.scope not in allowed:
        raise Forbidden(f"This key (scope '{c.scope}') is not allowed here.")
    return c
