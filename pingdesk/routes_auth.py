"""Accounts, web sessions and API keys."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel

from . import changes as chg
from .auth import Auth
from .db import NotFound
from .deps import COOKIE, need_session

router = APIRouter(prefix="/api/v1")


class RegisterIn(BaseModel):
    email: str
    password: str
    name: str = ""


class LoginIn(BaseModel):
    email: str
    password: str
    device: str = ""


class MePatch(BaseModel):
    name: str | None = None


class PasswordIn(BaseModel):
    current: str
    new: str


class KeyIn(BaseModel):
    name: str = ""
    scope: str = "sweep"
    app: str | None = None


def _auth(request: Request) -> Auth:
    return request.app.state.auth


def _tz(request: Request) -> str:
    return request.app.state.desk.tz()


def _session(request: Request, response: Response, user: dict[str, Any], device: str = "") -> dict[str, Any]:
    a = _auth(request)
    label = (device or "").strip()[:80] or request.headers.get("user-agent", "")[:60] or "Browser"
    raw, _ = a.issue(user["id"], "session", label)
    response.set_cookie(COOKIE, raw, max_age=a.session_days * 86400, httponly=True, samesite="strict", path="/")
    return {"token": raw, "user": a.user_out(user, _tz(request))}


@router.get("/auth/state")
def auth_state(request: Request) -> dict[str, Any]:
    a = _auth(request)
    return {"needs_owner": not a.has_users(), "registration_open": a.registration_open()}


@router.post("/auth/register", status_code=201)
def register(body: RegisterIn, request: Request, response: Response) -> dict[str, Any]:
    user = _auth(request).register(body.email, body.password, body.name)
    return _session(request, response, user)


@router.post("/auth/login")
def login(body: LoginIn, request: Request, response: Response) -> dict[str, Any]:
    address = request.client.host if request.client else ""
    user = _auth(request).login(body.email, body.password, address)
    return _session(request, response, user, body.device)


@router.post("/auth/logout")
def logout(request: Request, response: Response) -> dict[str, Any]:
    c = need_session(request, owner_only=False)
    _auth(request).revoke(c.uid, c.token["id"])
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.post("/auth/logout-all")
def logout_all(request: Request, response: Response) -> dict[str, Any]:
    c = need_session(request)
    _auth(request).revoke_all(c.uid, chg.actor_of(c))
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.get("/auth/me")
def me(request: Request) -> dict[str, Any]:
    c = need_session(request)
    return {
        "user": _auth(request).user_out(c.user, _tz(request)),
        "instance_id": request.app.state.db.instance_id(),
    }


@router.patch("/auth/me")
def patch_me(body: MePatch, request: Request) -> dict[str, Any]:
    c = need_session(request)
    user = _auth(request).rename(c.uid, body.name) if body.name is not None else c.user
    return {"user": _auth(request).user_out(user, _tz(request))}


@router.post("/auth/password")
def password(body: PasswordIn, request: Request) -> dict[str, Any]:
    c = need_session(request)
    keep = c.token["id"] if c.is_session else None
    _auth(request).change_password(c.uid, body.current, body.new, keep)
    return {"ok": True}


@router.get("/keys")
def list_keys(request: Request) -> dict[str, Any]:
    c = need_session(request)
    tz = _tz(request)
    return {"keys": [_auth(request).key_out(t, tz) for t in _auth(request).keys(c.uid)]}


@router.post("/keys", status_code=201)
def create_key(body: KeyIn, request: Request) -> dict[str, Any]:
    c = need_session(request)
    raw, row = _auth(request).issue(c.uid, "key", body.name, body.scope, body.app, by=chg.actor_of(c))
    return {"key": _auth(request).key_out(row, _tz(request)), "token": raw}


@router.delete("/keys/{key_id}")
def delete_key(key_id: int, request: Request) -> dict[str, Any]:
    c = need_session(request)
    if not _auth(request).revoke(c.uid, key_id, "key", chg.actor_of(c)):
        raise NotFound("No such key.")
    return {"ok": True}
