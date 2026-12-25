"""Tests for Job 4: owner's answer on reopen, webhook refire, 1 mail per question, Ping Mail reply polling, demo."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import socket
import threading
import time
from typing import Any

from fastapi.testclient import TestClient
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import uvicorn

from pingdesk.app import create_app
from pingdesk.config import Settings
from pingdesk.demo import DEMO_EMAIL, DEMO_PASSWORD, seed_demo

from .conftest import FakeClock, StubHTTP, alert_payload, auth


def _add_pb(c: TestClient, tok: str, kind: str = "renewloft.entry.created") -> None:
    r = c.put(f"/api/v1/playbooks/{kind}", headers=auth(tok), json={"mode": "handle", "instructions": "Organize it."})
    assert r.status_code == 200, r.text


def test_reopen_with_answer_validation_scope_webhook_refire_and_second_question(env, stub_http: StubHTTP):
    c, tok = env["client"], env["tokens"]
    _add_pb(c, tok["session"])
    c.patch(
        "/api/v1/settings",
        headers=auth(tok["session"]),
        json={"mail": {"enabled": True, "url": stub_http.url, "key": "smk_ans"}},
    )
    wh = c.post(
        "/api/v1/webhooks",
        headers=auth(tok["session"]),
        json={"name": "RN hook", "kind": "renewloft.entry.created", "url": f"{stub_http.url}/hook"},
    ).json()["webhook"]
    stub_http.requests.clear()

    aid = c.post(
        "/api/v1/alerts",
        headers=auth(tok["renewloft"]),
        json=alert_payload(key="rn:ans1", obj="entry:ans1", summary="Two gym receipts"),
    ).json()["accepted"][0]["id"]
    # Initial webhook delivery #1.
    env["app"].state.desk.run_tick()
    assert len([r for r in stub_http.requests if r["path"] == "/hook"]) == 1

    # Claim and ask Q1 via needs_me → 1 mail with dedupe pingdesk:alert:<id>.
    cl1 = c.post("/api/v1/alerts/claim", headers=auth(tok["sweep"]), json={}).json()["alerts"][0]
    nm1 = c.post(
        f"/api/v1/alerts/{aid}/needs-me",
        headers=auth(tok["sweep"]),
        json={"question": "Merge the two gym receipts?", "lease_id": cl1["lease_id"]},
    ).json()
    assert nm1["mail_sent"] is True
    mails = [r for r in stub_http.requests if r["path"].endswith("/api/v1/mails")]
    assert len(mails) == 1 and mails[0]["body"]["dedupe"] == f"pingdesk:alert:{aid}"

    # Scope & validation checks on reopen(answer).
    assert c.post(f"/api/v1/alerts/{aid}/reopen", headers=auth(tok["sweep"]),
                  json={"answer": "Keep both"}).status_code == 403
    assert c.post(f"/api/v1/alerts/{aid}/reopen", headers=auth(tok["read"]),
                  json={"answer": "Keep both"}).status_code == 403
    assert c.post(f"/api/v1/alerts/{aid}/reopen", headers=auth(tok["session"]),
                  json={"answer": "   "}).status_code == 400
    assert c.post(f"/api/v1/alerts/{aid}/reopen", headers=auth(tok["session"]),
                  json={"answer": "x" * 2001}).status_code == 400

    # Owner answers via reopen(answer=...) → keeps question, sets answer + answered_at, refires webhook ONCE!
    ans = c.post(
        f"/api/v1/alerts/{aid}/reopen",
        headers=auth(tok["session"]),
        json={"answer": "Keep both passes separately."},
    )
    assert ans.status_code == 200
    al = ans.json()["alert"]
    assert al["status"] == "open"
    assert al["question"] == "Merge the two gym receipts?"
    assert al["answer"] == "Keep both passes separately."
    assert al["answered_at"] is not None

    env["app"].state.desk.run_tick()
    env["app"].state.desk.run_tick()  # second tick must NOT fire again!
    hooks = [r for r in stub_http.requests if r["path"] == "/hook"]
    assert len(hooks) == 2
    dels = c.get(f"/api/v1/webhooks/{wh['id']}/deliveries", headers=auth(tok["session"])).json()["deliveries"]
    assert len(dels) == 2 and all(d["status"] == "delivered" for d in dels)

    # Next claim receives both question & answer AND clear owner-word data_notice.
    cl2_resp = c.post("/api/v1/alerts/claim", headers=auth(tok["sweep"]), json={}).json()
    assert "owner's own reply" in cl2_resp["data_notice"]
    cl2 = cl2_resp["alerts"][0]
    assert cl2["question"] == "Merge the two gym receipts?"
    assert cl2["answer"] == "Keep both passes separately."
    assert cl2["answered_at"] is not None

    # Second question on the SAME alert sends 1 NEW mail (dedupe :q2), and clears old answer!
    nm2 = c.post(
        f"/api/v1/alerts/{aid}/needs-me",
        headers=auth(tok["sweep"]),
        json={"question": "Tag both under Fitness or Health?", "lease_id": cl2["lease_id"]},
    ).json()
    assert nm2["mail_sent"] is True
    assert nm2["alert"]["answer"] == "" and nm2["alert"]["answered_at"] is None
    mails = [r for r in stub_http.requests if r["path"].endswith("/api/v1/mails")]
    assert len(mails) == 2
    assert mails[1]["body"]["dedupe"] == f"pingdesk:alert:{aid}:q2"
    assert mails[1]["body"]["thread"] == f"pingdesk-alert-{aid}"

    # Plain reopen WITHOUT answer does NOT refire the webhook; the next question gets its own mail.
    c.post(f"/api/v1/alerts/{aid}/reopen", headers=auth(tok["full"]), json={"note": "Try again without answer"})
    env["app"].state.desk.run_tick()
    assert len([r for r in stub_http.requests if r["path"] == "/hook"]) == 2
    cl3 = c.post(f"/api/v1/alerts/{aid}/claim", headers=auth(tok["sweep"])).json()
    assert "owner's own reply" in cl3["data_notice"]
    nm3 = c.post(
        f"/api/v1/alerts/{aid}/needs-me",
        headers=auth(tok["sweep"]),
        json={"question": "Still asking Q2?", "lease_id": cl3["alert"]["lease_id"]},
    ).json()
    assert nm3["mail_sent"] is True
    mails = [r for r in stub_http.requests if r["path"].endswith("/api/v1/mails")]
    assert len(mails) == 3 and mails[2]["body"]["dedupe"] == f"pingdesk:alert:{aid}:q3"


def test_ping_mail_reply_answers_and_reopens_across_restart(tmp_path: Path, stub_http: StubHTTP):
    data_dir = tmp_path / "mail_reply_data"
    clk = FakeClock()
    replies_by_mail: dict[int, list[dict[str, Any]]] = {}

    def handler(rec: dict[str, Any]):
        if rec["method"] == "GET" and "/replies" in rec["path"]:
            mid = int(rec["path"].split("/mails/")[1].split("/")[0])
            return 200, {}, {"replies": replies_by_mail.get(mid, [])}
        if rec["method"] == "POST" and rec["path"].endswith("/api/v1/mails"):
            return 201, {}, {"mail": {"id": 701}}
        if rec["method"] == "GET" and rec["path"].endswith("/health"):
            return 200, {}, {"app": "smartmail", "ok": True}
        return 202, {}, {"ok": True}

    stub_http.handler = handler
    st = Settings(data=data_dir, mail_url=stub_http.url, mail_key="smk_reply", run_background=False)
    app1 = create_app(st, clock=clk)
    with TestClient(app1) as c1:
        sess = c1.post("/api/v1/auth/register", json={"email": "you@example.com", "password": "strong-password-1"}).json()["token"]
        rkey = c1.post("/api/v1/keys", headers=auth(sess), json={"name": "rn", "scope": "post", "app": "renewloft"}).json()["token"]
        skey = c1.post("/api/v1/keys", headers=auth(sess), json={"name": "pb", "scope": "sweep"}).json()["token"]
        _add_pb(c1, sess)
        c1.post("/api/v1/webhooks", headers=auth(sess),
                json={"name": "RN hook", "kind": "renewloft.entry.created", "url": f"{stub_http.url}/hook"})

        aid = c1.post("/api/v1/alerts", headers=auth(rkey),
                      json=alert_payload(key="rn:mr1", obj="entry:mr1")).json()["accepted"][0]["id"]
        app1.state.desk.run_tick()
        cl = c1.post(f"/api/v1/alerts/{aid}/claim", headers=auth(skey)).json()["alert"]
        nm = c1.post(f"/api/v1/alerts/{aid}/needs-me", headers=auth(skey),
                     json={"question": "Personal or Work?", "lease_id": cl["lease_id"]}).json()
        assert nm["mail_id"] == 701

        # No reply yet → stays needs_me.
        app1.state.desk.run_tick()
        assert c1.get(f"/api/v1/alerts/{aid}", headers=auth(skey)).json()["alert"]["status"] == "needs_me"

    # Owner replies in Ping Mail; Pingdesk restarts fresh on the same DB!
    replies_by_mail[701] = [{"id": 702, "body": "File under Work and remind yearly."}]
    stub_http.requests.clear()
    app2 = create_app(st, clock=clk)
    with TestClient(app2) as c2:
        app2.state.desk.run_tick()
        al = c2.get(f"/api/v1/alerts/{aid}", headers=auth(skey)).json()["alert"]
        assert al["status"] == "open"
        assert al["question"] == "Personal or Work?"
        assert al["answer"] == "File under Work and remind yearly."
        assert al["answered_at"] is not None
        # Webhook fired once for the mail answer.
        assert len([r for r in stub_http.requests if r["path"] == "/hook"]) == 1

        # Subsequent tick does NOT re-poll or re-fire.
        app2.state.desk.run_tick()
        assert len([r for r in stub_http.requests if r["path"] == "/hook"]) == 1


def test_mcp_instructions_and_demo_answered_alert(tmp_path: Path):
    app = create_app(Settings(data=tmp_path / "demo_j4", demo=True, run_background=False))
    seed_demo(app)
    sweep_key = app.state.auth.issue(1, "key", "mcp-check", "sweep")[0]
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = int(s.getsockname()[1])
    cfg = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    srv = uvicorn.Server(cfg)
    th = threading.Thread(target=srv.run, daemon=True)
    th.start()
    deadline = time.time() + 10.0
    while time.time() < deadline and not srv.started:
        time.sleep(0.03)
    assert srv.started
    try:
        base = f"http://127.0.0.1:{port}"
        sess = httpx.post(f"{base}/api/v1/auth/login", json={"email": DEMO_EMAIL, "password": DEMO_PASSWORD}).json()["token"]
        alerts = httpx.get(f"{base}/api/v1/alerts", headers=auth(sess), params={"status": "open", "limit": 50}).json()["alerts"]
        answered = [a for a in alerts if a["answer"]]
        stuck = [a for a in alerts if a["stuck"]]
        assert len(answered) == 1
        assert answered[0]["question"] and answered[0]["answered_at"] is not None
        assert len(stuck) == 1

        async def check() -> None:
            async with httpx.AsyncClient(headers=auth(sweep_key)) as hc:
                async with streamable_http_client(f"{base}/mcp", http_client=hc) as (r, w, _):
                    async with ClientSession(r, w) as s:
                        init = await s.initialize()
                        inst = init.instructions or ""
                        assert "`answer` is the owner's reply to `question`: act on it, don't ask again." in inst
                        assert "owner's word" in inst
                        cl = json.loads((await s.call_tool("claim_alerts", {"app": "renewloft", "limit": 10})).content[0].text)
                        ans_list = [a for a in cl["alerts"] if a.get("answer")]
                        assert len(ans_list) == 1
                        assert ans_list[0]["question"] and ans_list[0]["answered_at"]
                        assert "owner's own reply" in cl["data_notice"]

        asyncio.run(check())
    finally:
        srv.should_exit = True
        th.join(timeout=5.0)
