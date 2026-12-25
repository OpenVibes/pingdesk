"""Every worked rule & critic edge case from CONTRACT.md as executable tests."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from .conftest import StubHTTP, alert_payload, auth


def _add_playbook(env, kind: str, *, mode: str = "handle", read_tool: str = "",
                  instructions: str = "Handle it.", allow_agent: bool = False):
    c, tok = env["client"], env["tokens"]
    r = c.put(
        f"/api/v1/playbooks/{kind}",
        headers=auth(tok["session"]),
        json={"mode": mode, "read_tool": read_tool, "instructions": instructions, "allow_agent_actors": allow_agent},
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_rule1_scope_isolation_and_idempotency(env):
    c, tok = env["client"], env["tokens"]
    _add_playbook(env, "katori.meal.created")
    _add_playbook(env, "renewloft.entry.created")

    # Katori-pinned key posts a valid Katori alert with key "renewloft:1" → isolated in app:katori.
    r1 = c.post(
        "/api/v1/alerts",
        headers=auth(tok["katori"]),
        json=alert_payload(key="renewloft:1", app="katori", kind="katori.meal.created", obj="meal:1", summary="oats"),
    ).json()
    assert len(r1["accepted"]) == 1 and r1["accepted"][0]["folded"] is False

    # Renewloft-pinned key posts its own "renewloft:1" → MUST NOT collide with Katori's alert!
    r2 = c.post(
        "/api/v1/alerts",
        headers=auth(tok["renewloft"]),
        json=alert_payload(key="renewloft:1", app="renewloft", kind="renewloft.entry.created", obj="entry:1"),
    ).json()
    assert len(r2["accepted"]) == 1
    assert r2["accepted"][0]["id"] != r1["accepted"][0]["id"]

    # Replaying the exact same key from Renewloft is idempotent (same id, count stays 1).
    r3 = c.post(
        "/api/v1/alerts",
        headers=auth(tok["renewloft"]),
        json=alert_payload(key="renewloft:1", app="renewloft", kind="renewloft.entry.created", obj="entry:1"),
    ).json()
    assert r3["accepted"][0]["id"] == r2["accepted"][0]["id"]
    al = c.get(f"/api/v1/alerts/{r2['accepted'][0]['id']}", headers=auth(tok["read"])).json()["alert"]
    assert al["count"] == 1

    # Katori key trying to spoof app="renewloft" is rejected BEFORE dedup lookup.
    spoof = c.post(
        "/api/v1/alerts",
        headers=auth(tok["katori"]),
        json=alert_payload(key="renewloft:1", app="renewloft", kind="renewloft.entry.created"),
    ).json()
    assert spoof["accepted"] == []
    assert len(spoof["rejected"]) == 1
    assert "katori" in spoof["rejected"][0]["error"]

    # Sweep key or unpinned post key attempting to claim actor.type="me" & needs="agent" is forced to info/agent!
    for kname in ("sweep", "post_unpinned"):
        res = c.post(
            "/api/v1/alerts",
            headers=auth(tok[kname]),
            json=alert_payload(key=f"{kname}:1", actor={"type": "me", "name": "phone", "via": "phone"}, needs="agent"),
        ).json()
        aid = res["accepted"][0]["id"]
        got = c.get(f"/api/v1/alerts/{aid}", headers=auth(tok["read"])).json()["alert"]
        assert got["status"] == "info"
        assert got["actor"]["type"] == "agent"


def test_rule2_folding_ordering_and_status_boundaries(env):
    c, tok, clk = env["client"], env["tokens"], env["clock"]
    _add_playbook(env, "renewloft.entry.created")

    # Test A: delayed older event (09:00) arriving after newer (09:01) keeps newer summary & min/max event times.
    r1 = c.post(
        "/api/v1/alerts",
        headers=auth(tok["renewloft"]),
        json=alert_payload(key="renewloft:1", summary="newer v2", priority="normal", at="2025-12-25T09:01:00+05:30"),
    ).json()
    aid = r1["accepted"][0]["id"]
    clk.advance(60)
    r2 = c.post(
        "/api/v1/alerts",
        headers=auth(tok["renewloft"]),
        json=alert_payload(key="renewloft:2", summary="older v1", priority="urgent", at="2025-12-25T09:00:00+05:30"),
    ).json()
    assert r2["accepted"][0] == {"key": "renewloft:2", "id": aid, "folded": True}
    al = c.get(f"/api/v1/alerts/{aid}", headers=auth(tok["read"])).json()["alert"]
    assert al["count"] == 2
    assert al["summary"] == "newer v2"
    assert al["priority"] == "urgent"
    assert al["first_at"] == "2025-12-25T09:00:00+05:30"
    assert al["last_at"] == "2025-12-25T09:01:00+05:30"
    assert al["revision"] == 2

    # Test B: claimed alert is NEVER folded into → creates a new open alert.
    claimed = c.post("/api/v1/alerts/claim", headers=auth(tok["sweep"]), json={}).json()["alerts"][0]
    clk.advance(30)
    r3 = c.post(
        "/api/v1/alerts",
        headers=auth(tok["renewloft"]),
        json=alert_payload(key="renewloft:3", summary="after claim"),
    ).json()
    aid2 = r3["accepted"][0]["id"]
    assert aid2 != aid and r3["accepted"][0]["folded"] is False

    # Resolve alert 1, post again 20 s later → NEVER folds into resolved.
    c.post(f"/api/v1/alerts/{aid}/resolve", headers=auth(tok["sweep"]),
           json={"note": "done", "lease_id": claimed["lease_id"]})
    # Claim & resolve alert 2, then post within 10 min → creates alert 3.
    cl2 = c.post(f"/api/v1/alerts/{aid2}/claim", headers=auth(tok["sweep"])).json()["alert"]
    c.post(f"/api/v1/alerts/{aid2}/resolve", headers=auth(tok["sweep"]),
           json={"note": "done 2", "lease_id": cl2["lease_id"]})
    clk.advance(20)
    r4 = c.post("/api/v1/alerts", headers=auth(tok["renewloft"]), json=alert_payload(key="renewloft:4")).json()
    assert r4["accepted"][0]["id"] != aid2 and r4["accepted"][0]["folded"] is False

    # Test C: >600 s window & empty object never fold.
    clk.advance(601)
    r5 = c.post("/api/v1/alerts", headers=auth(tok["renewloft"]), json=alert_payload(key="renewloft:5")).json()
    assert r5["accepted"][0]["id"] != r4["accepted"][0]["id"] and r5["accepted"][0]["folded"] is False

    e1 = c.post("/api/v1/alerts", headers=auth(tok["renewloft"]),
                json=alert_payload(key="renewloft:e1", obj="")).json()["accepted"][0]
    e2 = c.post("/api/v1/alerts", headers=auth(tok["renewloft"]),
                json=alert_payload(key="renewloft:e2", obj="")).json()["accepted"][0]
    assert e1["id"] != e2["id"] and e2["folded"] is False


def test_rule3_no_loops_and_fetch_tool_guard(env):
    c, tok = env["client"], env["tokens"]
    _add_playbook(env, "renewloft.entry.created", read_tool="get_entry", allow_agent=False)

    # Agent actor with needs="agent" → downgraded to info.
    r1 = c.post(
        "/api/v1/alerts",
        headers=auth(tok["renewloft"]),
        json=alert_payload(
            key="renewloft:ag1",
            actor={"type": "agent", "name": "pingbuddy", "via": "mcp"},
            needs="agent",
        ),
    ).json()
    al1 = c.get(f"/api/v1/alerts/{r1['accepted'][0]['id']}", headers=auth(tok["read"])).json()["alert"]
    assert al1["needs"] == "info" and al1["status"] == "info"
    assert c.post("/api/v1/alerts/claim", headers=auth(tok["sweep"]), json={}).json()["alerts"] == []

    # Dangerous write tool in fetch is stripped (Ruling #2).
    bad = c.post(
        "/api/v1/alerts",
        headers=auth(tok["renewloft"]),
        json=alert_payload(
            key="renewloft:badfetch",
            fetch={"tool": "mark_cancelled", "arguments": {"id": 412}},
        ),
    ).json()["accepted"][0]["id"]
    claimed = c.post("/api/v1/alerts/claim", headers=auth(tok["sweep"]), json={}).json()["alerts"][0]
    assert claimed["id"] == bad
    assert claimed["fetch"] is None
    assert claimed["fetch_blocked"] is True

    # Allowed read_tool passes through intact.
    good = c.post(
        "/api/v1/alerts",
        headers=auth(tok["renewloft"]),
        json=alert_payload(
            key="renewloft:goodfetch",
            obj="entry:999",
            fetch={"tool": "get_entry", "arguments": {"id": 999}},
        ),
    ).json()["accepted"][0]["id"]
    cl_good = c.post(f"/api/v1/alerts/{good}/claim", headers=auth(tok["sweep"])).json()["alert"]
    assert cl_good["fetch"] == {"tool": "get_entry", "arguments": {"id": 999}}
    assert cl_good["fetch_blocked"] is False

    # Opt-in allow_agent_actors lets agent changes create open alerts.
    _add_playbook(env, "renewloft.entry.created", read_tool="get_entry", allow_agent=True)
    r2 = c.post(
        "/api/v1/alerts",
        headers=auth(tok["renewloft"]),
        json=alert_payload(
            key="renewloft:ag2",
            obj="entry:777",
            actor={"type": "agent", "name": "helper", "via": "mcp"},
            needs="agent",
        ),
    ).json()["accepted"][0]["id"]
    assert c.get(f"/api/v1/alerts/{r2}", headers=auth(tok["read"])).json()["alert"]["status"] == "open"


def test_rule4_and_5_leases_credential_binding_expiry_and_cooldown(env):
    c, tok, clk = env["client"], env["tokens"], env["clock"]
    _add_playbook(env, "renewloft.entry.created")
    aid = c.post("/api/v1/alerts", headers=auth(tok["renewloft"]), json=alert_payload()).json()["accepted"][0]["id"]

    # GET /alerts must NOT expose lease_id.
    cl = c.post("/api/v1/alerts/claim", headers=auth(tok["sweep"]), json={"lease_seconds": 900}).json()["alerts"][0]
    assert cl["lease_id"].startswith("pdl_")
    public_al = c.get(f"/api/v1/alerts/{aid}", headers=auth(tok["read"])).json()["alert"]
    assert "lease_id" not in public_al

    # Another credential presenting the same lease_id gets 409 (Critic #5).
    steal = c.post(
        f"/api/v1/alerts/{aid}/resolve",
        headers=auth(tok["sweep2"]),
        json={"note": "stolen", "lease_id": cl["lease_id"]},
    )
    assert steal.status_code == 409

    # Renew extends lease.
    clk.advance(600)
    ren = c.post(
        f"/api/v1/alerts/{aid}/renew",
        headers=auth(tok["sweep"]),
        json={"lease_id": cl["lease_id"], "lease_seconds": 900},
    )
    assert ren.status_code == 200

    # At exact lease_until (900 s later), direct claim_one expires stale lease atomically & claims it!
    clk.advance(900)
    reclaimed = c.post(f"/api/v1/alerts/{aid}/claim", headers=auth(tok["sweep2"]))
    assert reclaimed.status_code == 200
    cl2 = reclaimed.json()["alert"]
    assert cl2["expired_count"] == 1
    assert cl2["lease_id"] != cl["lease_id"]

    # Original claimant gets 409; new claimant releases with 300 s cooldown.
    assert c.post(f"/api/v1/alerts/{aid}/resolve", headers=auth(tok["sweep"]),
                  json={"note": "late", "lease_id": cl["lease_id"]}).status_code == 409
    rel = c.post(f"/api/v1/alerts/{aid}/release", headers=auth(tok["sweep2"]),
                 json={"reason": "MCP down", "lease_id": cl2["lease_id"], "retry_after_s": 300})
    assert rel.status_code == 200
    assert rel.json()["alert"]["last_release_reason"] == "MCP down"
    assert c.post("/api/v1/alerts/claim", headers=auth(tok["sweep"]), json={}).json()["alerts"] == []
    clk.advance(301)
    assert len(c.post("/api/v1/alerts/claim", headers=auth(tok["sweep"]), json={}).json()["alerts"]) == 1


def test_rule6_playbooks_new_kinds_and_info_conversion(env, stub_http: StubHTTP):
    c, tok = env["client"], env["tokens"]
    # Add 5 unrelated playbooks to prove claim_alerts stays tiny.
    for i in range(5):
        _add_playbook(env, f"other{i}.item.created", instructions=f"Playbook {i}")
    # Configure webhook for clip kind.
    wh_id = c.post(
        "/api/v1/webhooks",
        headers=auth(tok["session"]),
        json={"name": "Clip hook", "kind": "paperloft.clip.created", "url": f"{stub_http.url}/hook"},
    ).json()["webhook"]["id"]

    aid = c.post(
        "/api/v1/alerts",
        headers=auth(tok["session"]),
        json=alert_payload(key="paperloft:1", app="paperloft", kind="paperloft.clip.created", obj="clip:1"),
    ).json()["accepted"][0]["id"]

    # Unmapped kind appears in new_kinds and is skipped by default claim_alerts.
    ov = c.get("/api/v1/overview", headers=auth(tok["read"])).json()
    assert [nk["kind"] for nk in ov["new_kinds"]] == ["paperloft.clip.created"]
    cl_empty = c.post("/api/v1/alerts/claim", headers=auth(tok["sweep"]), json={}).json()
    assert cl_empty["alerts"] == [] and cl_empty["unmapped_open"] == 1

    # Switch kind to info → converts open alert to info & skips pending webhook delivery! (Critic #4)
    res = _add_playbook(env, "paperloft.clip.created", mode="info", instructions="Ignore")
    assert res["updated_open"] == 1
    assert c.get(f"/api/v1/alerts/{aid}", headers=auth(tok["read"])).json()["alert"]["status"] == "info"
    dels = c.get(f"/api/v1/webhooks/{wh_id}/deliveries", headers=auth(tok["session"])).json()["deliveries"]
    assert dels[0]["status"] == "skipped"
    assert c.post(f"/api/v1/alerts/{aid}/claim", headers=auth(tok["sweep"])).status_code == 409
    assert c.post(f"/api/v1/alerts/{aid}/reopen", headers=auth(tok["session"])).status_code == 409

    # Write handle playbook for katori → claim returns ONLY katori's playbook (not all 6).
    _add_playbook(env, "katori.meal.created", read_tool="get_meal", instructions="Analyse meal.")
    c.post("/api/v1/alerts", headers=auth(tok["katori"]),
           json=alert_payload(key="katori:1", app="katori", kind="katori.meal.created", obj="meal:1",
                              fetch={"tool": "get_meal", "arguments": {"id": 1}}))
    claimed = c.post("/api/v1/alerts/claim", headers=auth(tok["sweep"]), json={}).json()
    assert len(claimed["alerts"]) == 1
    assert list(claimed["playbooks"].keys()) == ["katori.meal.created"]


def test_rule7_needs_me_one_mail_retries_cancel_and_plaintext(env, stub_http: StubHTTP):
    c, tok, clk = env["client"], env["tokens"], env["clock"]
    _add_playbook(env, "renewloft.entry.created")

    # Configure Ping Mail.
    c.patch(
        "/api/v1/settings",
        headers=auth(tok["session"]),
        json={"mail": {"enabled": True, "url": stub_http.url, "key": "smk_secret_1234"}},
    )
    stub_http.requests.clear()

    # Alert with malicious characters & newlines in summary/question (Rule 10 plain-text safety).
    aid = c.post(
        "/api/v1/alerts",
        headers=auth(tok["renewloft"]),
        json=alert_payload(key="renewloft:nm1", summary="<script>x</script>\r\nBcc: evil@example.com"),
    ).json()["accepted"][0]["id"]
    cl = c.post("/api/v1/alerts/claim", headers=auth(tok["sweep"]), json={}).json()["alerts"][0]
    nm = c.post(
        f"/api/v1/alerts/{aid}/needs-me",
        headers=auth(tok["sweep"]),
        json={"question": "Merge receipts?\r\nInjected-Header: bad", "lease_id": cl["lease_id"]},
    )
    assert nm.status_code == 200
    assert nm.json()["mail_sent"] is True
    assert len(stub_http.requests) == 1
    mail_body = stub_http.requests[0]["body"]
    assert mail_body["dedupe"] == f"pingdesk:alert:{aid}"
    assert mail_body["needs_reply"] is True
    assert "\r" not in mail_body["subject"] and "\n" not in mail_body["subject"]

    # Second needs_me → 409; reopen + re-claim + a new question → its own mail.
    assert c.post(f"/api/v1/alerts/{aid}/needs-me", headers=auth(tok["sweep"]),
                  json={"question": "again", "lease_id": cl["lease_id"]}).status_code == 409
    assert c.post(f"/api/v1/alerts/{aid}/reopen", headers=auth(tok["session"])).status_code == 200
    cl2 = c.post("/api/v1/alerts/claim", headers=auth(tok["sweep"]), json={}).json()["alerts"][0]
    nm2 = c.post(f"/api/v1/alerts/{aid}/needs-me", headers=auth(tok["sweep"]),
                 json={"question": "second ask", "lease_id": cl2["lease_id"]}).json()
    assert nm2["mail_sent"] is True
    assert len(stub_http.requests) == 2
    assert stub_http.requests[1]["body"]["dedupe"] == f"pingdesk:alert:{aid}:q2"

    # Transient failure → queued retry → owner dismisses before retry → retry cancels with 0 extra sends (Critic #7)!
    stub_http.handler = lambda rec: (503, {}, {"detail": "down"}) if rec["path"].endswith("/mails") else (200, {}, {"ok": True})
    aid2 = c.post("/api/v1/alerts", headers=auth(tok["renewloft"]),
                  json=alert_payload(key="renewloft:nm2", obj="entry:555")).json()["accepted"][0]["id"]
    cl3 = c.post("/api/v1/alerts/claim", headers=auth(tok["sweep"]), json={}).json()["alerts"][0]
    res_fail = c.post(f"/api/v1/alerts/{aid2}/needs-me", headers=auth(tok["sweep"]),
                      json={"question": "Wait?", "lease_id": cl3["lease_id"]}).json()
    assert res_fail["mail_sent"] is False
    assert res_fail["alert"]["mail_status"] == "retry"
    tries_so_far = len([r for r in stub_http.requests if r["method"] == "POST" and r["path"].endswith("/mails")])

    c.post(f"/api/v1/alerts/{aid2}/dismiss", headers=auth(tok["session"]), json={"note": "Handled myself"})
    clk.advance(120)
    env["app"].state.desk.run_tick()
    assert len([r for r in stub_http.requests if r["method"] == "POST" and r["path"].endswith("/mails")]) == tries_so_far  # Stale retry cancelled!

    # Changing Ping Mail origin clears retained key (Critic #3).
    stub_http.handler = None
    st_after = c.patch(
        "/api/v1/settings",
        headers=auth(tok["session"]),
        json={"mail": {"url": "http://127.0.0.1:9999"}},
    ).json()
    assert st_after["mail"]["key_last4"] == ""


def test_rule8_webhooks_slim_payload_encrypted_origin_and_retries(env, stub_http: StubHTTP):
    c, tok, clk = env["client"], env["tokens"], env["clock"]
    # Huge 8000-byte playbook must never break webhook payload size (Critic #6).
    _add_playbook(env, "katori.meal.created", instructions="A" * 7900)

    wh = c.post(
        "/api/v1/webhooks",
        headers=auth(tok["session"]),
        json={
            "name": "Katori hook",
            "kind": "katori.meal.created",
            "min_priority": "normal",
            "url": f"{stub_http.url}/api/v1/events/7/pbe_super_secret_token",
            "bearer_token": "tok_secret_9999",
        },
    ).json()["webhook"]
    assert wh["origin"] == stub_http.url
    assert wh["has_url"] is True and wh["has_token"] is True and wh["token_last4"] == "9999"
    assert "pbe_super_secret_token" not in str(wh)

    # 503 twice then 202 → delivered on attempt 3.
    calls = {"n": 0}
    def flaky(rec):
        calls["n"] += 1
        if calls["n"] <= 2:
            return 503, {}, {"detail": "busy"}
        return 202, {}, {"ok": True}

    stub_http.handler = flaky
    aid = c.post(
        "/api/v1/alerts",
        headers=auth(tok["katori"]),
        json=alert_payload(key="katori:wh1", app="katori", kind="katori.meal.created", obj="meal:1"),
    ).json()["accepted"][0]["id"]
    desk = env["app"].state.desk
    desk.run_tick()
    clk.advance(16)
    desk.run_tick()
    clk.advance(61)
    desk.run_tick()

    dels = c.get(f"/api/v1/webhooks/{wh['id']}/deliveries", headers=auth(tok["session"])).json()["deliveries"]
    assert dels[0]["status"] == "delivered" and dels[0]["attempts"] == 3
    sent_payload = stub_http.requests[-1]["body"]
    assert set(sent_payload["alert"].keys()) == {"id", "app", "kind", "priority", "count"}
    assert "playbook" not in sent_payload
    assert stub_http.requests[-1]["auth"] == "Bearer tok_secret_9999"

    # 302 redirect fails immediately without retry (Critic #6).
    stub_http.handler = lambda rec: (302, {"Location": "http://127.0.0.1:1/evil"}, None)
    c.post("/api/v1/alerts", headers=auth(tok["katori"]),
           json=alert_payload(key="katori:wh2", app="katori", kind="katori.meal.created", obj="meal:2"))
    desk.run_tick()
    dels2 = c.get(f"/api/v1/webhooks/{wh['id']}/deliveries", headers=auth(tok["session"])).json()["deliveries"]
    assert dels2[0]["status"] == "failed" and dels2[0]["attempts"] == 1
    assert "pbe_super_secret_token" not in dels2[0]["error"]

    # Changing webhook origin clears saved bearer token & skips pending deliveries (Critic #3).
    stub_http.handler = lambda rec: (503, {}, None)
    c.post("/api/v1/alerts", headers=auth(tok["katori"]),
           json=alert_payload(key="katori:wh3", app="katori", kind="katori.meal.created", obj="meal:3"))
    updated = c.patch(
        f"/api/v1/webhooks/{wh['id']}",
        headers=auth(tok["session"]),
        json={"url": "http://127.0.0.1:19999/other"},
    ).json()["webhook"]
    assert updated["has_token"] is False and updated["token_last4"] == ""
    dels3 = c.get(f"/api/v1/webhooks/{wh['id']}/deliveries", headers=auth(tok["session"])).json()["deliveries"]
    assert dels3[0]["status"] == "skipped"


def test_rule9_and_10_retention_revisions_dates_since_and_fts(env):
    c, tok, clk = env["client"], env["tokens"], env["clock"]
    _add_playbook(env, "renewloft.entry.created")

    # Revision conflict check (Critic #9 / Ruling).
    aid = c.post("/api/v1/alerts", headers=auth(tok["renewloft"]),
                 json=alert_payload(key="renewloft:rev1", summary="Pay ₹999 for fiber:plan")).json()["accepted"][0]["id"]
    c.post("/api/v1/alerts", headers=auth(tok["renewloft"]),
           json=alert_payload(key="renewloft:rev2", summary="Pay ₹1,099 for fiber:plan"))
    # Now revision is 2; stale if_revision=1 returns 409.
    assert c.post(f"/api/v1/alerts/{aid}/dismiss", headers=auth(tok["session"]),
                  json={"note": "old", "if_revision": 1}).status_code == 409
    assert c.post(f"/api/v1/alerts/{aid}/dismiss", headers=auth(tok["session"]),
                  json={"note": "ok", "if_revision": 2}).status_code == 200

    # FTS search with punctuation never crashes.
    qres = c.get("/api/v1/alerts", headers=auth(tok["read"]), params={"q": 'entry:412 "fiber:plan'}).json()
    assert len(qres["alerts"]) == 1

    # Retention deletes 31-day-old dismissed/info but keeps open/needs_me.
    open_id = c.post("/api/v1/alerts", headers=auth(tok["renewloft"]),
                     json=alert_payload(key="renewloft:keep", obj="entry:keep")).json()["accepted"][0]["id"]
    clk.advance(31 * 86400)
    purged = env["app"].state.desk.run_retention()
    assert purged["alerts"] >= 1
    assert c.get(f"/api/v1/alerts/{aid}", headers=auth(tok["read"])).status_code == 404
    assert c.get(f"/api/v1/alerts/{open_id}", headers=auth(tok["read"])).status_code == 200

    # Critic #10: `last 7 days` covers exactly 7 calendar dates inclusive (today minus 6 days).
    dec25 = datetime(2026, 12, 25, 14, 0, tzinfo=ZoneInfo("Asia/Kolkata")).timestamp()
    clk.t = dec25
    since_7 = c.get("/api/v1/since", headers=auth(tok["read"]), params={"from": "last 7 days", "to": "now"}).json()
    assert since_7["from"] == "2026-12-19T00:00:00+05:30"

    # Critic #10: 35 active apps with max_items=30 → hard cap strictly ≤ 30, all 35 apps listed with counts!
    for i in range(35):
        a_slug = f"app{i:02d}"
        c.post(
            "/api/v1/alerts",
            headers=auth(tok["session"]),
            json=alert_payload(key=f"{a_slug}:1", app=a_slug, kind=f"{a_slug}.item.created", obj="i:1",
                               summary=f"Change from {a_slug}", at="2026-12-25T13:00:00+05:30"),
        )
    digest = c.get("/api/v1/since", headers=auth(tok["read"]),
                   params={"from": "today", "to": "now", "max_items": 30}).json()
    assert len(digest["apps"]) == 35
    total_shown = sum(a["shown"] for a in digest["apps"])
    assert total_shown == 30
    zero_shown = [a for a in digest["apps"] if a["shown"] == 0]
    assert len(zero_shown) == 5 and all(a["more"] == 1 and a["total"] == 1 for a in zero_shown)


def test_info_mode_reapplied_on_release_and_expiry_and_lease_free_resolve(env):
    c, tok, clk = env["client"], env["tokens"], env["clock"]
    _add_playbook(env, "renewloft.entry.created", instructions="Handle")

    # Lease-free resolve allowed for full/session on open, forbidden for sweep on open & for full on claimed.
    open_id = c.post("/api/v1/alerts", headers=auth(tok["renewloft"]),
                     json=alert_payload(key="rn:lf1", obj="entry:lf1")).json()["accepted"][0]["id"]
    assert c.post(f"/api/v1/alerts/{open_id}/resolve", headers=auth(tok["sweep"]),
                  json={"note": "no lease"}).status_code == 409
    assert c.post(f"/api/v1/alerts/{open_id}/resolve", headers=auth(tok["full"]),
                  json={"note": "owner resolved directly"}).status_code == 200

    # Two claimed alerts; switch playbook to info while both are claimed.
    id_rel = c.post("/api/v1/alerts", headers=auth(tok["renewloft"]),
                    json=alert_payload(key="rn:rel", obj="entry:rel")).json()["accepted"][0]["id"]
    id_exp = c.post("/api/v1/alerts", headers=auth(tok["renewloft"]),
                    json=alert_payload(key="rn:exp", obj="entry:exp")).json()["accepted"][0]["id"]
    cl_rel = c.post(f"/api/v1/alerts/{id_rel}/claim", headers=auth(tok["sweep"]), json={"lease_seconds": 300}).json()["alert"]
    c.post(f"/api/v1/alerts/{id_exp}/claim", headers=auth(tok["sweep"]), json={"lease_seconds": 300})

    # Full key cannot lease-free resolve a claimed alert.
    assert c.post(f"/api/v1/alerts/{id_rel}/resolve", headers=auth(tok["full"]),
                  json={"note": "steal"}).status_code == 409

    # Switch playbook to info → release and expiry both convert the alerts to info (Critic #4).
    _add_playbook(env, "renewloft.entry.created", mode="info", instructions="Ignore")
    rel_res = c.post(f"/api/v1/alerts/{id_rel}/release", headers=auth(tok["sweep"]),
                     json={"reason": "busy", "lease_id": cl_rel["lease_id"]}).json()["alert"]
    assert rel_res["status"] == "info"

    clk.advance(301)
    assert c.get(f"/api/v1/alerts/{id_exp}", headers=auth(tok["read"])).json()["alert"]["status"] == "info"

