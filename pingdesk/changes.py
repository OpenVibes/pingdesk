"""`changes`: what was made, changed and deleted here, in the words of docs/CHANGES.md.

A line about an alert carries its kind and never its text, a note, a question or an answer: that is untrusted data, or
somebody's own words. Looking, an empty claim and `renew` leave no line.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from . import NAME, SLUG, timewords
from .db import DB, Invalid
from .times import fmt_ts, zone

if TYPE_CHECKING:
    from .deps import Ctx

KEPT_DAYS = 30  # how long something that was deleted stays known
Actor = tuple[str, str, str]  # type, name, via
ITSELF: Actor = ("app", NAME, "system")
NOBODY: Actor = ("", "", "")  # an older version didn't write down who it was
# The first sentence of each event stands in for what 0.1.1 kept there: the note somebody typed.
SAID = {
    "dismissed": ("Dismissed",),
    "reopened": ("Opened again", "Answered and opened again"),
}


def actor_of(ctx: Ctx) -> Actor:
    return ctx.actor_type, ctx.actor_name, ctx.via


def record(db: DB, now: float, actor: Actor, kind: str, obj: str, title: str, summary: str) -> None:
    """One line. Call it inside the transaction of the change itself."""
    db.x(
        "INSERT INTO changes(at, kind, object, title, actor_type, actor_name, actor_via, summary) "
        "VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
        (now, f"{SLUG}.{kind}", obj[:128], title[:128], actor[0], actor[1][:60], actor[2], summary[:200]),
    )


def alert(db: DB, now: float, actor: Actor, event: str, alert_id: int, kind: str, summary: str) -> None:
    record(db, now, actor, f"alert.{event}", f"alert:{alert_id}", kind, summary)


def app_seen(db: DB, now: float, actor: Actor, app: str, summary: str) -> None:
    """The first alert or key of an app is what adds it."""
    if not db.val("SELECT 1 FROM changes WHERE object=? AND kind=?", (f"app:{app}", f"{SLUG}.app.created")):
        record(db, now, actor, "app.created", f"app:{app}", app, summary)


# ------------------------------------------------------------ reading


def wanted(kinds: str | list[str] | None) -> list[str]:
    """`alert`, `alert.resolved` or `pingdesk.alert`, as a list or with commas between them."""
    given = [kinds] if isinstance(kinds, str) else kinds or []
    clean = [k.strip().lower() for part in given for k in str(part).split(",") if k.strip()]
    return [SLUG if k == SLUG else f"{SLUG}.{k.removeprefix(SLUG + '.')}" for k in clean]


def out(row: dict[str, Any], tz: str) -> dict[str, Any]:
    summary, event = row["summary"], row["kind"].removeprefix(f"{SLUG}.alert.")
    if event in SAID and summary not in SAID[event]:
        summary = SAID[event][0]
    return {
        "id": int(row["id"]),
        "at": fmt_ts(row["at"], tz),
        "kind": row["kind"],
        "object": row["object"],
        "title": row["title"],
        "actor": {"type": row["actor_type"], "name": row["actor_name"], "via": row["actor_via"]},
        "summary": summary,
    }


def bounds(start: str | None, end: str | None, tz: str, now: float) -> tuple[float | None, float | None]:
    """`from` and `to` as docs/CHANGES.md reads them; `now` works as well, as everywhere in Pingdesk."""
    if str(start or "").strip().lower() == "now":
        start = timewords.iso(now, zone(tz))
    if str(end or "").strip().lower() == "now":
        end = timewords.iso(now, zone(tz))
    try:
        return timewords.span(start, end, zone(tz), now)
    except timewords.BadTime as e:
        raise Invalid(str(e)) from None


def listing(
    db: DB,
    tz: str,
    now: float,
    *,
    from_s: str | None = None,
    to_s: str | None = None,
    kinds: str | list[str] | None = None,
    actor: str | None = None,
    limit: int = 50,
    cursor: str | None = None,
) -> dict[str, Any]:
    from .admin import decode_cursor, encode_cursor  # admin writes lines too

    lim = max(1, min(200, int(limit)))
    # Upkeep takes old deletions away; until it has run they must not be told either.
    where = ["NOT (kind LIKE '%.deleted' AND at < ?)"]
    args: list[Any] = [now - KEPT_DAYS * 86400]
    lo, hi = bounds(from_s, to_s, tz, now)
    if lo is not None:
        where.append("at >= ?")
        args.append(lo)
    if hi is not None:
        where.append("at < ?")
        args.append(hi)
    names = wanted(kinds)
    if names:
        where.append("(" + " OR ".join("substr(kind || '.', 1, ?) = ?" for _ in names) + ")")
        args += [x for k in names for x in (len(k) + 1, k + ".")]
    if actor and actor.strip():
        where.append("(actor_type = ? OR lower(actor_name) = lower(?))")
        args += [actor.strip().lower(), actor.strip()]
    cur = decode_cursor(cursor)
    if cur is not None:
        where.append("(at < ? OR (at = ? AND id < ?))")
        args += [cur[0], cur[0], cur[1]]
    rows = db.q(f"SELECT * FROM changes WHERE {' AND '.join(where)} ORDER BY at DESC, id DESC LIMIT ?", (*args, lim + 1))
    more = encode_cursor(float(rows[lim - 1]["at"]), int(rows[lim - 1]["id"])) if len(rows) > lim else None
    return {"changes": [out(r, tz) for r in rows[:lim]], "next_cursor": more}


# ------------------------------------------------------------ upkeep


def fill(db: DB) -> None:
    """Lines for what an older version did, at start: alerts posted and resolved, keys, apps. It says what it can tell."""
    put = "INSERT INTO changes(at, kind, object, title, actor_type, actor_name, actor_via, summary) "
    none = "NOT EXISTS (SELECT 1 FROM changes c WHERE c.object = {} AND c.kind = '" + SLUG + ".{}'{})"
    no_alert, no_key = none.format("'alert:' || a.id", "alert.created", ""), none.format("'key:' || t.id", "key.created", "")
    no_app = none.format("'app:' || s.app", "app.created", "")
    with db.tx():
        # Which key posted an alert is known when the key wasn't one of an app; otherwise it could have been the owner.
        db.x(
            put + f"SELECT a.created_at, '{SLUG}.alert.created', 'alert:' || a.id, a.kind, "
            "IIF(t.id IS NULL, '', 'agent'), COALESCE(t.name, ''), IIF(t.id IS NULL, '', a.actor_via), 'Posted' "
            "FROM alerts a LEFT JOIN alert_keys k ON k.alert_id = a.id AND k.folded = 0 "
            "LEFT JOIN tokens t ON k.dedup_scope = 'key:' || t.id AND t.kind = 'key' "
            f"WHERE {no_alert} GROUP BY a.id"
        )
        db.x(
            put + f"SELECT a.resolved_at, '{SLUG}.alert.resolved', 'alert:' || a.id, a.kind, '', COALESCE(a.resolved_by, ''), '', 'Resolved' "
            "FROM alerts a WHERE a.status = 'resolved' AND a.resolved_at IS NOT NULL AND "
            + none.format("'alert:' || a.id", "alert.resolved", " AND c.at = a.resolved_at")
        )
        db.x(
            put + f"SELECT t.created_at, '{SLUG}.key.created', 'key:' || t.id, t.name, '', '', '', 'New key, scope ' || t.scope "
            f"FROM tokens t WHERE t.kind = 'key' AND {no_key}"
        )
        db.x(
            put + f"SELECT MIN(s.at), '{SLUG}.app.created', 'app:' || s.app, s.app, '', '', '', 'First seen' FROM "
            "(SELECT app, created_at AS at FROM alerts UNION ALL "
            "SELECT app_scope, created_at FROM tokens WHERE kind = 'key' AND app_scope IS NOT NULL) s "
            f"WHERE {no_app} GROUP BY s.app"
        )


def prune(db: DB, now: float) -> int:
    """30 days after something was deleted, everything `changes` says about it goes as well."""
    old = now - KEPT_DAYS * 86400
    gone = db.x(
        "DELETE FROM changes WHERE id IN (SELECT c.id FROM changes d JOIN changes c ON c.object = d.object AND c.id <= d.id "
        "WHERE d.kind LIKE '%.deleted' AND d.at < ?)",
        (old,),
    ).rowcount
    # Alerts that an older version took away left no line of their own.
    gone += db.x(
        "DELETE FROM changes WHERE at < ? AND object LIKE 'alert:%' AND CAST(substr(object, 7) AS INTEGER) NOT IN (SELECT id FROM alerts) "
        "AND NOT EXISTS (SELECT 1 FROM changes d WHERE d.object = changes.object AND d.kind LIKE '%.deleted')",
        (old,),
    ).rowcount
    return int(gone)
