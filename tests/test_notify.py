"""Tests for pingdesk/notify.py: standalone stdlib outbox sender."""

from __future__ import annotations

import ast
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sqlite3
import sys
import threading
import time
from typing import Any

import pytest

from pingdesk.notify import Notifier, init_outbox


class _StubCenter:
    """Tiny local HTTP server simulating Pingdesk /api/v1/alerts."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.handler_fn: Any = None
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length else b""
                try:
                    body = json.loads(raw.decode("utf-8")) if raw else {}
                except ValueError:
                    body = raw.decode("utf-8", errors="replace")
                rec = {
                    "path": self.path,
                    "auth": self.headers.get("Authorization", ""),
                    "body": body,
                }
                parent.requests.append(rec)
                if parent.handler_fn:
                    status, headers, resp_body = parent.handler_fn(rec)
                else:
                    alerts = body.get("alerts") if isinstance(body, dict) else [body]
                    status = 200
                    headers = {}
                    resp_body = {
                        "accepted": [{"key": a["key"], "id": i + 1, "folded": False} for i, a in enumerate(alerts)],
                        "rejected": [],
                    }
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                if resp_body is not None:
                    data = json.dumps(resp_body).encode("utf-8")
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                else:
                    self.end_headers()

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.srv.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self._th = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self._th.start()

    def close(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture()
def stub():
    s = _StubCenter()
    yield s
    s.close()


def _make_db(tmp_path: Path) -> Path:
    db = tmp_path / "app.sqlite"
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE entries(id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT)")
        init_outbox(c)
    return db


def test_stdlib_only():
    src = (Path(__file__).resolve().parents[1] / "pingdesk" / "notify.py").read_text("utf-8")
    tree = ast.parse(src)
    allowed = sys.stdlib_module_names | {"__future__"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] in allowed
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert node.module.split(".")[0] in allowed


def test_disabled_writes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("NOTIFY_URL", raising=False)
    monkeypatch.delenv("NOTIFY_KEY", raising=False)
    db = _make_db(tmp_path)
    n = Notifier.from_env("renewloft", db)
    assert not n.enabled
    with sqlite3.connect(db) as c:
        got = n.enqueue(
            c,
            kind="renewloft.entry.created",
            object="entry:1",
            summary="Should not write",
            actor={"type": "me", "name": "phone", "via": "phone"},
            needs="agent",
        )
    assert got is None
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT COUNT(*) FROM notify_outbox").fetchone()[0] == 0


def test_transactional_commit_and_rollback(tmp_path: Path, stub: _StubCenter):
    db = _make_db(tmp_path)
    n = Notifier("renewloft", db, url=stub.url, key="pdk_test123", tz="Asia/Kolkata")

    # Rolled-back transaction writes nothing to outbox.
    c = sqlite3.connect(db)
    try:
        c.execute("INSERT INTO entries(title) VALUES('rolled back')")
        n.enqueue(
            c,
            kind="entry.created",  # auto-prefixed with renewloft.
            object="entry:1",
            summary="Rolled back entry",
            actor={"type": "me", "name": "phone", "via": "phone"},
            needs="agent",
        )
        c.rollback()
    finally:
        c.close()

    assert n.flush_once() == {"sent": 0, "rejected": 0, "retry": 0}
    assert len(stub.requests) == 0

    # Committed transaction delivers cleanly and deletes row.
    with sqlite3.connect(db) as c:
        cur = c.execute("INSERT INTO entries(title) VALUES('kept')")
        eid = cur.lastrowid
        oid = n.enqueue(
            c,
            kind="entry.created",
            object=f"entry:{eid}",
            summary="  Claude Max\nrenewed   monthly  ",
            actor={"type": "me", "name": "phone", "via": "phone"},
            needs="agent",
            fetch={"tool": "get_entry", "arguments": {"id": eid}},
        )
    assert oid is not None
    assert n.flush_once() == {"sent": 1, "rejected": 0, "retry": 0}
    assert len(stub.requests) == 1
    req = stub.requests[0]
    assert req["path"] == "/api/v1/alerts"
    assert req["auth"] == "Bearer pdk_test123"
    alert = req["body"]["alerts"][0]
    assert re.fullmatch(rf"renewloft:{oid}:\d{{13}}", alert["key"])
    assert alert["app"] == "renewloft"
    assert alert["kind"] == "renewloft.entry.created"
    assert alert["summary"] == "Claude Max renewed monthly"
    assert alert["needs"] == "agent"
    assert alert["at"].endswith("+05:30")
    assert n.stats()["pending"] == 0


def test_no_loops_default_and_explicit_needs(tmp_path: Path, stub: _StubCenter):
    db = _make_db(tmp_path)
    n = Notifier("katori", db, url=stub.url, key="pdk_test")
    with sqlite3.connect(db) as c:
        n.enqueue(c, kind="katori.meal.updated", object="meal:1", summary="agent edit",
                  actor={"type": "agent", "name": "pingbuddy", "via": "mcp"})
        n.enqueue(c, kind="katori.meal.waiting", object="meal:2", summary="owner meal waiting",
                  actor={"type": "me", "name": "phone", "via": "phone"}, needs="agent")
    assert n.flush_once()["sent"] == 2
    alerts = stub.requests[0]["body"]["alerts"]
    assert alerts[0]["needs"] == "info"
    assert alerts[1]["needs"] == "agent"


def test_rejected_dropped_never_retried(tmp_path: Path, stub: _StubCenter):
    db = _make_db(tmp_path)
    n = Notifier("katori", db, url=stub.url, key="pdk_test")
    with sqlite3.connect(db) as c:
        n.enqueue(c, kind="katori.meal.created", object="meal:1", summary="good",
                  actor={"type": "me", "name": "web", "via": "web"}, needs="agent")
        n.enqueue(c, kind="katori.meal.created", object="meal:2", summary="bad",
                  actor={"type": "me", "name": "web", "via": "web"}, needs="agent")

    def handler(rec: dict[str, Any]):
        return 200, {}, {
            "accepted": [{"key": rec["body"]["alerts"][0]["key"], "id": 10, "folded": False}],
            "rejected": [{"key": rec["body"]["alerts"][1]["key"], "error": "invalid kind"}],
        }

    stub.handler_fn = handler
    assert n.flush_once() == {"sent": 1, "rejected": 1, "retry": 0}
    assert n.stats()["pending"] == 0
    assert n.stats()["rejected"] == 1
    # Calling flush_once again must NOT retry the rejected row.
    assert n.flush_once() == {"sent": 0, "rejected": 0, "retry": 0}
    assert len(stub.requests) == 1


def test_batch_400_isolates_single_bad_item(tmp_path: Path, stub: _StubCenter):
    db = _make_db(tmp_path)
    n = Notifier("katori", db, url=stub.url, key="pdk_test")
    with sqlite3.connect(db) as c:
        n.enqueue(c, kind="katori.meal.created", object="meal:1", summary="ok",
                  actor={"type": "me", "name": "web", "via": "web"}, needs="agent")
        n.enqueue(c, kind="katori.meal.created", object="meal:2", summary="poison",
                  actor={"type": "me", "name": "web", "via": "web"}, needs="agent")

    def handler(rec: dict[str, Any]):
        alerts = rec["body"]["alerts"]
        if any(a["summary"] == "poison" for a in alerts):
            return 400, {}, {"detail": "bad payload"}
        return 200, {}, {
            "accepted": [{"key": a["key"], "id": 1, "folded": False} for a in alerts],
            "rejected": [],
        }

    stub.handler_fn = handler
    res = n.flush_once()
    assert res == {"sent": 1, "rejected": 1, "retry": 0}
    assert n.stats()["pending"] == 0
    assert n.stats()["rejected"] == 1


def test_center_down_retains_and_retries_then_delivers(tmp_path: Path, stub: _StubCenter):
    db = _make_db(tmp_path)
    n = Notifier("renewloft", db, url=stub.url, key="pdk_test")
    with sqlite3.connect(db) as c:
        oid = n.enqueue(c, kind="renewloft.entry.created", object="entry:9", summary="saved offline",
                        actor={"type": "me", "name": "phone", "via": "phone"}, needs="agent")

    # 1. Server returns 503.
    stub.handler_fn = lambda rec: (503, {}, {"detail": "restarting"})
    assert n.flush_once() == {"sent": 0, "rejected": 0, "retry": 1}
    assert n.stats()["pending"] == 1

    # Immediate flush respects backoff (not due yet).
    assert n.flush_once() == {"sent": 0, "rejected": 0, "retry": 0}

    # 2. Fast-forward next_try_at and simulate 429 with Retry-After.
    with sqlite3.connect(db) as c:
        c.execute("UPDATE notify_outbox SET next_try_at=0")
    stub.handler_fn = lambda rec: (429, {"Retry-After": "12"}, {"detail": "slow down"})
    assert n.flush_once() == {"sent": 0, "rejected": 0, "retry": 1}
    with sqlite3.connect(db) as c:
        next_try, attempts = c.execute("SELECT next_try_at, attempts FROM notify_outbox WHERE id=?", (oid,)).fetchone()
    assert attempts == 2
    assert next_try >= time.time() + 10

    # 3. Server comes back up → delivered with the exact same key!
    with sqlite3.connect(db) as c:
        c.execute("UPDATE notify_outbox SET next_try_at=0")
    stub.handler_fn = None
    assert n.flush_once() == {"sent": 1, "rejected": 0, "retry": 0}
    assert n.stats()["pending"] == 0
    keys = {r["body"]["alerts"][0]["key"] for r in stub.requests}
    assert len(keys) == 1 and keys.pop().startswith(f"renewloft:{oid}:")


def test_redirect_refused_never_leaks_key(tmp_path: Path, stub: _StubCenter):
    evil = _StubCenter()
    try:
        stub.handler_fn = lambda rec: (302, {"Location": f"{evil.url}/api/v1/alerts"}, None)
        db = _make_db(tmp_path)
        n = Notifier("renewloft", db, url=stub.url, key="pdk_super_secret")
        with sqlite3.connect(db) as c:
            n.enqueue(c, kind="renewloft.entry.created", object="entry:7", summary="secret test",
                      actor={"type": "me", "name": "web", "via": "web"}, needs="agent")
        res = n.flush_once()
        assert res == {"sent": 0, "rejected": 0, "retry": 1}
        assert len(evil.requests) == 0  # Redirect target was NEVER contacted!
        assert "redirect refused" in n.stats()["last_error"]
    finally:
        evil.close()


def test_cap_drops_oldest_info_first(tmp_path: Path, stub: _StubCenter):
    db = _make_db(tmp_path)
    n = Notifier("paperloft", db, url=stub.url, key="pdk_test", max_pending=3)
    with sqlite3.connect(db) as c:
        n.enqueue(c, kind="paperloft.page.created", object="p:1", summary="agent1",
                  actor={"type": "me", "name": "web", "via": "web"}, needs="agent")
        n.enqueue(c, kind="paperloft.page.updated", object="p:2", summary="info1",
                  actor={"type": "agent", "name": "bot", "via": "mcp"}, needs="info")
        n.enqueue(c, kind="paperloft.page.created", object="p:3", summary="agent2",
                  actor={"type": "me", "name": "web", "via": "web"}, needs="agent")
        # Fourth row triggers cap: should drop info1, keeping agent1, agent2, agent3.
        n.enqueue(c, kind="paperloft.page.created", object="p:4", summary="agent3",
                  actor={"type": "me", "name": "web", "via": "web"}, needs="agent")
    assert n.flush_once()["sent"] == 3
    summaries = [a["summary"] for a in stub.requests[0]["body"]["alerts"]]
    assert summaries == ["agent1", "agent2", "agent3"]


def test_background_thread_delivers_on_wake(tmp_path: Path, stub: _StubCenter):
    db = _make_db(tmp_path)
    n = Notifier("katori", db, url=stub.url, key="pdk_bg", poll_seconds=5.0)
    n.start()
    try:
        with sqlite3.connect(db) as c:
            n.enqueue(c, kind="katori.meal.created", object="meal:5", summary="oatmeal",
                      actor={"type": "me", "name": "phone", "via": "phone"}, needs="agent")
        n.wake()
        deadline = time.time() + 3.0
        while time.time() < deadline and not stub.requests:
            time.sleep(0.05)
        assert len(stub.requests) == 1
        assert stub.requests[0]["body"]["alerts"][0]["summary"] == "oatmeal"
    finally:
        n.stop()


def _owner_row(n: Notifier, db: Path, summary: str) -> None:
    with sqlite3.connect(db) as c:
        n.enqueue(c, kind="entry.created", object="", summary=summary,
                  actor={"type": "me", "name": "phone", "via": "phone"}, needs="agent")


def test_restored_or_second_database_never_reuses_a_key(tmp_path: Path, stub: _StubCenter):
    for i in range(2):
        folder = tmp_path / str(i)
        folder.mkdir()
        db = _make_db(folder)
        n = Notifier("renewloft", db, url=stub.url, key="pdk_test")
        _owner_row(n, db, f"copy {i}")
        assert n.flush_once()["sent"] == 1
        time.sleep(0.01)
    keys = [r["body"]["alerts"][0]["key"] for r in stub.requests]
    assert len(set(keys)) == 2


def test_rows_waiting_from_the_old_version_are_sent_with_the_new_key(tmp_path: Path, stub: _StubCenter):
    """The table as the first version made it, with a row that was already tried twice."""
    db = tmp_path / "old.sqlite"
    with sqlite3.connect(db) as c:
        c.executescript(
            "CREATE TABLE notify_outbox (id INTEGER PRIMARY KEY AUTOINCREMENT, payload TEXT NOT NULL, "
            "created_at REAL NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, next_try_at REAL NOT NULL, "
            "status TEXT NOT NULL DEFAULT 'pending', last_error TEXT NOT NULL DEFAULT '');"
        )
        c.execute(
            "INSERT INTO notify_outbox(id, payload, created_at, attempts, next_try_at) VALUES(7, ?, 1766640000.25, 2, 0)",
            (json.dumps({"app": "renewloft", "summary": "waiting"}),),
        )
    n = Notifier("renewloft", db, url=stub.url, key="pdk_test")
    assert n.flush_once() == {"sent": 1, "rejected": 0, "retry": 0}
    sent = stub.requests[0]["body"]["alerts"][0]
    assert sent["key"] == "renewloft:7:1766640000250" and sent["summary"] == "waiting"


def test_half_an_emoji_never_breaks_the_apps_own_save(tmp_path: Path, stub: _StubCenter):
    db = _make_db(tmp_path)
    n = Notifier("renewloft", db, url=stub.url, key="pdk_test")
    _owner_row(n, db, "cut \ud83d and whole \U0001f600")
    assert n.flush_once()["sent"] == 1
    assert stub.requests[0]["body"]["alerts"][0]["summary"] == "cut \ufffd and whole \U0001f600"
