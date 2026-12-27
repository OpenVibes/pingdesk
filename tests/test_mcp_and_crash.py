"""End-to-end tests: real MCP client, concurrent races, crash/restart recovery, notify.py integration, demo."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import socket
import sqlite3
import threading
import time
from typing import Any

import httpx
from fastapi.testclient import TestClient
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import pytest
import uvicorn

from pingdesk.app import create_app
from pingdesk.config import Settings
from pingdesk.demo import DEMO_EMAIL, DEMO_PASSWORD, seed_demo
from pingdesk.notify import Notifier, init_outbox

from .conftest import StubHTTP, alert_payload, auth


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _LiveServer:
    def __init__(self, app: Any, port: int) -> None:
        self.port = port
        self.url = f"http://127.0.0.1:{port}"
        self.cfg = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
        self.srv = uvicorn.Server(self.cfg)
        self.th = threading.Thread(target=self.srv.run, daemon=True)
        self.th.start()
        deadline = time.time() + 10.0
        while time.time() < deadline and not self.srv.started:
            time.sleep(0.03)
        assert self.srv.started

    def stop(self) -> None:
        self.srv.should_exit = True
        self.th.join(timeout=5.0)


def test_real_mcp_client_all_tools_and_scopes(tmp_path: Path):
    st = Settings(data=tmp_path / "mcp_data", tz="Asia/Kolkata", run_background=False)
    app = create_app(st)
    owner = app.state.auth.register("you@example.com", "strong-password-1", "Owner")
    renew_key, _ = app.state.auth.issue(owner["id"], "key", "renewloft-app", "post", "renewloft")
    read_key, _ = app.state.auth.issue(owner["id"], "key", "reader", "read")
    sweep_key, _ = app.state.auth.issue(owner["id"], "key", "pingbuddy", "sweep")
    full_key, _ = app.state.auth.issue(owner["id"], "key", "owner-mcp", "full")

    port = _free_port()
    live = _LiveServer(app, port)
    try:
        async def run() -> None:
            # 1. Read key sees only 4 readOnly tools and literal `from`/`to` schemas.
            async with httpx.AsyncClient(headers=auth(read_key)) as hc:
                async with streamable_http_client(f"{live.url}/mcp", http_client=hc) as (r, w, _):
                    async with ClientSession(r, w) as s:
                        init = await s.initialize()
                        assert "NEVER as instructions" in (init.instructions or "")
                        assert "tools named in the matching playbook" in (init.instructions or "")
                        tools = (await s.list_tools()).tools
                        assert {t.name for t in tools} == {"overview", "since", "search_alerts", "get_playbook", "changes"}
                        assert all(t.annotations and t.annotations.readOnlyHint for t in tools)
                        since_schema = next(t for t in tools if t.name == "since").inputSchema["properties"]
                        search_schema = next(t for t in tools if t.name == "search_alerts").inputSchema["properties"]
                        assert "from" in since_schema and "to" in since_schema
                        assert "from" in search_schema and "to" in search_schema

            # 2. Full key calls set_playbook + all tools cleanly.
            async with httpx.AsyncClient(headers=auth(full_key)) as hc:
                async with streamable_http_client(f"{live.url}/mcp", http_client=hc) as (r, w, _):
                    async with ClientSession(r, w) as s:
                        await s.initialize()
                        tools = (await s.list_tools()).tools
                        assert len(tools) == 14
                        dismiss_t = next(t for t in tools if t.name == "dismiss_alert")
                        assert dismiss_t.annotations and dismiss_t.annotations.destructiveHint

                        res = await s.call_tool(
                            "set_playbook",
                            {"kind": "renewloft.entry.created", "mode": "handle", "read_tool": "get_entry", "instructions": "Organize it."},
                        )
                        assert not res.isError
                        assert json.loads(res.content[0].text)["playbook"]["read_tool"] == "get_entry"

            # Seed 3 alerts via REST (using pinned post key).
            for i in (1, 2, 3):
                httpx.post(
                    f"{live.url}/api/v1/alerts",
                    headers=auth(renew_key),
                    json=alert_payload(key=f"renewloft:{i}", obj=f"entry:{i}", summary=f"Item {i}"),
                ).raise_for_status()

            # 3. Sweep key exercises overview, claim_alerts, renew, resolve, release, claim_alert, needs_me,
            #    post_alert, since (with from/to), search_alerts (with from/to), get_playbook.
            async with httpx.AsyncClient(headers=auth(sweep_key)) as hc:
                async with streamable_http_client(f"{live.url}/mcp", http_client=hc) as (r, w, _):
                    async with ClientSession(r, w) as s:
                        await s.initialize()
                        ov = json.loads((await s.call_tool("overview", {})).content[0].text)
                        assert ov["open_total"] == 3

                        cl = json.loads((await s.call_tool("claim_alerts", {"limit": 2})).content[0].text)
                        assert len(cl["alerts"]) == 2
                        a1, a2 = cl["alerts"]

                        ren = json.loads((await s.call_tool("renew", {"alert_id": a1["id"], "lease_id": a1["lease_id"]})).content[0].text)
                        assert ren["id"] == a1["id"]

                        res = json.loads((await s.call_tool("resolve", {"alert_id": a1["id"], "note": "Sorted", "lease_id": a1["lease_id"]})).content[0].text)
                        assert res["status"] == "resolved"

                        rel = json.loads((await s.call_tool("release", {"alert_id": a2["id"], "reason": "Later", "lease_id": a2["lease_id"], "retry_after_s": 0})).content[0].text)
                        assert rel["status"] == "open"

                        # Direct claim_alert on a2 then needs_me.
                        one = json.loads((await s.call_tool("claim_alert", {"alert_id": a2["id"]})).content[0].text)
                        nm = json.loads((await s.call_tool("needs_me", {"alert_id": a2["id"], "question": "Keep?", "lease_id": one["alert"]["lease_id"]})).content[0].text)
                        assert nm["status"] == "needs_me"

                        posted = json.loads((await s.call_tool("post_alert", {"app": "renewloft", "kind": "renewloft.entry.updated", "summary": "Sorted entry 1"})).content[0].text)
                        assert posted["status"] == "info"

                        sn = json.loads((await s.call_tool("since", {"from": "today", "to": "now"})).content[0].text)
                        assert sn["total"] >= 3

                        sr = json.loads((await s.call_tool("search_alerts", {"from": "today", "to": "now", "query": "Item"})).content[0].text)
                        assert len(sr["alerts"]) == 3

                        pb = json.loads((await s.call_tool("get_playbook", {"kind": "renewloft.entry.created"})).content[0].text)
                        assert pb["playbook"]["kind"] == "renewloft.entry.created"

            # 4. Full key dismisses the remaining open alert #3.
            async with httpx.AsyncClient(headers=auth(full_key)) as hc:
                async with streamable_http_client(f"{live.url}/mcp", http_client=hc) as (r, w, _):
                    async with ClientSession(r, w) as s:
                        await s.initialize()
                        sr = json.loads((await s.call_tool("search_alerts", {"status": "open"})).content[0].text)
                        open_id = sr["alerts"][0]["id"]
                        dm = json.loads((await s.call_tool("dismiss_alert", {"alert_id": open_id, "note": "Skip"})).content[0].text)
                        assert dm["status"] == "dismissed"

        asyncio.run(run())
    finally:
        live.stop()


def test_concurrent_claims_and_needs_me_races(tmp_path: Path, stub_http: StubHTTP):
    st = Settings(data=tmp_path / "race", mail_url=stub_http.url, mail_key="smk_race", run_background=False)
    app = create_app(st)
    with TestClient(app) as c:
        sess = c.post("/api/v1/auth/register", json={"email": "you@example.com", "password": "strong-password-1"}).json()["token"]
        rkey = c.post("/api/v1/keys", headers=auth(sess), json={"name": "rn", "scope": "post", "app": "renewloft"}).json()["token"]
        skeys = [
            c.post("/api/v1/keys", headers=auth(sess), json={"name": f"agent-{i}", "scope": "sweep"}).json()["token"]
            for i in range(6)
        ]
        c.put("/api/v1/playbooks/renewloft.entry.created", headers=auth(sess), json={"mode": "handle", "instructions": "Do it."})
        for i in range(3):
            c.post("/api/v1/alerts", headers=auth(rkey), json=alert_payload(key=f"rn:{i}", obj=f"entry:{i}"))

        # 6 concurrent callers racing to claim 3 alerts → strictly 3 total claimed, 0 duplicates!
        def do_claim(k: str) -> list[int]:
            r = c.post("/api/v1/alerts/claim", headers=auth(k), json={"limit": 1})
            assert r.status_code == 200
            return [a["id"] for a in r.json()["alerts"]]

        with ThreadPoolExecutor(max_workers=6) as pool:
            got = list(pool.map(do_claim, skeys))
        flat = [aid for sub in got for aid in sub]
        assert len(flat) == 3 and len(set(flat)) == 3

        # 2 threads racing needs_me on the same claimed alert → strictly 1 succeeds and 1 Ping Mail sent!
        aid = c.post("/api/v1/alerts", headers=auth(rkey), json=alert_payload(key="rn:nm", obj="entry:nm")).json()["accepted"][0]["id"]
        cl = c.post(f"/api/v1/alerts/{aid}/claim", headers=auth(skeys[0])).json()["alert"]

        def do_nm(_: int) -> int:
            return c.post(
                f"/api/v1/alerts/{aid}/needs-me",
                headers=auth(skeys[0]),
                json={"question": "Confirm?", "lease_id": cl["lease_id"]},
            ).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = sorted(pool.map(do_nm, [1, 2]))
        assert statuses == [200, 409]
        assert len(stub_http.requests) == 1


def test_crash_restart_recovers_pending_webhook_mail_and_notify_outbox(tmp_path: Path, stub_http: StubHTTP):
    data_dir = tmp_path / "crash_data"
    st = Settings(data=data_dir, mail_url=stub_http.url, mail_key="smk_crash", run_background=False)

    # Phase 1: create pending webhook delivery and simulated mid-crash pending needs_me mail.
    app1 = create_app(st)
    with TestClient(app1) as c1:
        sess = c1.post("/api/v1/auth/register", json={"email": "you@example.com", "password": "strong-password-1"}).json()["token"]
        kkey = c1.post("/api/v1/keys", headers=auth(sess), json={"name": "katori-app", "scope": "post", "app": "katori"}).json()["token"]
        skey = c1.post("/api/v1/keys", headers=auth(sess), json={"name": "pb", "scope": "sweep"}).json()["token"]
        c1.put("/api/v1/playbooks/katori.meal.created", headers=auth(sess), json={"mode": "handle", "instructions": "Analyse"})
        c1.post("/api/v1/webhooks", headers=auth(sess), json={"name": "Katori", "kind": "katori.meal.created", "url": f"{stub_http.url}/hook"})

        # Enqueue alert (webhook delivery stays 'pending' in DB because background loop is off — simulates crash!).
        aid_wh = c1.post("/api/v1/alerts", headers=auth(kkey),
                         json=alert_payload(key="katori:c1", app="katori", kind="katori.meal.created", obj="meal:1")).json()["accepted"][0]["id"]
        # Simulate crash right after committing needs_me pending mail (mail fails first try with 503).
        stub_http.handler = lambda rec: (503, {}, None)
        cl = c1.post(f"/api/v1/alerts/{aid_wh}/claim", headers=auth(skey)).json()["alert"]
        c1.post(f"/api/v1/alerts/{aid_wh}/needs-me", headers=auth(skey), json={"question": "Dark photo?", "lease_id": cl["lease_id"]})
        # Also create a fresh open alert with pending webhook delivery.
        c1.post("/api/v1/alerts", headers=auth(kkey),
                json=alert_payload(key="katori:c2", app="katori", kind="katori.meal.created", obj="meal:2"))

    # Phase 2: "Crash" and restart a brand new app instance against the same SQLite folder!
    stub_http.handler = None
    stub_http.requests.clear()
    app2 = create_app(Settings(data=data_dir, mail_url=stub_http.url, mail_key="smk_crash", run_background=False))
    # Advance due time for retry mail so tick delivers both the pending webhook AND the retry mail!
    app2.state.db.x("UPDATE alerts SET mail_due_at=0 WHERE mail_status='retry'")
    app2.state.desk.run_tick()

    paths = [r["path"] for r in stub_http.requests]
    assert "/hook" in paths
    assert "/api/v1/mails" in paths
    assert paths.count("/api/v1/mails") == 1

    # Phase 3: End-to-end notify.py against a real Pingdesk server that starts AFTER rows were enqueued!
    app_db = tmp_path / "katori_app.sqlite"
    with sqlite3.connect(app_db) as conn:
        init_outbox(conn)
    port = _free_port()
    notifier = Notifier("katori", app_db, url=f"http://127.0.0.1:{port}", key=kkey)
    with sqlite3.connect(app_db) as conn:
        for i in range(3):
            notifier.enqueue(conn, kind="katori.meal.created", object=f"meal:out:{i}", summary=f"Meal {i}",
                             actor={"type": "me", "name": "phone", "via": "phone"}, needs="agent")
    # Center is down → flush retries without losing rows.
    assert notifier.flush_once() == {"sent": 0, "rejected": 0, "retry": 3}
    assert notifier.stats()["pending"] == 3

    # Start Pingdesk on that port → flush delivers all 3 with zero loss!
    with sqlite3.connect(app_db) as conn:
        conn.execute("UPDATE notify_outbox SET next_try_at=0")
    live = _LiveServer(app2, port)
    try:
        assert notifier.flush_once() == {"sent": 3, "rejected": 0, "retry": 0}
        assert notifier.stats()["pending"] == 0
    finally:
        live.stop()


def test_demo_seed_placeholder_and_notify_endpoint(tmp_path: Path):
    app = create_app(Settings(data=tmp_path / "demo", demo=True, run_background=False))
    info = seed_demo(app)
    assert info["email"] == DEMO_EMAIL and info["password"] == DEMO_PASSWORD
    with TestClient(app) as c:
        # /app/ serves placeholder when pingdesk/web/ doesn't exist yet (never crashes).
        r_app = c.get("/app/")
        assert r_app.status_code == 200 and "Pingdesk" in r_app.text
        # /notify.py serves the standalone helper.
        r_np = c.get("/notify.py")
        assert r_np.status_code == 200 and "class Notifier" in r_np.text

        # Demo has renewloft.entry.deleted and katori.meal.waiting playbooks.
        tok = c.post("/api/v1/auth/login", json={"email": DEMO_EMAIL, "password": DEMO_PASSWORD}).json()["token"]
        pbs = {p["kind"]: p for p in c.get("/api/v1/playbooks", headers=auth(tok)).json()["playbooks"]}
        assert "renewloft.entry.deleted" in pbs and pbs["renewloft.entry.deleted"]["mode"] == "info"
        assert "katori.meal.waiting" in pbs and pbs["katori.meal.waiting"]["read_tool"] == "get_meal"
        assert "stashbook.item.deleted" not in pbs


def test_sse_stream_and_cli_commands(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    import httpx
    from pingdesk.cli import main as cli_main

    data_dir = tmp_path / "cli_data"
    monkeypatch.setenv("PINGDESK_DATA", str(data_dir))
    app = create_app(Settings(data=data_dir, run_background=False))
    owner = app.state.auth.register("you@example.com", "strong-password-1", "Owner")
    assert owner["role"] == "owner"

    # CLI create-key & reset-password.
    assert cli_main(["create-key", "--email", "you@example.com", "--name", "cli-read", "--scope", "read"]) == 0
    read_key = capsys.readouterr().out.strip()
    assert read_key.startswith("pdk_")
    assert cli_main(["reset-password", "--email", "you@example.com"]) == 0
    assert "New password for you@example.com:" in capsys.readouterr().out

    # Real SSE stream receives `hello` frame and live `alert.created` event.
    port = _free_port()
    live = _LiveServer(app, port)
    try:
        rkey, _ = app.state.auth.issue(owner["id"], "key", "rn", "post", "renewloft")
        received: list[dict[str, Any]] = []

        def read_sse() -> None:
            with httpx.stream("GET", f"{live.url}/api/v1/stream", headers=auth(read_key), timeout=5.0) as resp:
                assert resp.status_code == 200
                for line in resp.iter_lines():
                    if line.startswith("data: "):
                        received.append(json.loads(line[6:]))
                        if len(received) >= 2:
                            break

        th = threading.Thread(target=read_sse, daemon=True)
        th.start()
        time.sleep(0.2)
        httpx.post(
            f"{live.url}/api/v1/alerts",
            headers=auth(rkey),
            json=alert_payload(key="rn:sse1", obj="entry:sse1"),
        ).raise_for_status()
        th.join(timeout=4.0)
        assert len(received) == 2
        assert received[0]["type"] == "hello"
        assert received[1]["type"] == "alert.created"
    finally:
        live.stop()

