"""Playbooks, webhooks, settings, changes audit log and object serializers."""

from __future__ import annotations

import base64
import json
import re
from typing import Any

import httpx

from .db import DB, Invalid, NotFound, Vault, jload
from .deps import Ctx
from .times import fmt_ts, origin_of, parse_bound, zone

APP_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
KIND_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*(\.[a-z0-9][a-z0-9_-]*){2,3}$")
WH_KIND_RE = re.compile(r"^(\*|[a-z0-9][a-z0-9_-]{0,39}\.\*|[a-z0-9][a-z0-9_-]*(\.[a-z0-9][a-z0-9_-]*){2,3})$")
READ_TOOL_RE = re.compile(r"^[a-z0-9_.-]{0,80}$")
DEFAULT_READ_PREFIXES = ("get_", "list_", "read_", "search_")


def validate_kind(kind: str) -> tuple[str, str]:
    k = (kind or "").strip().lower()
    if len(k) > 100 or not KIND_RE.match(k):
        raise Invalid("Kind must be <app>.<object>.<event> in lowercase (e.g. renewloft.entry.created).")
    return k, k.split(".", 1)[0]


def validate_wh_kind(kind: str) -> str:
    k = (kind or "").strip().lower()
    if len(k) > 100 or not WH_KIND_RE.match(k):
        raise Invalid("Webhook kind must be an exact kind, <app>.*, or *.")
    return k


def validate_read_tool(value: str | None) -> str:
    rt = (value or "").strip()
    if not READ_TOOL_RE.match(rt):
        raise Invalid("read_tool must be at most 80 lowercase letters, digits, dots, hyphens, or underscores.")
    return rt


def validate_http_url(url: str, label: str = "URL") -> tuple[str, str]:
    u = (url or "").strip()
    if not u or len(u) > 500:
        raise Invalid(f"{label} must be 1–500 characters.")
    org = origin_of(u)
    if not org:
        raise Invalid(f"{label} must start with http:// or https:// and include a host.")
    try:
        usable = not any(ch.isspace() for ch in u) and bool(httpx.URL(u).host)
    except (httpx.InvalidURL, ValueError):
        usable = False
    if not usable:
        raise Invalid(f"{label} has a space or a character that addresses can't hold. Paste it again.")
    return u, org


def validate_secret(value: str, label: str) -> str:
    """Tokens travel in an HTTP header, which only holds plain ASCII."""
    v = (value or "").strip()
    if any(not "!" <= ch <= "~" for ch in v):
        raise Invalid(f"{label} has a space or a character that can't be sent, such as a long dash. Paste it again.")
    return v


def encode_cursor(ts_val: float, row_id: int) -> str:
    raw = json.dumps([ts_val, row_id], separators=(",", ":")).encode("ascii")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(cursor: str | None) -> tuple[float, int] | None:
    if not cursor:
        return None
    try:
        pad = "=" * (-len(cursor) % 4)
        arr = json.loads(base64.urlsafe_b64decode(cursor + pad).decode("ascii"))
        if not isinstance(arr, list) or len(arr) != 2:
            raise ValueError("bad shape")
        return float(arr[0]), int(arr[1])
    except Exception as e:
        raise Invalid("Invalid cursor.") from e


def filter_fetch(fetch_raw: Any, playbook: dict[str, Any] | None) -> tuple[dict[str, Any] | None, bool]:
    """Allow fetch only if tool matches playbook.read_tool, or (when unset) starts with a read prefix."""
    if not isinstance(fetch_raw, dict):
        return None, False
    tool = str(fetch_raw.get("tool") or "").strip()
    if not tool:
        return None, False
    read_tool = str((playbook or {}).get("read_tool") or "").strip()
    allowed = (tool == read_tool) if read_tool else tool.startswith(DEFAULT_READ_PREFIXES)
    if not allowed:
        return None, True
    return fetch_raw, False


def alert_out(
    row: dict[str, Any],
    tz: str,
    *,
    playbook: dict[str, Any] | None = None,
    include_lease_id: bool = False,
) -> dict[str, Any]:
    fetch_val, fetch_blocked = filter_fetch(jload(row.get("fetch_json")), playbook)
    out: dict[str, Any] = {
        "id": int(row["id"]),
        "revision": int(row["revision"]),
        "key": row["key"],
        "app": row["app"],
        "kind": row["kind"],
        "object": row["object"],
        "summary": row["summary"],
        "actor": {"type": row["actor_type"], "name": row["actor_name"], "via": row["actor_via"]},
        "needs": row["needs"],
        "priority": row["priority"],
        "fetch": fetch_val,
        "fetch_blocked": fetch_blocked,
        "status": row["status"],
        "count": int(row["count"]),
        "first_at": fmt_ts(row["first_at"], tz),
        "last_at": fmt_ts(row["last_at"], tz),
        "claimed_by": row["claimed_by"],
        "claimed_at": fmt_ts(row["claimed_at"], tz),
        "lease_until": fmt_ts(row["lease_until"], tz),
        "note": row["note"],
        "question": row["question"],
        "details": row["details"],
        "answer": row.get("answer") or "",
        "answered_at": fmt_ts(row.get("answered_at"), tz),
        "release_count": int(row["release_count"]),
        "last_release_reason": row["last_release_reason"],
        "last_failure_reason": row["last_failure_reason"],
        "expired_count": int(row["expired_count"]),
        "failed_count": int(row.get("failed_count") or 0),
        "stuck": bool(row.get("stuck")),
        "available_at": fmt_ts(row["available_at"], tz),
        "mail_id": row["mail_id"],
        "mail_status": row["mail_status"],
        "mail_error": row["mail_error"],
        "stuck_mail_status": row.get("stuck_mail_status") or "none",
        "resolved_by": row["resolved_by"],
        "resolved_at": fmt_ts(row["resolved_at"], tz),
        "created_at": fmt_ts(row["created_at"], tz),
        "updated_at": fmt_ts(row["updated_at"], tz),
    }
    if include_lease_id:
        out["lease_id"] = row["lease_id"]
    return out


def playbook_out(row: dict[str, Any], tz: str) -> dict[str, Any]:
    return {
        "kind": row["kind"],
        "app": row["app"],
        "mode": row["mode"],
        "read_tool": row.get("read_tool") or "",
        "instructions": row["instructions"],
        "allow_agent_actors": bool(row["allow_agent_actors"]),
        "created_at": fmt_ts(row["created_at"], tz),
        "updated_at": fmt_ts(row["updated_at"], tz),
    }


def webhook_out(row: dict[str, Any], tz: str) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "name": row["name"],
        "kind": row["kind"],
        "min_priority": row["min_priority"],
        "origin": row["origin"],
        "has_url": bool(row.get("url_enc")),
        "has_token": bool(row.get("token_enc")),
        "token_last4": row.get("token_last4") or "",
        "enabled": bool(row["enabled"]),
        "last_status": row["last_status"],
        "last_http": row["last_http"],
        "last_error": row["last_error"],
        "last_fired_at": fmt_ts(row["last_fired_at"], tz),
        "consecutive_failures": int(row["consecutive_failures"]),
        "created_at": fmt_ts(row["created_at"], tz),
        "updated_at": fmt_ts(row["updated_at"], tz),
    }


def delivery_out(row: dict[str, Any], tz: str) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "webhook_id": int(row["webhook_id"]),
        "webhook_name": row.get("webhook_name") or "",
        "alert_id": int(row["alert_id"]),
        "status": row["status"],
        "attempts": int(row["attempts"]),
        "http_status": row["http_status"],
        "error": row["error"],
        "next_try_at": fmt_ts(row["next_try_at"], tz),
        "created_at": fmt_ts(row["created_at"], tz),
        "finished_at": fmt_ts(row["finished_at"], tz),
    }


def change_out(row: dict[str, Any], tz: str) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "at": fmt_ts(row["at"], tz),
        "kind": row["kind"],
        "object": row["object"],
        "title": row["title"],
        "actor": {"type": row["actor_type"], "name": row["actor_name"], "via": row["actor_via"]},
        "summary": row["summary"],
    }


def record_change(db: DB, now: float, ctx: Ctx, kind: str, obj: str, title: str, summary: str) -> None:
    db.x(
        "INSERT INTO changes(at, kind, object, title, actor_type, actor_name, actor_via, summary) "
        "VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
        (now, kind, obj[:128], title[:128], ctx.actor_type, ctx.actor_name[:60], ctx.via, summary[:200]),
    )


def record_tombstone(db: DB, now: float, kind: str, obj_id: str, title: str, by_name: str) -> None:
    db.x(
        "INSERT INTO tombstones(kind, object_id, title, deleted_at, by_name) VALUES(?, ?, ?, ?, ?)",
        (kind, obj_id[:128], title[:128], now, by_name[:60]),
    )


def new_kinds_list(db: DB, tz: str) -> list[dict[str, Any]]:
    rows = db.q(
        """
        SELECT a.kind, a.app, COUNT(*) AS open_count,
               MIN(a.first_seen_at) AS first_seen_at,
               MAX(a.last_seen_at) AS last_seen_at,
               (SELECT a2.summary FROM alerts a2
                WHERE a2.kind = a.kind AND a2.status = 'open'
                ORDER BY a2.last_seen_at DESC, a2.id DESC LIMIT 1) AS sample_summary
        FROM alerts a
        LEFT JOIN playbooks p ON p.kind = a.kind
        WHERE a.status = 'open' AND p.kind IS NULL
        GROUP BY a.kind, a.app
        ORDER BY last_seen_at DESC, a.kind ASC
        """
    )
    return [
        {
            "kind": r["kind"],
            "app": r["app"],
            "open_count": int(r["open_count"]),
            "sample_summary": r["sample_summary"] or "",
            "first_seen_at": fmt_ts(r["first_seen_at"], tz),
            "last_seen_at": fmt_ts(r["last_seen_at"], tz),
        }
        for r in rows
    ]


def list_changes(
    db: DB,
    tz: str,
    now: float,
    *,
    from_s: str | None = None,
    to_s: str | None = None,
    kinds: str | None = None,
    actor: str | None = None,
    limit: int = 50,
    cursor: str | None = None,
) -> dict[str, Any]:
    lim = max(1, min(100, int(limit)))
    where: list[str] = []
    args: list[Any] = []
    lo = parse_bound(from_s, end=False, tz=tz, now=now)
    hi = parse_bound(to_s, end=True, tz=tz, now=now)
    if lo is not None:
        where.append("at >= ?")
        args.append(lo)
    if hi is not None:
        where.append("at <= ?")
        args.append(hi)
    if kinds:
        ks = [k.strip() for k in kinds.split(",") if k.strip()]
        if ks:
            where.append(f"kind IN ({','.join('?' * len(ks))})")
            args.extend(ks)
    if actor:
        where.append("(actor_type=? OR actor_name=?)")
        args.extend([actor.strip(), actor.strip()])
    cur = decode_cursor(cursor)
    if cur is not None:
        where.append("(at < ? OR (at = ? AND id < ?))")
        args.extend([cur[0], cur[0], cur[1]])
    sql = "SELECT * FROM changes" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY at DESC, id DESC LIMIT ?"
    rows = db.q(sql, (*args, lim + 1))
    nxt = None
    if len(rows) > lim:
        rows = rows[:lim]
        nxt = encode_cursor(float(rows[-1]["at"]), int(rows[-1]["id"]))
    return {"changes": [change_out(r, tz) for r in rows], "next_cursor": nxt}


def validate_settings_patch(patch: dict[str, Any], cur: dict[str, Any]) -> dict[str, Any]:
    out = dict(cur)
    if "tz" in patch and patch["tz"] is not None:
        tz_name = str(patch["tz"]).strip()
        zone(tz_name)
        out["tz"] = tz_name
    if "fold_seconds" in patch and patch["fold_seconds"] is not None:
        v = int(patch["fold_seconds"])
        if not 0 <= v <= 86400:
            raise Invalid("fold_seconds must be between 0 and 86400.")
        out["fold_seconds"] = v
    if "default_lease_seconds" in patch and patch["default_lease_seconds"] is not None:
        v = int(patch["default_lease_seconds"])
        if not 60 <= v <= 3600:
            raise Invalid("default_lease_seconds must be between 60 and 3600.")
        out["default_lease_seconds"] = v
    if "retention_days" in patch and patch["retention_days"] is not None:
        v = int(patch["retention_days"])
        if not 1 <= v <= 3650:
            raise Invalid("retention_days must be between 1 and 3650.")
        out["retention_days"] = v
    if "public_url" in patch and patch["public_url"] is not None:
        u = str(patch["public_url"]).strip().rstrip("/")
        if u:
            validate_http_url(u, "Public URL")
        out["public_url"] = u
    return out


def create_or_update_webhook(
    db: DB,
    vault: Vault,
    now: float,
    data: dict[str, Any],
    existing: dict[str, Any] | None = None,
) -> dict[str, Any]:
    name = str(
        data["name"] if "name" in data and data["name"] is not None else (existing["name"] if existing else "")
    ).strip()
    if not 1 <= len(name) <= 80:
        raise Invalid("Webhook name must be 1–80 characters.")
    kind_raw = data["kind"] if "kind" in data and data["kind"] is not None else (existing["kind"] if existing else "")
    kind = validate_wh_kind(str(kind_raw))
    min_p = str(
        data["min_priority"]
        if "min_priority" in data and data["min_priority"] is not None
        else (existing["min_priority"] if existing else "normal")
    ).strip().lower()
    if min_p not in ("low", "normal", "urgent"):
        raise Invalid("min_priority must be low, normal, or urgent.")

    origin_changed = False
    if "url" in data and data["url"] is not None:
        raw_url, new_origin = validate_http_url(str(data["url"]), "Target URL")
        url_enc = vault.lock(raw_url)
        assert url_enc is not None
        if existing is not None and new_origin != existing["origin"]:
            origin_changed = True
    elif existing is not None:
        new_origin = existing["origin"]
        url_enc = existing["url_enc"]
    else:
        raise Invalid("Target URL is required.")

    enabled = bool(
        data["enabled"]
        if "enabled" in data and data["enabled"] is not None
        else (existing["enabled"] if existing else True)
    )
    token_enc = existing["token_enc"] if existing else None
    token_last4 = existing["token_last4"] if existing else ""

    if "bearer_token" in data and data["bearer_token"] is not None:
        raw_tok = validate_secret(str(data["bearer_token"]), "The bearer token")
        if raw_tok == "":
            token_enc, token_last4 = None, ""
        else:
            token_enc, token_last4 = vault.lock(raw_tok), raw_tok[-4:]
    elif origin_changed:
        # Changing the destination origin clears retained credentials.
        token_enc, token_last4 = None, ""

    if existing is None:
        wid = int(
            db.x(
                "INSERT INTO webhooks(name, kind, min_priority, origin, url_enc, token_enc, token_last4, enabled, "
                "created_at, updated_at) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (name, kind, min_p, new_origin, url_enc, token_enc, token_last4, int(enabled), now, now),
            ).lastrowid
        )
    else:
        wid = int(existing["id"])
        db.x(
            "UPDATE webhooks SET name=?, kind=?, min_priority=?, origin=?, url_enc=?, token_enc=?, token_last4=?, "
            "enabled=?, updated_at=? WHERE id=?",
            (name, kind, min_p, new_origin, url_enc, token_enc, token_last4, int(enabled), now, wid),
        )
        if origin_changed:
            db.x(
                "UPDATE webhook_deliveries SET status='skipped', next_try_at=NULL, finished_at=? "
                "WHERE webhook_id=? AND status='pending'",
                (now, wid),
            )

    row = db.one("SELECT * FROM webhooks WHERE id=?", (wid,))
    if not row:
        raise NotFound("Webhook not found.")
    return row
