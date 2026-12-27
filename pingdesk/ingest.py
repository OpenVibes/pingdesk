"""Alert validation, credential isolation, idempotency and folding."""

from __future__ import annotations

import re
from typing import Any, Callable

from . import admin as adm
from . import changes as chg
from .bus import Bus
from .db import DB, Invalid, jdump
from .deps import Ctx
from .times import parse_iso
from .webhooks import PRIORITY_RANK, WebhookRunner

KEY_RE = re.compile(r"^\S{1,128}$")
ACTOR_TYPES = ("me", "agent", "app")
ACTOR_VIAS = ("web", "phone", "api", "mcp", "system")
NEEDS_VALUES = ("agent", "info")
PRIORITIES = ("urgent", "normal", "low")


def validate_alert(raw: Any, ctx: Ctx, tz: str, now: float) -> tuple[str, str, dict[str, Any]]:
    if not isinstance(raw, dict):
        raise Invalid("Alert must be a JSON object.")
    try:
        jdump(raw).encode("utf-8")
    except (ValueError, RecursionError) as e:
        raise Invalid("The alert holds text that can't be stored, such as half an emoji.") from e
    key = str(raw.get("key") or "").strip()
    if not KEY_RE.match(key):
        raise Invalid("key is required (1–128 non-whitespace chars).")
    app = str(raw.get("app") or "").strip().lower()
    if not adm.APP_RE.match(app):
        raise Invalid("app must be 1–40 lowercase letters, digits, hyphens, or underscores.")
    if ctx.app_scope and ctx.app_scope != app:
        raise Invalid(f"Key is restricted to app '{ctx.app_scope}'.")
    kind, kind_app = adm.validate_kind(str(raw.get("kind") or ""))
    if kind_app != app:
        raise Invalid(f"kind '{kind}' must start with '{app}.'.")
    obj = str(raw.get("object") or "").strip()
    if len(obj) > 128:
        raise Invalid("object must be at most 128 characters.")
    summary = str(raw.get("summary") or "").strip()
    if not 1 <= len(summary) <= 200:
        raise Invalid("summary must be 1–200 characters.")
    actor = raw.get("actor")
    if not isinstance(actor, dict):
        raise Invalid("actor must be an object with type, name, and via.")
    atype = str(actor.get("type") or "").strip().lower()
    aname = str(actor.get("name") or "").strip()
    avia = str(actor.get("via") or "").strip().lower()
    if atype not in ACTOR_TYPES:
        raise Invalid("actor.type must be me, agent, or app.")
    if not 1 <= len(aname) <= 60:
        raise Invalid("actor.name must be 1–60 characters.")
    if avia not in ACTOR_VIAS:
        raise Invalid("actor.via must be web, phone, api, mcp, or system.")
    needs = str(raw.get("needs") or "").strip().lower()
    if needs not in NEEDS_VALUES:
        raise Invalid("needs must be agent or info.")
    priority = str(raw.get("priority") or "normal").strip().lower()
    if priority not in PRIORITIES:
        raise Invalid("priority must be urgent, normal, or low.")
    fetch = raw.get("fetch")
    fetch_json: str | None = None
    if fetch is not None:
        if not isinstance(fetch, dict):
            raise Invalid("fetch must be null or {tool, arguments}.")
        tool = str(fetch.get("tool") or "").strip()
        args = fetch.get("arguments")
        if not 1 <= len(tool) <= 80:
            raise Invalid("fetch.tool must be 1–80 characters.")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            raise Invalid("fetch.arguments must be a JSON object.")
        encoded = jdump({"tool": tool, "arguments": args})
        if len(encoded.encode("utf-8")) > 4096:
            raise Invalid("fetch must be at most 4 KB.")
        fetch_json = encoded
    # A sender's clock may run ahead; a time in the future would hide every later change.
    at_ts = min(parse_iso(raw["at"], tz), now) if raw.get("at") not in (None, "") else now

    # Only an owner session or a post key pinned to `app` may speak for the owner. Other keys are isolated
    # under `key:<id>` as an agent, so their work stays `info` unless the playbook allows agent actors.
    trusted_app_sender = ctx.is_session or (ctx.scope == "post" and ctx.app_scope == app)
    if trusted_app_sender:
        dedup_scope = f"app:{app}"
    else:
        dedup_scope = f"key:{ctx.token['id']}"
        atype = "agent"
        aname = ctx.actor_name[:60]
        avia = ctx.via if ctx.via in ACTOR_VIAS else "api"

    return dedup_scope, key, {
        "key": key,
        "app": app,
        "kind": kind,
        "object": obj,
        "summary": summary,
        "actor_type": atype,
        "actor_name": aname,
        "actor_via": avia,
        "needs": needs,
        "priority": priority,
        "fetch_json": fetch_json,
        "at": at_ts,
    }


def ingest_batch(
    db: DB,
    bus: Bus,
    webhooks: WebhookRunner,
    cfg: dict[str, Any],
    now: float,
    ctx: Ctx,
    items: list[Any],
    on_work: Callable[[], None] | None = None,
) -> dict[str, Any]:
    if not items or len(items) > 100:
        raise Invalid("Send between 1 and 100 alerts per request.")
    tz, fold_s, public_url = cfg["tz"], cfg["fold_seconds"], cfg["public_url"]
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    deliveries_queued = False

    with db.tx():
        for raw in items:
            raw_key = str(raw.get("key") or "").strip() if isinstance(raw, dict) else ""
            raw_key = raw_key.encode("utf-8", "replace").decode("utf-8")
            raw_app = str(raw.get("app") or "").strip().lower() if isinstance(raw, dict) else ""
            try:
                dedup_scope, key, a = validate_alert(raw, ctx, tz, now)
            except Invalid as e:
                rejected.append({"key": raw_key, "error": e.detail})
                rec_app = raw_app if adm.APP_RE.match(raw_app) else (ctx.app_scope or "unknown")
                db.x(
                    "INSERT INTO ingest_rejections(app, key_id, alert_key, error, at) VALUES(?, ?, ?, ?, ?)",
                    (rec_app, ctx.key_id, raw_key[:128], e.detail[:500], now),
                )
                continue

            seen = db.one(
                "SELECT alert_id, folded FROM alert_keys WHERE dedup_scope=? AND key=?",
                (dedup_scope, key),
            )
            if seen:
                accepted.append({"key": key, "id": int(seen["alert_id"]), "folded": bool(seen["folded"])})
                continue

            pb = db.one("SELECT * FROM playbooks WHERE kind=?", (a["kind"],))
            eff_needs = a["needs"]
            if pb and pb["mode"] == "info":
                eff_needs = "info"
            elif eff_needs == "agent" and a["actor_type"] != "me":
                if not (pb and pb["allow_agent_actors"]):
                    eff_needs = "info"
            target_status = "open" if eff_needs == "agent" else "info"

            folded_row: dict[str, Any] | None = None
            if a["object"] and fold_s > 0:
                cand = db.one(
                    "SELECT * FROM alerts a WHERE app=? AND object=? AND kind=? AND needs=? AND last_seen_at >= ? "
                    "AND EXISTS (SELECT 1 FROM alert_keys k WHERE k.alert_id=a.id AND k.dedup_scope=? AND k.folded=0) "
                    "ORDER BY last_seen_at DESC, id DESC LIMIT 1",
                    (a["app"], a["object"], a["kind"], eff_needs, now - fold_s, dedup_scope),
                )
                # An answered alert keeps its own text: the owner's answer belongs to that request only.
                if cand and cand["status"] == target_status and cand["answered_at"] is None:
                    folded_row = cand

            if folded_row is not None:
                aid = int(folded_row["id"])
                old_prio = folded_row["priority"]
                new_prio = a["priority"] if PRIORITY_RANK[a["priority"]] > PRIORITY_RANK[old_prio] else old_prio
                new_first = min(float(folded_row["first_at"]), a["at"])
                old_last = min(float(folded_row["last_at"]), float(folded_row["last_seen_at"]))
                new_last = max(old_last, a["at"])
                is_newer = a["at"] >= old_last
                summary = a["summary"] if is_newer else folded_row["summary"]
                atype = a["actor_type"] if is_newer else folded_row["actor_type"]
                aname = a["actor_name"] if is_newer else folded_row["actor_name"]
                avia = a["actor_via"] if is_newer else folded_row["actor_via"]
                new_fetch = (
                    (a["fetch_json"] if a["fetch_json"] is not None else folded_row["fetch_json"])
                    if is_newer
                    else folded_row["fetch_json"]
                )
                reset_stuck = bool(folded_row.get("stuck")) and a["actor_type"] == "me"
                if reset_stuck:
                    db.x(
                        "UPDATE alerts SET revision=revision+1, count=count+1, summary=?, actor_type=?, "
                        "actor_name=?, actor_via=?, priority=?, fetch_json=?, first_at=?, last_at=?, "
                        "last_seen_at=?, last_lease_id=NULL, last_lease_token_id=NULL, last_lease_revision=NULL, "
                        "failed_count=0, release_count=0, expired_count=0, stuck=0, last_release_reason='', "
                        "last_failure_reason='', available_at=NULL, stuck_mail_due_at=NULL, updated_at=? WHERE id=?",
                        (summary, atype, aname, avia, new_prio, new_fetch, new_first, new_last, now, now, aid),
                    )
                else:
                    db.x(
                        "UPDATE alerts SET revision=revision+1, count=count+1, summary=?, actor_type=?, "
                        "actor_name=?, actor_via=?, priority=?, fetch_json=?, first_at=?, last_at=?, "
                        "last_seen_at=?, last_lease_id=NULL, last_lease_token_id=NULL, last_lease_revision=NULL, "
                        "updated_at=? WHERE id=?",
                        (summary, atype, aname, avia, new_prio, new_fetch, new_first, new_last, now, now, aid),
                    )
                db.x(
                    "INSERT INTO alert_keys(dedup_scope, key, alert_id, folded, seen_at) VALUES(?, ?, ?, 1, ?)",
                    (dedup_scope, key, aid, now),
                )
                if target_status == "open" and PRIORITY_RANK[new_prio] > PRIORITY_RANK[old_prio]:
                    updated_row = db.one("SELECT * FROM alerts WHERE id=?", (aid,))
                    assert updated_row is not None
                    if webhooks.enqueue_for_alert(updated_row, public_url):
                        deliveries_queued = True
                chg.alert(db, now, chg.actor_of(ctx), "updated", aid, a["kind"], "Posted again")
                accepted.append({"key": key, "id": aid, "folded": True})
                events.append({"type": "alert.folded", "id": aid, "app": a["app"], "kind": a["kind"]})
            else:
                aid = int(
                    db.x(
                        "INSERT INTO alerts(revision, key, app, kind, object, summary, actor_type, actor_name, "
                        "actor_via, needs, priority, fetch_json, status, count, first_at, last_at, "
                        "first_seen_at, last_seen_at, created_at, updated_at) "
                        "VALUES(1,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?,?,?,?,?)",
                        (
                            key,
                            a["app"],
                            a["kind"],
                            a["object"],
                            a["summary"],
                            a["actor_type"],
                            a["actor_name"],
                            a["actor_via"],
                            eff_needs,
                            a["priority"],
                            a["fetch_json"],
                            target_status,
                            a["at"],
                            a["at"],
                            now,
                            now,
                            now,
                            now,
                        ),
                    ).lastrowid
                )
                db.x(
                    "INSERT INTO alert_keys(dedup_scope, key, alert_id, folded, seen_at) VALUES(?, ?, ?, 0, ?)",
                    (dedup_scope, key, aid, now),
                )
                if target_status == "open":
                    new_row = db.one("SELECT * FROM alerts WHERE id=?", (aid,))
                    assert new_row is not None
                    if webhooks.enqueue_for_alert(new_row, public_url):
                        deliveries_queued = True
                chg.app_seen(db, now, chg.actor_of(ctx), a["app"], "Its first alert")
                chg.alert(db, now, chg.actor_of(ctx), "created", aid, a["kind"],
                          "Posted, waits for an agent" if target_status == "open" else "Posted as information")
                accepted.append({"key": key, "id": aid, "folded": False})
                events.append({"type": "alert.created", "id": aid, "app": a["app"], "kind": a["kind"]})

    for ev in events:
        bus.publish(ev)
    if deliveries_queued and on_work is not None:
        on_work()
    return {"accepted": accepted, "rejected": rejected}
