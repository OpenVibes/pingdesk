"""Tests for Job 3: failure backoff, stuck alerts + 1 Ping Mail, late resolve/needs_me/release, and restarts."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from pingdesk.app import create_app
from pingdesk.config import Settings

from .conftest import FakeClock, StubHTTP, alert_payload, auth


def _add_pb(c: TestClient, tok: str, kind: str = "renewloft.entry.created") -> None:
    r = c.put(f"/api/v1/playbooks/{kind}", headers=auth(tok), json={"mode": "handle", "instructions": "Organize it."})
    assert r.status_code == 200, r.text


def test_release_growing_backoff_and_stuck_on_fifth_failure(env, stub_http: StubHTTP):
    c, tok, clk = env["client"], env["tokens"], env["clock"]
    _add_pb(c, tok["session"])
    c.patch("/api/v1/settings", headers=auth(tok["session"]),
            json={"mail": {"enabled": True, "url": stub_http.url, "key": "smk_stuck_key"}})
    wh = c.post("/api/v1/webhooks", headers=auth(tok["session"]),
                json={"name": "RN hook", "kind": "renewloft.entry.created", "url": f"{stub_http.url}/hook"}).json()["webhook"]
    stub_http.requests.clear()

    aid = c.post("/api/v1/alerts", headers=auth(tok["renewloft"]),
                 json=alert_payload(key="rn:backoff", obj="entry:b1", summary="Hard entry")).json()["accepted"][0]["id"]

    # Failures 1..4 without explicit retry_after_s pause 5m (300), 15m (900), 60m (3600), 60m (3600).
    expected_pauses = (300, 900, 3600, 3600)
    for idx, pause in enumerate(expected_pauses, start=1):
        cl = c.post("/api/v1/alerts/claim", headers=auth(tok["sweep"]), json={}).json()["alerts"]
        assert len(cl) == 1 and cl[0]["id"] == aid
        rel = c.post(
            f"/api/v1/alerts/{aid}/release",
            headers=auth(tok["sweep"]),
            json={"reason": f"Failure #{idx}", "lease_id": cl[0]["lease_id"]},
        ).json()["alert"]
        assert rel["failed_count"] == idx
        assert rel["stuck"] is False
        # Still paused 1 second before pause ends.
        clk.advance(pause - 1)
        assert c.post("/api/v1/alerts/claim", headers=auth(tok["sweep"]), json={}).json()["alerts"] == []
        # Claimable once pause elapses.
        clk.advance(1)

    # 5th failure marks stuck=True, leaves status='open', skips claim_alerts & pending webhooks, sends 1 Ping Mail.
    cl5 = c.post("/api/v1/alerts/claim", headers=auth(tok["sweep"]), json={}).json()["alerts"][0]
    rel5 = c.post(
        f"/api/v1/alerts/{aid}/release",
        headers=auth(tok["sweep"]),
        json={"reason": "Final OCR failure\r\nX-Injected: no", "lease_id": cl5["lease_id"]},
    ).json()["alert"]
    assert rel5["status"] == "open"
    assert rel5["failed_count"] == 5
    assert rel5["stuck"] is True
    assert rel5["stuck_mail_status"] == "sent"

    # claim_alerts leaves stuck alert out and remaining_open is 0.
    empty = c.post("/api/v1/alerts/claim", headers=auth(tok["sweep"]), json={}).json()
    assert empty["alerts"] == [] and empty["remaining_open"] == 0

    # Pending webhook delivery was skipped.
    dels = c.get(f"/api/v1/webhooks/{wh['id']}/deliveries", headers=auth(tok["session"])).json()["deliveries"]
    assert dels[0]["status"] == "skipped"

    # overview includes stuck_total and stuck list with last reason.
    ov = c.get("/api/v1/overview", headers=auth(tok["read"])).json()
    assert ov["stuck_total"] == 1
    assert len(ov["stuck"]) == 1
    assert ov["stuck"][0]["id"] == aid
    assert "Final OCR failure" in ov["stuck"][0]["reason"]

    # Exactly 1 stuck Ping Mail sent with sanitized subject & dedupe key.
    mails = [r for r in stub_http.requests if r["path"].endswith("/api/v1/mails")]
    assert len(mails) == 1
    assert mails[0]["body"]["dedupe"] == f"pingdesk:stuck:{aid}"
    assert "\r" not in mails[0]["body"]["subject"] and "\n" not in mails[0]["body"]["subject"]

    # Intentional claim_alert(id) may still claim a stuck alert; releasing again sends NO second mail.
    cl6 = c.post(f"/api/v1/alerts/{aid}/claim", headers=auth(tok["sweep"])).json()["alert"]
    assert cl6["stuck"] is True
    rel6 = c.post(f"/api/v1/alerts/{aid}/release", headers=auth(tok["sweep"]),
                  json={"reason": "Still broken", "lease_id": cl6["lease_id"]}).json()["alert"]
    assert rel6["failed_count"] == 6 and rel6["stuck"] is True
    assert len([r for r in stub_http.requests if r["path"].endswith("/api/v1/mails")]) == 1

    # Intentional claim_alert(id) followed by resolve ends it cleanly and clears stuck.
    cl7 = c.post(f"/api/v1/alerts/{aid}/claim", headers=auth(tok["sweep"])).json()["alert"]
    res = c.post(f"/api/v1/alerts/{aid}/resolve", headers=auth(tok["sweep"]),
                 json={"note": "Fixed manually", "lease_id": cl7["lease_id"]}).json()["alert"]
    assert res["status"] == "resolved" and res["stuck"] is False
    assert c.get("/api/v1/overview", headers=auth(tok["read"])).json()["stuck_total"] == 0


def test_stuck_via_mixed_expiries_and_reset_via_reopen_or_owner_fold(env, stub_http: StubHTTP):
    c, tok, clk = env["client"], env["tokens"], env["clock"]
    _add_pb(c, tok["session"])
    c.patch("/api/v1/settings", headers=auth(tok["session"]),
            json={"mail": {"enabled": True, "url": stub_http.url, "key": "smk_exp"}})
    stub_http.requests.clear()

    aid = c.post("/api/v1/alerts", headers=auth(tok["renewloft"]),
                 json=alert_payload(key="rn:mix1", obj="entry:mix1")).json()["accepted"][0]["id"]

    # Non-stuck open alert cannot be reopened (409).
    assert c.post(f"/api/v1/alerts/{aid}/reopen", headers=auth(tok["session"])).status_code == 409

    # 3 releases (explicit retry_after_s=0) + 2 lease expiries = 5 failures → stuck via expiry!
    for i in range(3):
        cl = c.post("/api/v1/alerts/claim", headers=auth(tok["sweep"]), json={}).json()["alerts"][0]
        c.post(f"/api/v1/alerts/{aid}/release", headers=auth(tok["sweep"]),
               json={"reason": f"rel {i}", "lease_id": cl["lease_id"], "retry_after_s": 0})
    for _ in range(2):
        c.post("/api/v1/alerts/claim", headers=auth(tok["sweep"]), json={"lease_seconds": 60})
        clk.advance(61)

    ov = c.get("/api/v1/overview", headers=auth(tok["read"])).json()
    assert ov["stuck_total"] == 1
    assert ov["stuck"][0]["reason"] == "Lease expired without response."
    env["app"].state.desk.run_tick()  # Reads never wait for the mail server; the background round sends it.
    assert len([r for r in stub_http.requests if r["path"].endswith("/api/v1/mails")]) == 1

    # Owner taps Reopen on stuck open alert → resets counters & stuck to 0; claim_alerts picks it up again.
    reopened = c.post(f"/api/v1/alerts/{aid}/reopen", headers=auth(tok["session"])).json()["alert"]
    assert reopened["status"] == "open" and reopened["stuck"] is False and reopened["failed_count"] == 0
    assert len(c.post("/api/v1/alerts/claim", headers=auth(tok["sweep"]), json={}).json()["alerts"]) == 1

    # Owner's own new change folding into a stuck alert also resets it from zero!
    aid2 = c.post("/api/v1/alerts", headers=auth(tok["renewloft"]),
                  json=alert_payload(key="rn:fold_stuck_1", obj="entry:fs1", summary="v1")).json()["accepted"][0]["id"]
    for i in range(5):
        cl = c.post("/api/v1/alerts/claim", headers=auth(tok["sweep"]), json={}).json()["alerts"][0]
        c.post(f"/api/v1/alerts/{aid2}/release", headers=auth(tok["sweep"]),
               json={"reason": f"err {i}", "lease_id": cl["lease_id"], "retry_after_s": 0})
    assert c.get(f"/api/v1/alerts/{aid2}", headers=auth(tok["read"])).json()["alert"]["stuck"] is True

    # Fold owner update within 600 s → resets stuck & failed_count to 0!
    clk.advance(30)
    fres = c.post("/api/v1/alerts", headers=auth(tok["renewloft"]),
                  json=alert_payload(key="rn:fold_stuck_2", obj="entry:fs1", summary="v2 fixed photo")).json()
    assert fres["accepted"][0] == {"key": "rn:fold_stuck_2", "id": aid2, "folded": True}
    al2 = c.get(f"/api/v1/alerts/{aid2}", headers=auth(tok["read"])).json()["alert"]
    assert al2["stuck"] is False and al2["failed_count"] == 0 and al2["summary"] == "v2 fixed photo"
    assert c.post("/api/v1/alerts/claim", headers=auth(tok["sweep"]), json={}).json()["alerts"][0]["id"] == aid2


def test_late_resolve_needs_me_and_release_after_lease_expiry(env, stub_http: StubHTTP):
    c, tok, clk = env["client"], env["tokens"], env["clock"]
    _add_pb(c, tok["session"])
    c.patch("/api/v1/settings", headers=auth(tok["session"]),
            json={"mail": {"enabled": True, "url": stub_http.url, "key": "smk_late"}})
    stub_http.requests.clear()

    # 1. Late resolve AFTER expiry already swept to open → accepted (200), renew still 409!
    a1 = c.post("/api/v1/alerts", headers=auth(tok["renewloft"]),
                json=alert_payload(key="rn:l1", obj="entry:l1")).json()["accepted"][0]["id"]
    cl1 = c.post(f"/api/v1/alerts/{a1}/claim", headers=auth(tok["sweep"]), json={"lease_seconds": 60}).json()["alert"]
    clk.advance(65)
    assert c.get("/api/v1/overview", headers=auth(tok["read"])).json()["open_total"] == 1  # swept to open
    assert c.post(f"/api/v1/alerts/{a1}/renew", headers=auth(tok["sweep"]),
                  json={"lease_id": cl1["lease_id"]}).status_code == 409
    # Foreign key with expired lease_id still gets 409.
    assert c.post(f"/api/v1/alerts/{a1}/resolve", headers=auth(tok["sweep2"]),
                  json={"note": "foreign", "lease_id": cl1["lease_id"]}).status_code == 409
    # Same key succeeds!
    r_ok = c.post(f"/api/v1/alerts/{a1}/resolve", headers=auth(tok["sweep"]),
                  json={"note": "Finished slightly late", "lease_id": cl1["lease_id"]})
    assert r_ok.status_code == 200 and r_ok.json()["alert"]["status"] == "resolved"
    # Second resolve with same lease → 409.
    assert c.post(f"/api/v1/alerts/{a1}/resolve", headers=auth(tok["sweep"]),
                  json={"note": "again", "lease_id": cl1["lease_id"]}).status_code == 409

    # 2. Late needs_me AFTER expiry swept to open → accepted (200) & sends 1 Ping Mail!
    a2 = c.post("/api/v1/alerts", headers=auth(tok["renewloft"]),
                json=alert_payload(key="rn:l2", obj="entry:l2")).json()["accepted"][0]["id"]
    cl2 = c.post(f"/api/v1/alerts/{a2}/claim", headers=auth(tok["sweep"]), json={"lease_seconds": 60}).json()["alert"]
    clk.advance(65)
    env["app"].state.desk.expire_stale_leases()
    nm = c.post(f"/api/v1/alerts/{a2}/needs-me", headers=auth(tok["sweep"]),
                json={"question": "Late question?", "lease_id": cl2["lease_id"]})
    assert nm.status_code == 200 and nm.json()["alert"]["status"] == "needs_me" and nm.json()["mail_sent"] is True

    # 3. Late release after expiry changes nothing and answers 200 normally (no double-count!).
    a3 = c.post("/api/v1/alerts", headers=auth(tok["renewloft"]),
                json=alert_payload(key="rn:l3", obj="entry:l3")).json()["accepted"][0]["id"]
    cl3 = c.post(f"/api/v1/alerts/{a3}/claim", headers=auth(tok["sweep"]), json={"lease_seconds": 60}).json()["alert"]
    clk.advance(65)
    env["app"].state.desk.expire_stale_leases()
    before = c.get(f"/api/v1/alerts/{a3}", headers=auth(tok["read"])).json()["alert"]
    assert before["failed_count"] == 1 and before["expired_count"] == 1 and before["release_count"] == 0
    assert before["last_failure_reason"] == "Lease expired without response." and before["last_release_reason"] == ""
    late_rel = c.post(f"/api/v1/alerts/{a3}/release", headers=auth(tok["sweep"]),
                      json={"reason": "Late give-back", "lease_id": cl3["lease_id"]})
    assert late_rel.status_code == 200
    after = late_rel.json()["alert"]
    assert after["failed_count"] == 1 and after["release_count"] == 0 and after["revision"] == before["revision"]

    # 4. Invalidation checks: fold, claim by another agent, or owner touch all force 409!
    # 4a. Fold invalidates late resolve.
    a4 = c.post("/api/v1/alerts", headers=auth(tok["renewloft"]),
                json=alert_payload(key="rn:l4a", obj="entry:l4")).json()["accepted"][0]["id"]
    cl4 = c.post(f"/api/v1/alerts/{a4}/claim", headers=auth(tok["sweep"]), json={"lease_seconds": 60}).json()["alert"]
    clk.advance(65)
    env["app"].state.desk.expire_stale_leases()
    c.post("/api/v1/alerts", headers=auth(tok["renewloft"]),
           json=alert_payload(key="rn:l4b", obj="entry:l4", summary="owner updated after expiry"))
    assert c.post(f"/api/v1/alerts/{a4}/resolve", headers=auth(tok["sweep"]),
                  json={"note": "stale work", "lease_id": cl4["lease_id"]}).status_code == 409

    # 4b. Claim by another agent invalidates late resolve.
    a5 = c.post("/api/v1/alerts", headers=auth(tok["renewloft"]),
                json=alert_payload(key="rn:l5", obj="entry:l5")).json()["accepted"][0]["id"]
    cl5 = c.post(f"/api/v1/alerts/{a5}/claim", headers=auth(tok["sweep"]), json={"lease_seconds": 60}).json()["alert"]
    clk.advance(65)
    c.post(f"/api/v1/alerts/{a5}/claim", headers=auth(tok["sweep2"]))
    assert c.post(f"/api/v1/alerts/{a5}/resolve", headers=auth(tok["sweep"]),
                  json={"note": "too late", "lease_id": cl5["lease_id"]}).status_code == 409

    # 4c. Owner dismiss invalidates late resolve.
    a6 = c.post("/api/v1/alerts", headers=auth(tok["renewloft"]),
                json=alert_payload(key="rn:l6", obj="entry:l6")).json()["accepted"][0]["id"]
    cl6 = c.post(f"/api/v1/alerts/{a6}/claim", headers=auth(tok["sweep"]), json={"lease_seconds": 60}).json()["alert"]
    clk.advance(65)
    env["app"].state.desk.expire_stale_leases()
    c.post(f"/api/v1/alerts/{a6}/dismiss", headers=auth(tok["session"]), json={"note": "Not needed"})
    assert c.post(f"/api/v1/alerts/{a6}/resolve", headers=auth(tok["sweep"]),
                  json={"note": "too late", "lease_id": cl6["lease_id"]}).status_code == 409


def test_stuck_and_late_finish_survive_restart(tmp_path: Path, stub_http: StubHTTP):
    data_dir = tmp_path / "restart_gap3"
    clk = FakeClock()

    # Instance 1: make alert A stuck while Ping Mail returns 503 (queued retry), and expire alert B + C.
    stub_http.handler = lambda rec: (503, {}, None) if rec["path"].endswith("/mails") else (200, {}, {"ok": True})
    app1 = create_app(Settings(data=data_dir, mail_url=stub_http.url, mail_key="smk_rst", run_background=False), clock=clk)
    with TestClient(app1) as c1:
        sess = c1.post("/api/v1/auth/register", json={"email": "you@example.com", "password": "strong-password-1"}).json()["token"]
        rkey = c1.post("/api/v1/keys", headers=auth(sess), json={"name": "rn", "scope": "post", "app": "renewloft"}).json()["token"]
        skey = c1.post("/api/v1/keys", headers=auth(sess), json={"name": "pb", "scope": "sweep"}).json()["token"]
        _add_pb(c1, sess)

        a_stuck = c1.post("/api/v1/alerts", headers=auth(rkey),
                          json=alert_payload(key="rn:rs1", obj="entry:rs1")).json()["accepted"][0]["id"]
        for i in range(5):
            cl = c1.post(f"/api/v1/alerts/{a_stuck}/claim", headers=auth(skey)).json()["alert"]
            c1.post(f"/api/v1/alerts/{a_stuck}/release", headers=auth(skey),
                    json={"reason": f"boom {i}", "lease_id": cl["lease_id"], "retry_after_s": 0})

        a_late_res = c1.post("/api/v1/alerts", headers=auth(rkey),
                             json=alert_payload(key="rn:rs2", obj="entry:rs2")).json()["accepted"][0]["id"]
        cl_res = c1.post(f"/api/v1/alerts/{a_late_res}/claim", headers=auth(skey), json={"lease_seconds": 60}).json()["alert"]

        a_late_rel = c1.post("/api/v1/alerts", headers=auth(rkey),
                             json=alert_payload(key="rn:rs3", obj="entry:rs3")).json()["accepted"][0]["id"]
        cl_rel = c1.post(f"/api/v1/alerts/{a_late_rel}/claim", headers=auth(skey), json={"lease_seconds": 60}).json()["alert"]

        clk.advance(65)
        app1.state.desk.expire_stale_leases()

    # Instance 2: restart against the same SQLite directory; Ping Mail is now healthy!
    stub_http.handler = None
    stub_http.requests.clear()
    app2 = create_app(Settings(data=data_dir, mail_url=stub_http.url, mail_key="smk_rst", run_background=False), clock=clk)
    with TestClient(app2) as c2:
        # Stuck alert remains stuck across restart, skipped by claim_alerts, and retry mail delivers once!
        ov = c2.get("/api/v1/overview", headers=auth(skey)).json()
        assert ov["stuck_total"] == 1 and ov["stuck"][0]["id"] == a_stuck
        clk.advance(70)
        app2.state.desk.run_tick()
        mails = [r for r in stub_http.requests if r["path"].endswith("/api/v1/mails")]
        assert len(mails) == 1 and mails[0]["body"]["dedupe"] == f"pingdesk:stuck:{a_stuck}"

        # Late resolve after restart succeeds with pre-restart lease_id!
        r_ok = c2.post(f"/api/v1/alerts/{a_late_res}/resolve", headers=auth(skey),
                       json={"note": "Resolved after server restart", "lease_id": cl_res["lease_id"]})
        assert r_ok.status_code == 200 and r_ok.json()["alert"]["status"] == "resolved"

        # Late release after restart changes nothing and answers 200!
        before = c2.get(f"/api/v1/alerts/{a_late_rel}", headers=auth(skey)).json()["alert"]
        rel_ok = c2.post(f"/api/v1/alerts/{a_late_rel}/release", headers=auth(skey),
                         json={"reason": "Late after restart", "lease_id": cl_rel["lease_id"]})
        assert rel_ok.status_code == 200
        assert rel_ok.json()["alert"]["failed_count"] == before["failed_count"]
        assert rel_ok.json()["alert"]["revision"] == before["revision"]
