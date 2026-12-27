"""Read queries: overview, alert listing/search, detail, one-screen `since`, and apps summary."""

from __future__ import annotations

from typing import Any

from . import admin as adm
from . import timewords
from .db import DB, Invalid, NotFound
from .deps import Ctx
from .times import fmt_ts, one_line, parse_bound, safe_fts_query, zone

NEEDS_VALUES = ("agent", "info")
PRIORITIES = ("urgent", "normal", "low")
VALID_STATUSES = ("open", "claimed", "needs_me", "resolved", "dismissed", "info")


def _playbooks_for(db: DB, kinds: set[str]) -> dict[str, dict[str, Any]]:
    if not kinds:
        return {}
    ks = list(kinds)
    marks = ",".join("?" * len(ks))
    rows = db.q(f"SELECT * FROM playbooks WHERE kind IN ({marks})", ks)
    return {r["kind"]: r for r in rows}


def overview(db: DB, tz: str, now: float) -> dict[str, Any]:
    by_app_rows = db.q(
        """
        SELECT app,
               SUM(CASE WHEN status='open' THEN 1 ELSE 0 END) AS open,
               SUM(CASE WHEN status='claimed' THEN 1 ELSE 0 END) AS claimed,
               SUM(CASE WHEN status='needs_me' THEN 1 ELSE 0 END) AS needs_me,
               SUM(CASE WHEN status='open' AND priority='urgent' THEN 1 ELSE 0 END) AS urgent,
               MIN(CASE WHEN status='open' THEN first_seen_at END) AS oldest_open_at
        FROM alerts
        WHERE status IN ('open', 'claimed', 'needs_me')
        GROUP BY app
        ORDER BY urgent DESC, needs_me DESC, open DESC, app ASC
        """
    )
    claimed_rows = db.q(
        "SELECT id, app, kind, claimed_by, lease_until FROM alerts WHERE status='claimed' ORDER BY lease_until ASC"
    )
    stuck_rows = db.q(
        "SELECT id, app, kind, summary, last_failure_reason, last_release_reason FROM alerts "
        "WHERE status='open' AND stuck=1 ORDER BY updated_at DESC, id DESC LIMIT 20"
    )
    stuck_total = int(db.val("SELECT COUNT(*) FROM alerts WHERE status='open' AND stuck=1", default=0))
    new_kinds = adm.new_kinds_list(db, tz)
    open_total = sum(int(r["open"]) for r in by_app_rows)
    claimed_total = sum(int(r["claimed"]) for r in by_app_rows)
    needs_me_total = sum(int(r["needs_me"]) for r in by_app_rows)
    oldest_vals = [float(r["oldest_open_at"]) for r in by_app_rows if r["oldest_open_at"] is not None]
    return {
        "now": fmt_ts(now, tz),
        "open_total": open_total,
        "claimed_total": claimed_total,
        "needs_me_total": needs_me_total,
        "stuck_total": stuck_total,
        "new_kinds_count": len(new_kinds),
        "oldest_open_at": fmt_ts(min(oldest_vals), tz) if oldest_vals else None,
        "by_app": [
            {
                "app": r["app"],
                "open": int(r["open"]),
                "claimed": int(r["claimed"]),
                "needs_me": int(r["needs_me"]),
                "urgent": int(r["urgent"]),
                "oldest_open_at": fmt_ts(r["oldest_open_at"], tz),
            }
            for r in by_app_rows
        ],
        "claimed": [
            {
                "id": int(r["id"]),
                "app": r["app"],
                "kind": r["kind"],
                "claimed_by": r["claimed_by"],
                "lease_until": fmt_ts(r["lease_until"], tz),
            }
            for r in claimed_rows
        ],
        "stuck": [
            {
                "id": int(r["id"]),
                "app": r["app"],
                "kind": r["kind"],
                "summary": r["summary"],
                "reason": r["last_failure_reason"] or r["last_release_reason"] or "Lease expired without response.",
            }
            for r in stuck_rows
        ],
        "new_kinds": new_kinds,
    }


def _bound(value: str | None, *, end: bool, tz: str, now: float) -> float | None:
    """One end of a range, as `since` reads it, and besides that every word of docs/CHANGES.md."""
    try:
        return parse_bound(value, end=end, tz=tz, now=now)
    except Invalid:
        try:
            lo, hi = timewords.span(value, None, zone(tz), now) if not end else timewords.span(None, value, zone(tz), now)
        except timewords.BadTime as e:
            raise Invalid(str(e)) from None
        return hi - 0.001 if end and hi is not None else lo


def list_alerts(
    db: DB,
    tz: str,
    now: float,
    *,
    app: str | None = None,
    kind: str | None = None,
    status: str | None = None,
    needs: str | None = None,
    priority: str | None = None,
    actor_type: str | None = None,
    actor_name: str | None = None,
    actor: str | None = None,
    q: str | None = None,
    from_s: str | None = None,
    to_s: str | None = None,
    by: str = "updated",
    limit: int = 50,
    cursor: str | None = None,
) -> dict[str, Any]:
    if by not in ("created", "updated"):
        raise Invalid("by must be created or updated.")
    lim = max(1, min(100, int(limit)))
    col = "a.created_at" if by == "created" else "a.updated_at"
    where: list[str] = []
    args: list[Any] = []
    joins = ""

    if q and q.strip():
        fts = safe_fts_query(q)
        if fts:
            joins = " JOIN alerts_fts f ON f.rowid = a.id"
            where.append("alerts_fts MATCH ?")
            args.append(fts)
    if app:
        where.append("a.app=?")
        args.append(app.strip().lower())
    if kind:
        where.append("a.kind=?")
        args.append(kind.strip().lower())
    if status:
        sts = [s.strip().lower() for s in status.split(",") if s.strip()]
        bad = [s for s in sts if s not in VALID_STATUSES]
        if bad:
            raise Invalid(f"Unknown status: {', '.join(bad)}.")
        if sts:
            where.append(f"a.status IN ({','.join('?' * len(sts))})")
            args.extend(sts)
    if needs:
        if needs not in NEEDS_VALUES:
            raise Invalid("needs must be agent or info.")
        where.append("a.needs=?")
        args.append(needs)
    if priority:
        if priority not in PRIORITIES:
            raise Invalid("priority must be urgent, normal, or low.")
        where.append("a.priority=?")
        args.append(priority)
    if actor_type:
        where.append("a.actor_type=?")
        args.append(actor_type.strip().lower())
    if actor_name:
        where.append("a.actor_name=?")
        args.append(actor_name.strip())
    if actor:
        a_val = actor.strip()
        where.append("(a.actor_type=? OR a.actor_name=?)")
        args.extend([a_val.lower(), a_val])

    lo = _bound(from_s, end=False, tz=tz, now=now)
    hi = _bound(to_s, end=True, tz=tz, now=now)
    if lo is not None:
        where.append(f"{col} >= ?")
        args.append(lo)
    if hi is not None:
        where.append(f"{col} <= ?")
        args.append(hi)

    cur = adm.decode_cursor(cursor)
    if cur is not None:
        where.append(f"({col} < ? OR ({col} = ? AND a.id < ?))")
        args.extend([cur[0], cur[0], cur[1]])

    sql = (
        f"SELECT a.* FROM alerts a{joins}"
        + (" WHERE " + " AND ".join(where) if where else "")
        + f" ORDER BY {col} DESC, a.id DESC LIMIT ?"
    )
    rows = db.q(sql, (*args, lim + 1))
    nxt = None
    if len(rows) > lim:
        rows = rows[:lim]
        sort_k = "created_at" if by == "created" else "updated_at"
        nxt = adm.encode_cursor(float(rows[-1][sort_k]), int(rows[-1]["id"]))
    pbs = _playbooks_for(db, {r["kind"] for r in rows})
    total_open = int(db.val("SELECT COUNT(*) FROM alerts WHERE status='open'", default=0))
    return {
        "alerts": [adm.alert_out(r, tz, playbook=pbs.get(r["kind"])) for r in rows],
        "next_cursor": nxt,
        "total_open": total_open,
    }


def get_alert(db: DB, tz: str, alert_id: int) -> dict[str, Any]:
    r = db.one("SELECT * FROM alerts WHERE id=?", (alert_id,))
    if not r:
        raise NotFound("Alert not found.")
    pb = db.one("SELECT * FROM playbooks WHERE kind=?", (r["kind"],))
    dels = db.q(
        "SELECT d.*, w.name AS webhook_name FROM webhook_deliveries d "
        "LEFT JOIN webhooks w ON w.id = d.webhook_id WHERE d.alert_id=? ORDER BY d.id DESC",
        (alert_id,),
    )
    return {
        "alert": adm.alert_out(r, tz, playbook=pb),
        "playbook": adm.playbook_out(pb, tz) if pb else None,
        "deliveries": [adm.delivery_out(d, tz) for d in dels],
    }


def since(
    db: DB,
    tz: str,
    now: float,
    *,
    from_s: str | None = "yesterday",
    to_s: str | None = "now",
    app: str | None = None,
    include_info: bool = True,
    per_app: int = 8,
    max_items: int = 30,
) -> dict[str, Any]:
    lo = parse_bound(from_s or "yesterday", end=False, tz=tz, now=now)
    hi = parse_bound(to_s or "now", end=True, tz=tz, now=now)
    assert lo is not None and hi is not None
    cap_per = max(1, min(25, int(per_app)))
    cap_total = max(1, min(100, int(max_items)))

    where = ["last_at >= ?", "last_at <= ?"]
    args: list[Any] = [lo, hi]
    if app:
        where.append("app=?")
        args.append(app.strip().lower())
    if not include_info:
        where.append("status != 'info'")

    cond = " AND ".join(where)
    counts = db.q(
        "SELECT app, kind, COUNT(*) AS alerts, MAX(last_at) AS newest "
        f"FROM alerts WHERE {cond} GROUP BY app, kind ORDER BY newest DESC, kind",
        args,
    )
    totals: dict[str, int] = {}
    kinds: dict[str, dict[str, int]] = {}
    newest: dict[str, float] = {}
    for r in counts:
        totals[r["app"]] = totals.get(r["app"], 0) + int(r["alerts"])
        kinds.setdefault(r["app"], {})[r["kind"]] = int(r["alerts"])
        newest.setdefault(r["app"], float(r["newest"]))
    grouped: dict[str, list[dict[str, Any]]] = {a: [] for a in totals}
    for r in db.q(
        "SELECT * FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY app ORDER BY last_at DESC, id DESC) AS nth "
        f"FROM alerts WHERE {cond}) WHERE nth <= ? ORDER BY last_at DESC, id DESC",
        (*args, cap_per),
    ):
        grouped.setdefault(r["app"], []).append(r)

    # Round-robin 1 item per app in newest-first order until hard cap `cap_total` is reached.
    # Apps past the cap remain in `apps` with shown=0 and exact total/more/by_kind counts.
    app_names = sorted(grouped.keys(), key=lambda a: (-newest.get(a, 0.0), a))
    alloc: dict[str, int] = {a: 0 for a in app_names}
    used = 0
    progressed = True
    while used < cap_total and progressed:
        progressed = False
        for a in app_names:
            if used >= cap_total:
                break
            if alloc[a] < min(len(grouped[a]), cap_per):
                alloc[a] += 1
                used += 1
                progressed = True

    apps_out: list[dict[str, Any]] = []
    for a in app_names:
        a_rows = grouped[a]
        a_total = totals.get(a, len(a_rows))
        n_show = alloc[a]
        items = [
            {
                "id": int(r["id"]),
                "at": fmt_ts(r["last_at"], tz),
                "kind": r["kind"],
                "object": r["object"],
                "summary": one_line(r["summary"], 100),
                "count": int(r["count"]),
                "actor": f"{r['actor_type']}/{r['actor_name']}",
                "status": r["status"],
            }
            for r in a_rows[:n_show]
        ]
        apps_out.append(
            {
                "app": a,
                "total": a_total,
                "shown": len(items),
                "more": max(0, a_total - len(items)),
                "by_kind": kinds.get(a, {}),
                "items": items,
            }
        )
    return {"from": fmt_ts(lo, tz), "to": fmt_ts(hi, tz), "total": sum(totals.values()), "apps": apps_out}


def list_apps(db: DB, tz: str, now: float, ctx: Ctx) -> dict[str, Any]:
    day_ago = now - 86400.0
    stats = db.q(
        """
        SELECT app,
               SUM(CASE WHEN status='open' THEN 1 ELSE 0 END) AS open,
               SUM(CASE WHEN status='claimed' THEN 1 ELSE 0 END) AS claimed,
               SUM(CASE WHEN status='needs_me' THEN 1 ELSE 0 END) AS needs_me,
               SUM(CASE WHEN status='resolved' AND resolved_at >= ? THEN 1 ELSE 0 END) AS resolved_24h,
               SUM(CASE WHEN status='info' AND last_seen_at >= ? THEN 1 ELSE 0 END) AS info_24h,
               MAX(last_seen_at) AS last_alert_at
        FROM alerts GROUP BY app
        """,
        (day_ago, day_ago),
    )
    rejs = db.q(
        "SELECT app, COUNT(*) AS cnt, MAX(id) AS last_id FROM ingest_rejections WHERE at >= ? GROUP BY app",
        (day_ago,),
    )
    rej_map: dict[str, tuple[int, str]] = {}
    for r in rejs:
        last_err = db.val("SELECT error FROM ingest_rejections WHERE id=?", (r["last_id"],), default="")
        rej_map[r["app"]] = (int(r["cnt"]), str(last_err))

    key_map: dict[str, list[dict[str, Any]]] = {}
    if ctx.is_session:
        keys = db.q(
            "SELECT id, name, prefix, app_scope, last_used_at FROM tokens "
            "WHERE kind='key' AND scope='post' AND app_scope IS NOT NULL ORDER BY created_at"
        )
        for k in keys:
            key_map.setdefault(k["app_scope"], []).append(
                {
                    "id": int(k["id"]),
                    "name": k["name"],
                    "prefix": k["prefix"],
                    "last_used_at": fmt_ts(k["last_used_at"], tz),
                }
            )

    stat_map = {r["app"]: r for r in stats}
    all_apps = sorted(
        set(stat_map.keys()) | set(key_map.keys()) | set(rej_map.keys()),
        key=lambda a: (-(float(stat_map[a]["last_alert_at"]) if a in stat_map and stat_map[a]["last_alert_at"] else 0.0), a),
    )
    out = []
    for a in all_apps:
        st = stat_map.get(a)
        rcnt, rerr = rej_map.get(a, (0, ""))
        out.append(
            {
                "app": a,
                "open": int(st["open"]) if st else 0,
                "claimed": int(st["claimed"]) if st else 0,
                "needs_me": int(st["needs_me"]) if st else 0,
                "resolved_24h": int(st["resolved_24h"]) if st else 0,
                "info_24h": int(st["info_24h"]) if st else 0,
                "last_alert_at": fmt_ts(st["last_alert_at"], tz) if st else None,
                "rejected_24h": rcnt,
                "last_rejected_error": rerr,
                "keys": key_map.get(a, []) if ctx.is_session else [],
            }
        )
    return {"apps": out}
