"""The server under stress: slow or broken addresses, floods of tries, revoked tokens, wrong folders."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import threading
import time
from typing import Any

import httpx
import pytest

from pingdesk import mail as mail_module, webhooks as webhooks_module
from pingdesk.app import create_app
from pingdesk.auth import Auth
from pingdesk.cli import main as cli_main
from pingdesk.config import Settings
from pingdesk.db import TooMany, Unauthorized

from .conftest import StubHTTP, alert_payload, auth
from .test_mcp_and_crash import _free_port, _LiveServer

U = "/api/v1"
PASSWORD = "strong-password-1"


@pytest.fixture()
def live(tmp_path: Path):
    """A real server with its background work off; yields (url, app, owner session)."""
    app = create_app(Settings(data=tmp_path / "live", run_background=False))
    srv = _LiveServer(app, _free_port())
    token = httpx.post(f"{srv.url}{U}/auth/register", json={"email": "you@example.com", "password": PASSWORD}).json()["token"]
    yield srv.url, app, token
    srv.stop()


@pytest.fixture()
def dripping():
    """Answers every POST with an endless body, one byte at a time."""
    stop, hits = threading.Event(), []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            hits.append(self.path)
            if self.path == "/headers":
                self.wfile.write(b"HTTP/1.1 200 OK\r\nX-Slow: ")
            else:
                self.send_response(200)
                self.end_headers()
            try:
                while not stop.wait(0.1):
                    self.wfile.write(b"x")
            except OSError:
                pass

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", hits
    stop.set()
    srv.shutdown()
    srv.server_close()


def _webhook(env, name: str, url: str, **kw: Any) -> httpx.Response:
    return env["client"].post(f"{U}/webhooks", headers=auth(env["tokens"]["session"]),
                              json={"name": name, "kind": "*", "url": url, **kw})


def _deliveries(env, alert_id: int) -> dict[str, tuple[str, int]]:
    rows = env["client"].get(f"{U}/alerts/{alert_id}", headers=auth(env["tokens"]["session"])).json()["deliveries"]
    return {d["webhook_name"]: (d["status"], d["attempts"]) for d in rows}


@pytest.mark.parametrize("bad", [
    {"url": "http://bad host/x"}, {"url": "http://127.0.0.1:1/\u0001x"}, {"url": "http://127.0.0.1:99999/"},
    {"url": "http://[::1/"}, {"bearer_token": "abc\u2014def"}, {"bearer_token": "two words"},
])
def test_unusable_webhook_is_refused_when_saved(env, bad: dict[str, str]):
    r = _webhook(env, "bad", **{"url": "http://127.0.0.1:1/x", **bad})
    assert r.status_code == 400 and "http" in r.json()["detail"] or "Paste it again." in r.json()["detail"]
    key = {"mail": {"url": bad["url"]} if "url" in bad else {"url": "http://127.0.0.1:1", "key": bad["bearer_token"]}}
    assert env["client"].patch(f"{U}/settings", headers=auth(env["tokens"]["session"]), json=key).status_code == 400


def test_webhook_saved_broken_by_the_first_version_fails_alone(env, stub_http: StubHTTP):
    vault, db = env["app"].state.vault, env["app"].state.db
    for name in ("bad token", "bad url", "good"):
        assert _webhook(env, name, f"{stub_http.url}/{name[-3:]}").status_code == 201
    db.x("UPDATE webhooks SET token_enc=? WHERE name='bad token'", (vault.lock("abc\u2014def"),))
    db.x("UPDATE webhooks SET url_enc=? WHERE name='bad url'", (vault.lock("http://127.0.0.1:1/\u0001x"),))
    env["client"].post(f"{U}/alerts", headers=auth(env["tokens"]["renewloft"]), json=alert_payload())
    env["app"].state.desk.run_tick()
    assert _deliveries(env, 1) == {"bad token": ("failed", 1), "bad url": ("failed", 1), "good": ("delivered", 1)}


def test_a_failing_step_never_stops_the_others(env, monkeypatch: pytest.MonkeyPatch):
    desk, ran = env["app"].state.desk, []

    def broken(*_: Any, **__: Any) -> None:
        raise RuntimeError("no")

    monkeypatch.setattr(desk, "expire_stale_leases", broken)
    monkeypatch.setattr(desk.webhooks, "process_due", broken)
    monkeypatch.setattr(desk.mail, "poll_replies", broken)
    monkeypatch.setattr(desk.mail, "process_due", lambda *_: ran.append("mail"))
    monkeypatch.setattr(desk, "run_retention", lambda: ran.append("cleaning"))
    desk.run_tick()
    assert ran == ["mail", "cleaning"]


def test_endless_answers_end_and_hold_up_nobody_else(env, stub_http: StubHTTP, dripping, monkeypatch: pytest.MonkeyPatch):
    url, hits = dripping
    monkeypatch.setattr(webhooks_module, "DEADLINE_S", 1.0)
    for name, target in (("body", f"{url}/body"), ("headers", f"{url}/headers"), ("good", f"{stub_http.url}/good")):
        _webhook(env, name, target)
    for i in range(2):
        env["client"].post(f"{U}/alerts", headers=auth(env["tokens"]["renewloft"]), json=alert_payload(key=f"k{i}", obj=f"o{i}"))
    desk = env["app"].state.desk
    start = time.time()
    desk.run_tick(wait=False)
    while len(stub_http.requests) < 2 and time.time() - start < 5:
        time.sleep(0.01)
    assert time.time() - start < 0.9, "the good webhook waited for the slow one"
    desk.run_tick(wait=False)  # A second round must not call the busy one twice at once.
    assert hits.count("/headers") == 1
    while desk.webhooks._busy and time.time() - start < 8:
        time.sleep(0.02)
    # Only the status counts, so an endless body is a success; endless headers run into the deadline.
    assert _deliveries(env, 1) == {"body": ("delivered", 1), "headers": ("pending", 1), "good": ("delivered", 1)}


def test_saving_mail_settings_leaves_the_database_free(env, stub_http: StubHTTP):
    free: list[bool] = []

    def handler(rec: dict[str, Any]):
        c = sqlite3.connect(env["data"] / "pingdesk.db", timeout=0.2, isolation_level=None)
        try:
            c.execute("BEGIN IMMEDIATE")
            c.execute("ROLLBACK")
            free.append(True)
        except sqlite3.OperationalError:
            free.append(False)
        c.close()
        return 200, {}, {"ok": True}

    stub_http.handler = handler
    env["client"].patch(f"{U}/settings", headers=auth(env["tokens"]["session"]),
                        json={"mail": {"enabled": True, "url": stub_http.url, "key": "smk"}})
    assert free == [True]


def test_dead_mail_server_is_tried_once_per_round(env, monkeypatch: pytest.MonkeyPatch):
    tries: list[str] = []

    def dead(method: str, url: str, **_: Any):
        tries.append(method)
        raise httpx.ConnectTimeout("gone")

    monkeypatch.setattr(mail_module, "send_for_json", dead)
    env["app"].state.db.set_meta("mail", {"enabled": True, "url": "http://127.0.0.1:1", "key_enc": env["app"].state.vault.lock("k")})
    for i in range(3):
        env["client"].post(f"{U}/alerts", headers=auth(env["tokens"]["renewloft"]), json=alert_payload(key=f"k{i}", obj=f"o{i}"))
    env["app"].state.db.x("UPDATE alerts SET status='needs_me', mail_status='pending', mail_due_at=0, mail_revision=revision")
    env["app"].state.desk.run_tick()
    assert tries == ["POST"]


def test_locked_database_never_freezes_the_event_loop(live):
    url, app, token = live
    key, _ = app.state.auth.issue(1, "key", "p", "post", "renewloft")
    lock = sqlite3.connect(app.state.db.path, isolation_level=None)
    lock.execute("BEGIN IMMEDIATE")
    posts = [threading.Thread(target=lambda p=p: httpx.post(url + p, headers=auth(key), json=alert_payload(), timeout=20))
             for p in (f"{U}/alerts", "/mcp")]
    for th in posts:
        th.start()
    time.sleep(0.3)
    try:
        start = time.time()
        assert httpx.get(f"{url}{U}/health", timeout=2).status_code == 200
        assert time.time() - start < 1
    finally:
        lock.execute("ROLLBACK")
        lock.close()
    for th in posts:
        th.join()


def _chunked(url: str, path: str, head: str, megabytes: int) -> str:
    host, port = url.removeprefix("http://").split(":")
    got = b""
    with socket.create_connection((host, int(port)), timeout=5) as s:
        s.sendall(f"POST {path} HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n{head}Transfer-Encoding: chunked\r\n\r\n".encode())
        try:
            for _ in range(megabytes):
                s.sendall(b"100000\r\n" + b"a" * 0x100000 + b"\r\n")
            s.sendall(b"0\r\n\r\n")
        except OSError:
            pass
        try:
            got = s.recv(200)
        except OSError:
            pass
    return got.decode("latin1")


def test_bodies_without_a_length_are_capped(live):
    url, app, token = live
    bearer = f"Authorization: Bearer {token}\r\n"
    for path, head in ((f"{U}/auth/login", ""), (f"{U}/alerts", bearer), ("/mcp", "")):
        assert " 413 " in _chunked(url, path, head, 2), path
        # Both headers at once: refused by the HTTP parser (400) or capped, never let through.
        assert _chunked(url, path, head + "Content-Length: 5\r\n", 2).split(" ")[1:2] in (["400"], ["413"]), path
    # A small one still arrives whole.
    body = json.dumps(alert_payload()).encode()
    r = httpx.post(f"{url}{U}/alerts", headers={**auth(token), "Content-Type": "application/json"},
                   content=(body[i:i + 50] for i in range(0, len(body), 50)))
    assert r.status_code == 200 and len(r.json()["accepted"]) == 1


def test_parallel_tries_are_counted_and_nobody_else_locks_the_owner_out(env):
    a: Auth = env["app"].state.auth
    seen: list[type] = []

    def attempt(email: str, address: str) -> None:
        try:
            a.login(email, "wrong-password", address)
        except (TooMany, Unauthorized) as e:
            seen.append(type(e))

    ths = [threading.Thread(target=attempt, args=("you@example.com", "10.0.0.9")) for _ in range(20)]
    for th in ths:
        th.start()
    for th in ths:
        th.join()
    assert seen.count(Unauthorized) == 5 and seen.count(TooMany) == 15
    assert a.login("you@example.com", PASSWORD, "10.0.0.1")["role"] == "owner"
    # One address trying many accounts runs out too.
    seen.clear()
    for i in range(25):
        attempt(f"guess{i}@example.com", "10.0.0.7")
    assert seen.count(Unauthorized) == 20


def test_only_the_owner_answers(env):
    c, tok = env["client"], env["tokens"]
    c.cookies.clear()
    aid = c.post(f"{U}/alerts", headers=auth(tok["renewloft"]), json=alert_payload()).json()["accepted"][0]["id"]
    lease = c.post(f"{U}/alerts/{aid}/claim", headers=auth(tok["full"])).json()["alert"]["lease_id"]
    c.post(f"{U}/alerts/{aid}/needs-me", headers=auth(tok["full"]), json={"question": "Delete?", "lease_id": lease})
    r = c.post(f"{U}/alerts/{aid}/reopen", headers=auth(tok["full"]), json={"answer": "yes"})
    assert r.status_code == 403 and "owner" in r.json()["detail"]
    assert c.post(f"{U}/alerts/{aid}/reopen", headers=auth(tok["session"]), json={"answer": "no"}).status_code == 200


def test_other_accounts_can_only_sign_out(env, monkeypatch: pytest.MonkeyPatch):
    """An older server may have let a second account in."""
    c, a, db = env["client"], env["app"].state.auth, env["app"].state.db
    c.cookies.clear()
    db.x("INSERT INTO users(email, name, pass_hash, role, created_at) SELECT 'other@example.com', 'Other', pass_hash, 'member', 0 FROM users")
    other = a.find_user("other@example.com")["id"]
    session, _ = a.issue(other, "session")
    key, _ = a.issue(other, "key", "k", "full")
    schema = env["app"].openapi()["paths"]
    checked = 0
    for path, methods in schema.items():
        if path in (f"{U}/health", f"{U}/auth/state", f"{U}/auth/login", f"{U}/auth/register", f"{U}/auth/logout"):
            continue
        for method in methods:
            for token in (session, key):
                real = path.replace("{kind}", "a.b.c").replace("{alert_id}", "1").replace("{key_id}", "1").replace("{webhook_id}", "1")
                body = {"name": "x", "kind": "*", "url": "http://127.0.0.1:1", "note": "x", "reason": "x", "question": "x",
                        "lease_id": "x", "current": "x", "new": "x"}
                r = c.request(method, real, headers=auth(token), json=None if method == "get" else body)
                assert r.status_code == 403, (method, real, r.text)
                checked += 1
    assert checked > 40
    assert c.post("/mcp", headers=auth(key), json={}).status_code == 403
    assert c.post(f"{U}/auth/login", json={"email": "other@example.com", "password": PASSWORD}).status_code == 403
    assert c.post(f"{U}/auth/logout", headers=auth(session)).status_code == 200
    assert a.check(session) is None


def test_registration_can_no_longer_be_opened(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("PINGDESK_REGISTRATION", "open")
    monkeypatch.setenv("PINGDESK_DATA", str(tmp_path / "d"))
    app = create_app(Settings.from_env())
    app.state.auth.register("you@example.com", PASSWORD)
    assert app.state.auth.registration_open() is False


def test_stream_ends_when_its_token_is_gone(live, monkeypatch: pytest.MonkeyPatch):
    url, app, token = live
    monkeypatch.setattr("pingdesk.routes.KEEP_ALIVE_S", 0.3)
    a = app.state.auth
    for announce in (True, False):
        key, row = a.issue(1, "key", "r", "read")
        lines: list[str] = []
        with httpx.stream("GET", f"{url}{U}/stream", headers=auth(key), timeout=5) as r:
            it = r.iter_lines()
            assert "hello" in next(it)
            used = app.state.db.val("SELECT last_used_at FROM tokens WHERE id=?", (row["id"],))
            time.sleep(0.5)
            assert app.state.db.val("SELECT last_used_at FROM tokens WHERE id=?", (row["id"],)) == used
            a.revoke(1, row["id"])
            if announce:
                httpx.post(f"{url}{U}/alerts", headers=auth(token), json=alert_payload())
            lines += list(it)  # Ends by itself; a stream left open would time out here.
        assert not any("alert.created" in ln for ln in lines)


def test_docs_page_loads_nothing_from_elsewhere(env):
    r = env["client"].get("/api/docs")
    assert r.status_code == 200 and "/api/openapi.json" in r.text
    assert "<script" not in r.text and "//" not in r.text
    assert "default-src 'self'" in r.headers["content-security-policy"]


def test_unusable_data_folder_is_one_plain_sentence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    in_the_way = tmp_path / "file"
    in_the_way.write_text("x")
    not_a_db = tmp_path / "junk"
    not_a_db.mkdir()
    (not_a_db / "pingdesk.db").write_text("this is not a database, " * 50)
    for folder in (in_the_way / "data", not_a_db):
        monkeypatch.setenv("PINGDESK_DATA", str(folder))
        for args in (["serve"], ["create-key", "--email", "you@example.com"]):
            assert cli_main(args) == 1
            err = capsys.readouterr().err
            assert err.startswith(f"Can't use the data folder {folder} (") and err.count("\n") == 1


DEPLOY = Path(__file__).resolve().parents[1] / "server" / "deploy.sh"


@pytest.mark.skipif(not DEPLOY.is_file(), reason="the image holds no deploy script")
@pytest.mark.parametrize("settings", ["PINGDESK_BIND=100.64.0.1\nPINGDESK_PORT=8699\n", None])
def test_deploy_makes_the_folder_and_brings_the_settings(tmp_path: Path, settings: str | None):
    """Runs the real script with stand-ins for ssh, rsync, docker and curl."""
    project, home, tools = tmp_path / "project", tmp_path / "home", tmp_path / "tools"
    for d in (project / "server", home, tools):
        d.mkdir(parents=True)
    (project / "server" / "deploy.sh").write_text(DEPLOY.read_text())
    if settings:
        (project / "server" / ".env").write_text(settings)
    stand_ins = {
        "ssh": 'shift; cd "$HOME"; exec bash -c "$*"',
        "rsync": 'for last; do :; done; dir="$HOME/${last#*:}"; [ -d "$(dirname "$dir")" ] || { echo "mkdir failed"; exit 11; }',
        "docker": 'case "$*" in *inspect*) echo same;; *) echo "1 passed";; esac',
        "curl": 'for last; do :; done; echo "pingdesk at $last"',
    }
    for name, script in stand_ins.items():
        (tools / name).write_text(f"#!/bin/bash\n{script}\n")
        (tools / name).chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith("PINGDESK_")}
    r = subprocess.run(["bash", str(project / "server" / "deploy.sh"), "my-server"], capture_output=True, text=True,
                       env={**env, "HOME": str(home), "PATH": f"{tools}:{env['PATH']}"}, timeout=30)
    assert r.returncode == 0, r.stdout + r.stderr
    there = home / "Desktop" / "pingdesk" / "server" / ".env"
    if settings:
        assert there.read_text() == settings and there.stat().st_mode & 0o077 == 0
        assert "http://100.64.0.1:8699/" in r.stdout and "No server/.env" not in r.stdout
    else:
        assert not there.exists() and "http://127.0.0.1:8650/" in r.stdout and "No server/.env" in r.stdout
