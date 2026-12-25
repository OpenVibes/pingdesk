"""REST API routes under /api/v1 plus SSE live stream and public /notify.py."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import BaseModel

from . import admin as adm
from .core import Desk
from .db import Invalid
from .deps import need_scope, need_session

router = APIRouter(prefix="/api/v1")
public = APIRouter()

NOTIFY_FILE = Path(__file__).parent / "notify.py"

READ_SCOPES = ("read", "sweep", "full")
SWEEP_SCOPES = ("sweep", "full")
POST_SCOPES = ("post", "sweep", "full")
FULL_SCOPES = ("full",)
KEEP_ALIVE_S = 20.0


def _desk(request: Request) -> Desk:
    return request.app.state.desk


class ClaimBatchIn(BaseModel):
    limit: int = 10
    app: str | None = None
    kind: str | None = None
    lease_seconds: int | None = None
    include_unmapped: bool = False


class ClaimOneIn(BaseModel):
    lease_seconds: int | None = None


class RenewIn(BaseModel):
    lease_id: str
    lease_seconds: int | None = None


class ResolveIn(BaseModel):
    note: str
    lease_id: str | None = None
    if_revision: int | None = None


class ReleaseIn(BaseModel):
    reason: str
    lease_id: str
    retry_after_s: int | None = None


class NeedsMeIn(BaseModel):
    question: str
    details: str = ""
    lease_id: str


class NoteIn(BaseModel):
    note: str = ""
    if_revision: int | None = None


class ReopenIn(BaseModel):
    note: str = ""
    answer: str | None = None
    if_revision: int | None = None


class PlaybookIn(BaseModel):
    mode: str = "handle"
    read_tool: str = ""
    instructions: str = ""
    allow_agent_actors: bool = False


class WebhookIn(BaseModel):
    name: str
    kind: str
    min_priority: str = "normal"
    url: str
    bearer_token: str | None = None
    enabled: bool = True


class WebhookPatch(BaseModel):
    name: str | None = None
    kind: str | None = None
    min_priority: str | None = None
    url: str | None = None
    bearer_token: str | None = None
    enabled: bool | None = None


class MailPatch(BaseModel):
    enabled: bool | None = None
    url: str | None = None
    key: str | None = None


class SettingsPatch(BaseModel):
    tz: str | None = None
    fold_seconds: int | None = None
    default_lease_seconds: int | None = None
    retention_days: int | None = None
    public_url: str | None = None
    mail: MailPatch | None = None


# ---------------------------------------------------------------- public static copy


@public.get("/notify.py", include_in_schema=False)
def get_notify_py() -> PlainTextResponse:
    return PlainTextResponse(NOTIFY_FILE.read_text("utf-8"), media_type="text/x-python; charset=utf-8")


# ---------------------------------------------------------------- alerts ingest & reads


@router.post("/alerts")
async def post_alerts(request: Request) -> dict[str, Any]:
    ctx = await asyncio.to_thread(need_scope, request, POST_SCOPES)
    try:
        body = await request.json()
    except Exception as e:
        raise Invalid("Request body must be valid JSON.") from e
    if not isinstance(body, dict):
        raise Invalid("Send a single alert object or {\"alerts\": [...]}.")
    if "alerts" in body:
        items = body["alerts"]
        if not isinstance(items, list):
            raise Invalid("'alerts' must be a JSON array.")
    else:
        items = [body]
    return await asyncio.to_thread(_desk(request).ingest, ctx, items)


@router.get("/overview")
def overview(request: Request) -> dict[str, Any]:
    need_scope(request, READ_SCOPES)
    return _desk(request).overview()


@router.get("/alerts")
def list_alerts(
    request: Request,
    app: str | None = None,
    kind: str | None = None,
    status: str | None = None,
    needs: str | None = None,
    priority: str | None = None,
    actor_type: str | None = None,
    actor_name: str | None = None,
    q: str | None = None,
    from_: str | None = Query(default=None, alias="from"),
    to: str | None = None,
    by: str = "updated",
    limit: int = 50,
    cursor: str | None = None,
) -> dict[str, Any]:
    need_scope(request, READ_SCOPES)
    return _desk(request).list_alerts(
        app=app,
        kind=kind,
        status=status,
        needs=needs,
        priority=priority,
        actor_type=actor_type,
        actor_name=actor_name,
        q=q,
        from_s=from_,
        to_s=to,
        by=by,
        limit=limit,
        cursor=cursor,
    )


@router.get("/alerts/{alert_id}")
def get_alert(alert_id: int, request: Request) -> dict[str, Any]:
    need_scope(request, READ_SCOPES)
    return _desk(request).get_alert(alert_id)


@router.get("/since")
def since(
    request: Request,
    from_: str | None = Query(default="yesterday", alias="from"),
    to: str | None = "now",
    app: str | None = None,
    include_info: bool = True,
    per_app: int = 8,
    max_items: int = 30,
) -> dict[str, Any]:
    need_scope(request, READ_SCOPES)
    return _desk(request).since(
        from_s=from_, to_s=to, app=app, include_info=include_info, per_app=per_app, max_items=max_items
    )


@router.get("/apps")
def list_apps(request: Request) -> dict[str, Any]:
    ctx = need_scope(request, READ_SCOPES)
    return _desk(request).list_apps(ctx)


@router.get("/changes")
def list_changes(
    request: Request,
    from_: str | None = Query(default=None, alias="from"),
    to: str | None = None,
    kinds: str | None = None,
    actor: str | None = None,
    limit: int = 50,
    cursor: str | None = None,
) -> dict[str, Any]:
    need_scope(request, ("read", "full"))
    d = _desk(request)
    return adm.list_changes(
        d.db, d.tz(), d.clock(), from_s=from_, to_s=to, kinds=kinds, actor=actor, limit=limit, cursor=cursor
    )


# ---------------------------------------------------------------- claim & lifecycle


@router.post("/alerts/claim")
def claim_batch(body: ClaimBatchIn, request: Request) -> dict[str, Any]:
    ctx = need_scope(request, SWEEP_SCOPES)
    return _desk(request).claim_alerts(
        ctx,
        limit=body.limit,
        app=body.app,
        kind=body.kind,
        lease_seconds=body.lease_seconds,
        include_unmapped=body.include_unmapped,
    )


@router.post("/alerts/{alert_id}/claim")
def claim_one(alert_id: int, request: Request, body: ClaimOneIn | None = None) -> dict[str, Any]:
    ctx = need_scope(request, SWEEP_SCOPES)
    lease_s = body.lease_seconds if body else None
    return _desk(request).claim_one(ctx, alert_id, lease_seconds=lease_s)


@router.post("/alerts/{alert_id}/renew")
def renew(alert_id: int, body: RenewIn, request: Request) -> dict[str, Any]:
    ctx = need_scope(request, SWEEP_SCOPES)
    return _desk(request).renew_lease(ctx, alert_id, body.lease_id, body.lease_seconds)


@router.post("/alerts/{alert_id}/resolve")
def resolve(alert_id: int, body: ResolveIn, request: Request) -> dict[str, Any]:
    ctx = need_scope(request, SWEEP_SCOPES)
    return _desk(request).resolve_alert(ctx, alert_id, body.note, body.lease_id, body.if_revision)


@router.post("/alerts/{alert_id}/release")
def release(alert_id: int, body: ReleaseIn, request: Request) -> dict[str, Any]:
    ctx = need_scope(request, SWEEP_SCOPES)
    return _desk(request).release_alert(ctx, alert_id, body.reason, body.lease_id, body.retry_after_s)


@router.post("/alerts/{alert_id}/needs-me")
def needs_me(alert_id: int, body: NeedsMeIn, request: Request) -> dict[str, Any]:
    ctx = need_scope(request, SWEEP_SCOPES)
    return _desk(request).needs_me_alert(ctx, alert_id, body.question, body.lease_id, body.details)


@router.post("/alerts/{alert_id}/dismiss")
def dismiss(alert_id: int, request: Request, body: NoteIn | None = None) -> dict[str, Any]:
    ctx = need_scope(request, FULL_SCOPES)
    return _desk(request).dismiss_alert(ctx, alert_id, body.note if body else "", body.if_revision if body else None)


@router.post("/alerts/{alert_id}/reopen")
def reopen(alert_id: int, request: Request, body: ReopenIn | None = None) -> dict[str, Any]:
    ctx = need_scope(request, FULL_SCOPES)
    return _desk(request).reopen_alert(
        ctx,
        alert_id,
        body.note if body else "",
        body.answer if body else None,
        body.if_revision if body else None,
    )


# ---------------------------------------------------------------- playbooks


@router.get("/playbooks")
def list_playbooks(request: Request) -> dict[str, Any]:
    need_scope(request, READ_SCOPES)
    return _desk(request).list_playbooks()


@router.get("/playbooks/{kind}")
def get_playbook(kind: str, request: Request) -> dict[str, Any]:
    need_scope(request, READ_SCOPES)
    return _desk(request).get_playbook(kind)


@router.put("/playbooks/{kind}")
def put_playbook(kind: str, body: PlaybookIn, request: Request) -> dict[str, Any]:
    ctx = need_scope(request, FULL_SCOPES)
    return _desk(request).put_playbook(
        ctx,
        kind,
        mode=body.mode,
        read_tool=body.read_tool,
        instructions=body.instructions,
        allow_agent_actors=body.allow_agent_actors,
    )


@router.delete("/playbooks/{kind}")
def delete_playbook(kind: str, request: Request) -> dict[str, Any]:
    ctx = need_scope(request, FULL_SCOPES)
    return _desk(request).delete_playbook(ctx, kind)


# ---------------------------------------------------------------- webhooks & settings


@router.get("/webhooks")
def list_webhooks(request: Request) -> dict[str, Any]:
    need_scope(request, FULL_SCOPES)
    return _desk(request).list_webhooks()


@router.post("/webhooks", status_code=201)
def create_webhook(body: WebhookIn, request: Request) -> dict[str, Any]:
    ctx = need_session(request)
    return _desk(request).create_webhook(ctx, body.model_dump())


@router.patch("/webhooks/{webhook_id}")
def patch_webhook(webhook_id: int, body: WebhookPatch, request: Request) -> dict[str, Any]:
    ctx = need_session(request)
    return _desk(request).update_webhook(ctx, webhook_id, body.model_dump(exclude_unset=True))


@router.delete("/webhooks/{webhook_id}")
def delete_webhook(webhook_id: int, request: Request) -> dict[str, Any]:
    ctx = need_session(request)
    return _desk(request).delete_webhook(ctx, webhook_id)


@router.post("/webhooks/{webhook_id}/test")
def test_webhook(webhook_id: int, request: Request) -> dict[str, Any]:
    need_session(request)
    return _desk(request).test_webhook(webhook_id)


@router.get("/webhooks/{webhook_id}/deliveries")
def list_deliveries(webhook_id: int, request: Request, limit: int = 30) -> dict[str, Any]:
    need_session(request)
    return _desk(request).list_deliveries(webhook_id, limit)


@router.get("/settings")
def get_settings(request: Request) -> dict[str, Any]:
    need_session(request)
    return _desk(request).get_settings()


@router.patch("/settings")
def patch_settings(body: SettingsPatch, request: Request) -> dict[str, Any]:
    ctx = need_session(request)
    patch = body.model_dump(exclude_unset=True)
    return _desk(request).patch_settings(ctx, patch)


@router.post("/settings/mail/test")
def test_mail(request: Request) -> dict[str, Any]:
    need_session(request)
    return _desk(request).mail.test()


# ---------------------------------------------------------------- SSE live stream


@router.get("/stream")
async def stream(request: Request) -> StreamingResponse:
    ctx = await asyncio.to_thread(need_scope, request, READ_SCOPES)
    token_id = int(ctx.token["id"])
    still_valid = request.app.state.auth.still_valid
    bus = request.app.state.bus
    desk = _desk(request)
    q = bus.subscribe()

    async def gen():  # type: ignore[no-untyped-def]
        try:
            ov = await asyncio.to_thread(desk.overview)
            hello = {
                "type": "hello",
                "id": 0,
                "open_total": ov["open_total"],
                "claimed_total": ov["claimed_total"],
                "needs_me_total": ov["needs_me_total"],
                "stuck_total": ov["stuck_total"],
                "new_kinds_count": ov["new_kinds_count"],
            }
            yield f"data: {json.dumps(hello, separators=(',', ':'))}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=KEEP_ALIVE_S)
                    frame = f"data: {json.dumps(ev, separators=(',', ':'))}\n\n"
                except asyncio.TimeoutError:
                    frame = ": ping\n\n"
                if not await asyncio.to_thread(still_valid, token_id):
                    break
                yield frame
        finally:
            bus.unsubscribe(q)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
