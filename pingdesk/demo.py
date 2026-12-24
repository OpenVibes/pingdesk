"""Demo seed data and `pingdesk demo --port 8651` runner (zero outbound HTTP calls)."""

from __future__ import annotations

import asyncio
from pathlib import Path
import shutil
import tempfile
from typing import Any

from fastapi import FastAPI

from .app import create_app
from .config import Settings
from .db import jdump
from .deps import Ctx
from .times import fmt_ts

DEMO_EMAIL = "demo@example.com"
DEMO_PASSWORD = "demo-password-1"


def seed_demo(app: FastAPI) -> dict[str, Any]:
    """Populate a fresh DB with the contract's made-up apps, playbooks, keys, webhook, and ~28 alerts."""
    auth = app.state.auth
    desk = app.state.desk
    db = app.state.db
    now = desk.clock()
    tz = desk.tz()

    owner = auth.register(DEMO_EMAIL, DEMO_PASSWORD, "Demo Owner")
    _, sess = auth.issue(owner["id"], "session", "Demo seed")
    ctx = Ctx(user=owner, token=sess, via="web")

    keys: dict[str, str] = {}
    for name, scope, app_scope in (
        ("katori-app", "post", "katori"),
        ("renewloft-app", "post", "renewloft"),
        ("pingbuddy-sweep", "sweep", None),
        ("claude-reader", "read", None),
        ("owner-cli", "full", None),
    ):
        raw, _ = auth.issue(owner["id"], "key", name, scope, app_scope)
        keys[name] = raw

    sweep_token = db.one("SELECT id FROM tokens WHERE name='pingbuddy-sweep'")
    sweep_tok_id = int(sweep_token["id"]) if sweep_token else None

    playbooks = [
        (
            "katori.meal.created",
            "handle",
            "get_meal",
            "Call get_meal, claim via take_meal, analyse the meal photo or words, save via set_meal_items, then resolve with calories and protein.",
        ),
        (
            "katori.meal.waiting",
            "handle",
            "get_meal",
            "Call get_meal; if still waiting, call take_meal, analyse, save via set_meal_items, then resolve (or needs_me on unreadable photo).",
        ),
        (
            "renewloft.entry.created",
            "handle",
            "get_entry",
            "Call get_entry; if hold=false and revision matches, run organize to file it and create reminder rules, then resolve.",
        ),
        (
            "renewloft.question.answered",
            "handle",
            "get_entry",
            "Call get_entry, apply the owner's answer with organize or update_item matching revision, then resolve.",
        ),
        (
            "renewloft.entry.sort_asked",
            "handle",
            "get_entry",
            "Owner asked for a fresh sort: call get_entry, run organize matching revision, then resolve.",
        ),
        (
            "hourloft.task.created",
            "handle",
            "list_tasks",
            "Check conflicts on the due date with agenda, leave a note if overloaded, then resolve.",
        ),
        ("renewloft.entry.deleted", "info", "", "Owner deleted an entry; keep for since digests only."),
        ("paperloft.page.updated", "info", "", "Background page edits; kept for since digests."),
    ]
    for kind, mode, read_tool, inst in playbooks:
        desk.put_playbook(ctx, kind, mode=mode, read_tool=read_tool, instructions=inst)

    desk.create_webhook(
        ctx,
        {
            "name": "Katori instant analysis",
            "kind": "katori.meal.created",
            "min_priority": "normal",
            "url": "http://100.64.0.1:8750/api/v1/events/7/pbe_demo",
            "enabled": False,
        },
    )

    def add_row(
        *,
        key: str,
        app_name: str,
        kind: str,
        obj: str,
        summary: str,
        actor: tuple[str, str, str],
        needs: str,
        priority: str,
        fetch: dict[str, Any] | None,
        status: str,
        age_s: float,
        count: int = 1,
        claimed_by: str | None = None,
        lease_left_s: float | None = None,
        note: str = "",
        question: str = "",
        details: str = "",
        answer: str = "",
        answered_age_s: float | None = None,
        question_count: int = 0,
        release_count: int = 0,
        last_release_reason: str = "",
        expired_count: int = 0,
        failed_count: int = 0,
        last_failure_reason: str = "",
        stuck: bool = False,
        mail_status: str = "none",
        mail_id: int | None = None,
        stuck_mail_status: str = "none",
        stuck_mail_id: int | None = None,
        resolved_by: str | None = None,
    ) -> int:
        at_ts = now - age_s
        first_ts = at_ts - (count - 1) * 90
        claimed_at = now - 180 if claimed_by else None
        lease_until = now + lease_left_s if lease_left_s is not None else None
        resolved_at = at_ts + 240 if resolved_by else None
        mail_sent = at_ts + 120 if mail_status == "sent" else None
        stuck_mail_sent = at_ts + 180 if stuck_mail_status == "sent" else None
        answered_at = now - answered_age_s if answered_age_s is not None else None
        q_cnt = question_count or (1 if question else 0)
        with db.tx():
            aid = int(
                db.x(
                    "INSERT INTO alerts(revision, key, app, kind, object, summary, actor_type, actor_name, actor_via, "
                    "needs, priority, fetch_json, status, count, first_at, last_at, first_seen_at, last_seen_at, "
                    "claimed_by, claimed_token_id, claimed_at, lease_id, lease_until, release_count, last_release_reason, "
                    "expired_count, failed_count, last_failure_reason, stuck, "
                    "note, question, details, answer, answered_at, question_count, mail_id, mail_sent_at, mail_status, "
                    "stuck_mail_id, stuck_mail_sent_at, stuck_mail_status, resolved_by, resolved_at, "
                    "created_at, updated_at) "
                    "VALUES(1,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        key,
                        app_name,
                        kind,
                        obj,
                        summary,
                        actor[0],
                        actor[1],
                        actor[2],
                        needs,
                        priority,
                        jdump(fetch) if fetch else None,
                        status,
                        count,
                        first_ts,
                        at_ts,
                        first_ts,
                        at_ts,
                        claimed_by,
                        sweep_tok_id if claimed_by else None,
                        claimed_at,
                        f"pdl_demo_{key}" if claimed_by else None,
                        lease_until,
                        release_count,
                        last_release_reason,
                        expired_count,
                        failed_count or (release_count + expired_count),
                        last_failure_reason or last_release_reason,
                        int(stuck),
                        note,
                        question,
                        details,
                        answer,
                        answered_at,
                        q_cnt,
                        mail_id,
                        mail_sent,
                        mail_status,
                        stuck_mail_id,
                        stuck_mail_sent,
                        stuck_mail_status,
                        resolved_by,
                        resolved_at,
                        first_ts,
                        resolved_at or answered_at or at_ts,
                    ),
                ).lastrowid
            )
            db.x(
                "INSERT INTO alert_keys(dedup_scope, key, alert_id, folded, seen_at) VALUES(?, ?, ?, 0, ?)",
                (f"app:{app_name}", key, aid, at_ts),
            )
        return aid

    # 5 open alerts (1 urgent folded x3, 1 released x1, 1 normal open, 2 unmapped new kind)
    add_row(
        key="katori:101",
        app_name="katori",
        kind="katori.meal.created",
        obj="meal:88",
        summary="Lunch bowl: dal, brown rice, paneer bhurji (photo retaken)",
        actor=("me", "phone", "phone"),
        needs="agent",
        priority="urgent",
        fetch={"tool": "get_meal", "arguments": {"id": 88}},
        status="open",
        age_s=240,
        count=3,
    )
    add_row(
        key="renewloft:201",
        app_name="renewloft",
        kind="renewloft.entry.created",
        obj="entry:412",
        summary="Renewed cloud backup plan for ₹1,499/yr, auto-renews Dec 25",
        actor=("me", "phone", "phone"),
        needs="agent",
        priority="normal",
        fetch={"tool": "get_entry", "arguments": {"id": 412}},
        status="open",
        age_s=900,
        release_count=1,
        last_release_reason="Renewloft MCP timed out during organize; retry next sweep.",
    )
    add_row(
        key="hourloft:301",
        app_name="hourloft",
        kind="hourloft.task.created",
        obj="task:77",
        summary="Book dentist follow-up before Friday afternoon",
        actor=("me", "web", "web"),
        needs="agent",
        priority="normal",
        fetch={"tool": "list_tasks", "arguments": {"project": "personal"}},
        status="open",
        age_s=1500,
    )
    add_row(
        key="paperloft:401",
        app_name="paperloft",
        kind="paperloft.clip.created",
        obj="clip:19",
        summary="Clipped article on SQLite WAL checkpointing",
        actor=("me", "web", "web"),
        needs="agent",
        priority="low",
        fetch={"tool": "read_page", "arguments": {"page_id": "clip-19"}},
        status="open",
        age_s=2100,
    )
    add_row(
        key="paperloft:402",
        app_name="paperloft",
        kind="paperloft.clip.created",
        obj="clip:20",
        summary="Clipped checklist for tailnet firewall rules",
        actor=("me", "phone", "phone"),
        needs="agent",
        priority="low",
        fetch={"tool": "read_page", "arguments": {"page_id": "clip-20"}},
        status="open",
        age_s=1800,
    )
    # 1 stuck open alert (5 failed hand-outs)
    add_row(
        key="renewloft:204",
        app_name="renewloft",
        kind="renewloft.entry.created",
        obj="entry:413",
        summary="Blurry PDF receipt for broadband router — OCR failed",
        actor=("me", "phone", "phone"),
        needs="agent",
        priority="normal",
        fetch={"tool": "get_entry", "arguments": {"id": 413}},
        status="open",
        age_s=5400,
        release_count=3,
        expired_count=2,
        failed_count=5,
        last_release_reason="Could not read text from blurry PDF attachment.",
        last_failure_reason="Could not read text from blurry PDF attachment.",
        stuck=True,
        stuck_mail_status="sent",
        stuck_mail_id=902,
    )
    # 1 answered open alert (owner answered the agent's question, waiting for next sweep)
    add_row(
        key="renewloft:205",
        app_name="renewloft",
        kind="renewloft.entry.created",
        obj="entry:414",
        summary="Annual cloud storage invoice ₹4,200 — personal or work?",
        actor=("me", "phone", "phone"),
        needs="agent",
        priority="normal",
        fetch={"tool": "get_entry", "arguments": {"id": 414}},
        status="open",
        age_s=3000,
        question="File the ₹4,200 cloud storage invoice under Personal or Work?",
        answer="File it under Work and set a yearly renewal reminder for Dec 20.",
        answered_age_s=120,
        question_count=1,
    )

    # 2 claimed alerts with live leases
    add_row(
        key="katori:102",
        app_name="katori",
        kind="katori.meal.waiting",
        obj="meal:87",
        summary="Morning oats with whey scoop and banana",
        actor=("me", "phone", "phone"),
        needs="agent",
        priority="urgent",
        fetch={"tool": "get_meal", "arguments": {"id": 87}},
        status="claimed",
        age_s=420,
        claimed_by="pingbuddy-sweep",
        lease_left_s=720,
    )
    add_row(
        key="renewloft:202",
        app_name="renewloft",
        kind="renewloft.entry.created",
        obj="entry:411",
        summary="Warranty PDF for monitor arm saved to desk folder",
        actor=("me", "web", "web"),
        needs="agent",
        priority="normal",
        fetch={"tool": "get_entry", "arguments": {"id": 411}},
        status="claimed",
        age_s=600,
        claimed_by="pingbuddy-sweep",
        lease_left_s=660,
    )

    # 1 needs_me alert with canned mail_status=sent
    add_row(
        key="renewloft:203",
        app_name="renewloft",
        kind="renewloft.entry.created",
        obj="entry:410",
        summary="Two gym receipts on the same date — duplicate or two passes?",
        actor=("me", "phone", "phone"),
        needs="agent",
        priority="normal",
        fetch={"tool": "get_entry", "arguments": {"id": 410}},
        status="needs_me",
        age_s=3600,
        question="Should I merge the two ₹2,500 gym receipts from Dec 24 or keep both?",
        details="Both entries mention the same club name within 10 minutes of each other.",
        mail_status="sent",
        mail_id=901,
    )

    # 12 resolved alerts spanning 10 days
    resolved_specs = [
        ("katori:90", "katori", "katori.meal.created", "meal:86", "Dinner: grilled chicken salad and sourdough", 14400, "Logged 640 kcal, 52 g protein."),
        ("renewloft:190", "renewloft", "renewloft.entry.created", "entry:409", "Domain renewal invoice for openvibes", 21600, "Filed under Domains; added yearly reminder."),
        ("hourloft:290", "hourloft", "hourloft.task.created", "task:76", "Pay broadband bill", 32400, "No conflicts on Thursday; left as-is."),
        ("katori:89", "katori", "katori.meal.created", "meal:85", "Post-workout shake and almonds", 50000, "Logged 390 kcal, 34 g protein."),
        ("renewloft:189", "renewloft", "renewloft.entry.created", "entry:408", "Passport renewal receipt", 86400, "Filed under IDs; set 9-year renewal note."),
        ("katori:88", "katori", "katori.meal.created", "meal:84", "Idli sambar breakfast", 120000, "Logged 430 kcal, 14 g protein."),
        ("hourloft:289", "hourloft", "hourloft.task.created", "task:75", "Back up server .env files", 172800, "Moved reminder to Saturday morning slot."),
        ("renewloft:188", "renewloft", "renewloft.entry.created", "entry:407", "Headphones serial number", 259200, "Filed under Gear / Audio."),
        ("katori:87", "katori", "katori.meal.created", "meal:83", "Paneer tikka wrap", 345600, "Logged 520 kcal, 31 g protein."),
        ("renewloft:187", "renewloft", "renewloft.entry.created", "entry:406", "Annual health checkup PDF", 432000, "Filed under Health; added next-year reminder."),
        ("hourloft:288", "hourloft", "hourloft.task.created", "task:74", "Rotate tailnet auth keys", 604800, "Added 30-min focus slot."),
        ("katori:86", "katori", "katori.meal.created", "meal:82", "Egg bhurji and toast", 777600, "Logged 470 kcal, 28 g protein."),
    ]
    for k, a, kind, obj, summ, age, note in resolved_specs:
        add_row(
            key=k,
            app_name=a,
            kind=kind,
            obj=obj,
            summary=summ,
            actor=("me", "phone", "phone"),
            needs="agent",
            priority="normal",
            fetch={"tool": "get_entry" if a == "renewloft" else "get_meal" if a == "katori" else "list_tasks",
                   "arguments": {"id": obj.split(":")[1]}},
            status="resolved",
            age_s=age,
            note=note,
            resolved_by="pingbuddy-sweep",
        )

    # 2 dismissed alerts
    add_row(
        key="renewloft:180",
        app_name="renewloft",
        kind="renewloft.entry.created",
        obj="entry:401",
        summary="Test entry while checking phone offline sync",
        actor=("me", "phone", "phone"),
        needs="agent",
        priority="low",
        fetch=None,
        status="dismissed",
        age_s=7200,
        note="Test entry; ignored.",
        resolved_by="Demo Owner",
    )
    add_row(
        key="katori:80",
        app_name="katori",
        kind="katori.meal.created",
        obj="meal:79",
        summary="Accidental blurry pocket photo",
        actor=("me", "phone", "phone"),
        needs="agent",
        priority="low",
        fetch=None,
        status="dismissed",
        age_s=90000,
        note="Deleted in Katori.",
        resolved_by="Demo Owner",
    )

    # 6 info alerts (including agent-actor changes demonstrating no-loops)
    info_specs = [
        ("renewloft:170", "renewloft", "renewloft.entry.updated", "entry:409", "Organized under Domains and tagged recurring", ("agent", "pingbuddy-sweep", "mcp"), 21300),
        ("katori:70", "katori", "katori.meal.updated", "meal:86", "Saved macro breakdown (640 kcal, 52 g protein)", ("agent", "pingbuddy-sweep", "mcp"), 14100),
        ("renewloft:171", "renewloft", "renewloft.entry.deleted", "entry:399", "Removed old draft grocery note", ("me", "phone", "phone"), 40000),
        ("paperloft:370", "paperloft", "paperloft.page.updated", "page:weekly-log", "Added notes on backup rotation", ("me", "web", "web"), 55000),
        ("paperloft:371", "paperloft", "paperloft.page.updated", "page:reading-list", "Added two SQLite tuning links", ("me", "web", "web"), 130000),
        ("hourloft:270", "hourloft", "hourloft.task.updated", "task:74", "Marked focus block confirmed", ("agent", "pingbuddy-sweep", "mcp"), 200000),
    ]
    for k, a, kind, obj, summ, actor, age in info_specs:
        add_row(
            key=k,
            app_name=a,
            kind=kind,
            obj=obj,
            summary=summ,
            actor=actor,
            needs="info",
            priority="low",
            fetch=None,
            status="info",
            age_s=age,
        )

    return {
        "email": DEMO_EMAIL,
        "password": DEMO_PASSWORD,
        "keys": keys,
        "seeded_at": fmt_ts(now, tz),
    }


async def demo_ticker(app: FastAPI, every_s: int) -> None:
    """Optional canned ticker when PINGDESK_DEMO_TICK > 0 (off by default)."""
    desk = app.state.desk
    auth = app.state.auth
    owner = auth.find_user(DEMO_EMAIL)
    if not owner:
        return
    _, sess = auth.issue(owner["id"], "session", "demo-ticker")
    ctx = Ctx(user=owner, token=sess, via="api")
    n = 1
    while True:
        await asyncio.sleep(every_s)
        try:
            await asyncio.to_thread(
                desk.ingest,
                ctx,
                [
                    {
                        "key": f"demo:tick:{n}",
                        "app": "renewloft",
                        "kind": "renewloft.entry.created",
                        "object": f"entry:9{n:02d}",
                        "summary": f"Demo entry #{n} captured from phone",
                        "actor": {"type": "me", "name": "phone", "via": "phone"},
                        "needs": "agent",
                        "priority": "normal",
                        "fetch": {"tool": "get_entry", "arguments": {"id": 900 + n}},
                    }
                ],
            )
            n += 1
        except Exception:  # noqa: BLE001
            pass


def run_demo(host: str = "127.0.0.1", port: int = 8651) -> int:
    import uvicorn

    tmp = Path(tempfile.mkdtemp(prefix="pingdesk-demo-"))
    try:
        base = Settings.from_env()
        st = Settings(
            data=tmp,
            bind=host,
            port=port,
            tz=base.tz,
            demo=True,
            demo_tick=base.demo_tick,
            public_url=f"http://{host}:{port}",
        )
        app = create_app(st)
        info = seed_demo(app)
        print(
            f"Pingdesk demo at http://{host}:{port}/app/  "
            f"(login: {info['email']} / {info['password']})",
            flush=True,
        )
        uvicorn.run(app, host=host, port=port, proxy_headers=False, timeout_keep_alive=60)
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
