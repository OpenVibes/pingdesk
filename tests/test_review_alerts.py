"""Folding, times, answers and mails: whose words end up on which alert."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from typing import Any

from pingdesk.db import DB

from .conftest import StubHTTP, alert_payload, auth

U = "/api/v1"


def _playbook(env, allow_agents: bool = False) -> None:
    r = env["client"].put(
        f"{U}/playbooks/renewloft.entry.created",
        headers=auth(env["tokens"]["full"]),
        json={"mode": "handle", "instructions": "Organize it.", "allow_agent_actors": allow_agents},
    )
    assert r.status_code == 200


def _post(env, who: str, **kw: Any) -> dict[str, Any]:
    r = env["client"].post(f"{U}/alerts", headers=auth(env["tokens"][who]), json=alert_payload(**kw))
    return r.json()["accepted"][0]


def _get(env, alert_id: int) -> dict[str, Any]:
    return env["client"].get(f"{U}/alerts/{alert_id}", headers=auth(env["tokens"]["read"])).json()["alert"]


def _ask(env, alert_id: int, question: str) -> dict[str, Any]:
    c, h = env["client"], auth(env["tokens"]["sweep"])
    lease = c.post(f"{U}/alerts/{alert_id}/claim", headers=h).json()["alert"]["lease_id"]
    return c.post(f"{U}/alerts/{alert_id}/needs-me", headers=h, json={"question": question, "lease_id": lease}).json()


def _mail_on(env, stub: StubHTTP, replies: dict[int, str]) -> list[int]:
    """Fake Ping Mail numbering its mails from 1; returns the list of mail ids asked for replies."""
    posted, polled = [0], []

    def handler(rec: dict[str, Any]):
        if "/replies" in rec["path"]:
            mid = int(rec["path"].split("/mails/")[1].split("/")[0])
            polled.append(mid)
            return 200, {}, {"replies": [{"body": replies[mid]}] if mid in replies else []}
        if rec["path"].endswith("/mails"):
            posted[0] += 1
            return 201, {}, {"mail": {"id": posted[0]}}
        return 200, {}, {"ok": True}

    stub.handler = handler
    r = env["client"].patch(f"{U}/settings", headers=auth(env["tokens"]["session"]),
                            json={"mail": {"enabled": True, "url": stub.url, "key": "smk_test"}})
    assert r.json()["mail"]["ok"] is True
    return polled


def test_answered_alert_never_takes_in_a_new_request(env):
    _playbook(env)
    first = _post(env, "renewloft", key="r:1", summary="Cancel the Foo trial?")["id"]
    _ask(env, first, "OK to cancel Foo?")
    env["client"].post(f"{U}/alerts/{first}/reopen", headers=auth(env["tokens"]["session"]), json={"answer": "Yes"})
    second = _post(env, "renewloft", key="r:2", summary="Cancel everything")
    assert second["folded"] is False and second["id"] != first
    assert _get(env, first)["summary"] == "Cancel the Foo trial?" and _get(env, first)["answer"] == "Yes"
    assert _get(env, second["id"])["answer"] == ""
    # The new one folds as usual.
    assert _post(env, "renewloft", key="r:3", summary="Cancel everything, again")["id"] == second["id"]


def test_reply_to_an_old_question_never_answers_a_new_one(env, stub_http: StubHTTP):
    _playbook(env)
    replies: dict[int, str] = {}
    polled = _mail_on(env, stub_http, replies)
    aid = _post(env, "renewloft", key="r:1")["id"]
    assert _ask(env, aid, "Merge the two entries?")["mail_id"] == 1
    env["client"].post(f"{U}/alerts/{aid}/reopen", headers=auth(env["tokens"]["session"]), json={})
    assert _get(env, aid)["mail_status"] == "none" and _get(env, aid)["mail_id"] is None

    second = _ask(env, aid, "Delete the entry for good?")
    assert second["mail_sent"] is True and second["mail_id"] == 2
    replies[1] = "Yes, do it"
    env["app"].state.desk.run_tick()
    assert _get(env, aid)["status"] == "needs_me" and polled == [2]
    replies[2] = "No, keep it"
    env["app"].state.desk.run_tick()
    assert _get(env, aid)["answer"] == "No, keep it"


def test_question_left_on_an_old_mail_by_the_first_version(env, stub_http: StubHTTP):
    """A live database can hold a second question that still points at the first question's mail."""
    _playbook(env)
    _mail_on(env, stub_http, {1: "Yes"})
    aid = _post(env, "renewloft", key="r:1")["id"]
    _ask(env, aid, "First?")
    env["app"].state.db.x("UPDATE alerts SET revision=revision+3, question='Second?' WHERE id=?", (aid,))
    env["app"].state.desk.run_tick()
    assert _get(env, aid)["status"] == "needs_me"


def test_mail_that_arrives_after_a_reopen_is_not_kept(env, stub_http: StubHTTP):
    _playbook(env)
    _mail_on(env, stub_http, {})
    aid = _post(env, "renewloft", key="r:1")["id"]
    inner = stub_http.handler

    def reopen_meanwhile(rec: dict[str, Any]):
        if rec["path"].endswith("/mails"):
            c = sqlite3.connect(env["data"] / "pingdesk.db", timeout=5)
            with c:
                c.execute("UPDATE alerts SET status='open', revision=revision+1, mail_revision=NULL WHERE id=?", (aid,))
            c.close()
        return inner(rec)

    stub_http.handler = reopen_meanwhile
    assert _ask(env, aid, "Merge?")["mail_sent"] is False
    assert _get(env, aid)["mail_id"] is None


def test_every_waiting_mail_is_asked_in_turn(env, stub_http: StubHTTP):
    _playbook(env)
    polled = _mail_on(env, stub_http, {25: "Yes"})
    for i in range(25):
        aid = _post(env, "renewloft", key=f"r:{i}", obj=f"entry:{i}")["id"]
        assert _ask(env, aid, "Keep it?")["mail_sent"] is True
    env["app"].state.desk.run_tick()
    env["app"].state.desk.run_tick()
    assert set(polled) == set(range(1, 26))
    assert _get(env, aid)["answer"] == "Yes"


def test_keys_fold_only_into_their_own_alerts(env):
    for key, who, summary in (("r:1", "renewloft", "Owner deleted entry 412"), ("x", "post_unpinned", "Nothing happened"),
                              ("y", "sweep", "Nor here")):
        got = _post(env, who, key=key, kind="renewloft.entry.deleted", needs="info", summary=summary)
        assert got["folded"] is False
    again = _post(env, "renewloft", key="r:2", kind="renewloft.entry.deleted", needs="info", summary="Restored")
    assert again == {"key": "r:2", "id": 1, "folded": True}
    assert _get(env, 1)["summary"] == "Restored" and _get(env, 1)["actor"]["type"] == "me"


def test_a_time_in_the_future_is_stored_as_now(env):
    h = auth(env["tokens"]["read"])
    _post(env, "renewloft", key="r:1", needs="info", summary="old", at="2099-01-01T00:00:00Z")
    env["clock"].advance(30)
    _post(env, "renewloft", key="r:2", needs="info", summary="new")
    assert _get(env, 1)["summary"] == "new" and _get(env, 1)["count"] == 2
    assert env["client"].get(f"{U}/since", params={"from": "today", "to": "now"}, headers=h).json()["total"] == 1
    # A row the first version stored with a future time takes in newer posts too.
    env["app"].state.db.x("UPDATE alerts SET last_at=4070908800 WHERE id=1")
    env["clock"].advance(30)
    _post(env, "renewloft", key="r:3", needs="info", summary="newest")
    assert _get(env, 1)["summary"] == "newest" and _get(env, 1)["last_at"].startswith("2025-")


def test_flood_from_one_app_leaves_the_others_in_since(env):
    c, tok = env["client"], env["tokens"]
    _post(env, "renewloft", key="mine", needs="info", summary="Important")
    env["clock"].advance(5)
    for batch in range(21):
        items = [alert_payload(key=f"f{batch}-{i}", app="spam", kind="spam.noise.made", obj="", needs="info")
                 for i in range(100)]
        assert c.post(f"{U}/alerts", headers=auth(tok["post_unpinned"]), json={"alerts": items}).status_code == 200
    got = c.get(f"{U}/since", params={"from": "today", "to": "now", "max_items": 5}, headers=auth(tok["read"])).json()
    assert got["total"] == 2101
    assert [(a["app"], a["total"], a["shown"], a["more"]) for a in got["apps"]] == [("spam", 2100, 4, 2096), ("renewloft", 1, 1, 0)]
    assert got["apps"][0]["by_kind"] == {"spam.noise.made": 2100}


def test_agent_work_opens_only_when_the_playbook_allows_it(env):
    work = {"actor": {"type": "agent", "name": "a", "via": "mcp"}, "needs": "agent"}
    for who in ("full", "sweep", "post_unpinned"):
        assert _get(env, _post(env, who, key="no-playbook", **work)["id"])["status"] == "info"
    _playbook(env, allow_agents=False)
    assert _get(env, _post(env, "full", key="not-allowed", obj="entry:1", **work)["id"])["status"] == "info"
    _playbook(env, allow_agents=True)
    opened = _get(env, _post(env, "full", key="allowed", obj="entry:2", **work)["id"])
    assert opened["status"] == "open" and opened["actor"]["type"] == "agent"
    # An agent that only reports stays info, and can't sign as the owner.
    assert _get(env, _post(env, "full", key="report", obj="entry:3", needs="info")["id"])["status"] == "info"
    assert _get(env, _post(env, "full", key="as-owner", obj="entry:4")["id"])["actor"]["type"] == "agent"


def test_one_broken_alert_is_refused_and_the_batch_goes_on(env):
    c, tok = env["client"], env["tokens"]
    items = [alert_payload(key="good", obj="a"), alert_payload(key="day", at="2026-02-30"),
             alert_payload(key="emoji", summary="cut \ud83d"), alert_payload(key="key\ud83d"),
             alert_payload(key="good2", obj="b")]
    r = c.post(f"{U}/alerts", headers={**auth(tok["renewloft"]), "Content-Type": "application/json"},
               content=json.dumps({"alerts": items}))
    assert r.status_code == 200
    assert [a["key"] for a in r.json()["accepted"]] == ["good", "good2"]
    assert [a["key"] for a in r.json()["rejected"]] == ["day", "emoji", "key?"]


def test_database_of_the_first_version_is_upgraded_in_place(env, tmp_path: Path):
    aid = _post(env, "renewloft", key="r:1")["id"]
    old = tmp_path / "old.db"
    with sqlite3.connect(env["data"] / "pingdesk.db") as src, sqlite3.connect(old) as dst:
        src.backup(dst)
        dst.execute("DROP INDEX idx_alert_keys_alert")
        dst.execute("UPDATE schema_version SET version=4")
    db = DB(old)
    assert db.val("SELECT version FROM schema_version") == 5
    assert db.val("SELECT 1 FROM sqlite_master WHERE name='idx_alert_keys_alert'") == 1
    assert db.one("SELECT id, key FROM alerts") == {"id": aid, "key": "r:1"}
    db.close_thread()


def test_counts_in_since_and_in_a_filtered_claim_fit_together(env):
    c, tok = env["client"], env["tokens"]
    _playbook(env)
    for i in range(3):                                      # three edits of one thing fold into one alert
        _post(env, "renewloft", key=f"e{i}", obj="entry:1")
    _post(env, "renewloft", key="other", obj="entry:2")
    c.put(f"{U}/playbooks/katori.meal.waiting", headers=auth(tok["full"]), json={"mode": "handle", "instructions": "Look."})
    _post(env, "post_unpinned", key="m", app="katori", kind="katori.meal.waiting", obj="meal:1", needs="info")
    env["app"].state.db.x("UPDATE alerts SET status='open', needs='agent' WHERE app='katori'")
    row = c.get(f"{U}/since", params={"from": "today", "to": "now", "app": "renewloft"}, headers=auth(tok["read"])).json()["apps"][0]
    assert row["total"] == 2 and row["by_kind"] == {"renewloft.entry.created": 2}
    claim = lambda **kw: c.post(f"{U}/alerts/claim", headers=auth(tok["sweep"]), json={"limit": 1, **kw}).json()  # noqa: E731
    assert claim(app="renewloft")["remaining_open"] == 1
    assert claim(kind="renewloft.entry.created")["remaining_open"] == 0
    assert claim()["remaining_open"] == 0


def test_only_the_owner_of_the_folder_can_read_the_database(tmp_path: Path):
    path = tmp_path / "pingdesk.db"
    path.touch(0o644)                                       # as the first version left it
    db = DB(path)
    db.set_meta("x", 1)
    assert {f.stat().st_mode & 0o777 for f in tmp_path.glob("pingdesk.db*")} == {0o600}
