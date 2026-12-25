"""Tests for authentication, CSRF, password rules, throttle, instance_id, and key scopes."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from pingdesk.app import create_app
from pingdesk.config import Settings

from .conftest import alert_payload, auth


def test_registration_closes_and_password_min_10(tmp_path: Path):
    app = create_app(Settings(data=tmp_path / "d", run_background=False))
    with TestClient(app) as c:
        assert c.get("/api/v1/health").json() == {"app": "pingdesk", "version": "0.1.1", "ok": True}
        assert c.get("/api/v1/auth/state").json() == {"needs_owner": True, "registration_open": True}

        # Short password (<10 chars) rejected.
        r = c.post("/api/v1/auth/register", json={"email": "you@example.com", "password": "short"})
        assert r.status_code == 400
        assert "10" in r.json()["detail"]

        # First registration makes owner and closes sign-up.
        r = c.post("/api/v1/auth/register", json={"email": "you@example.com", "password": "valid-password-1"})
        assert r.status_code == 201
        assert r.json()["user"]["role"] == "owner"
        assert c.get("/api/v1/auth/state").json() == {"needs_owner": False, "registration_open": False}

        # Second registration rejected.
        r2 = c.post("/api/v1/auth/register", json={"email": "other@example.com", "password": "valid-password-2"})
        assert r2.status_code == 403


def test_login_throttle_and_cookie_csrf(env):
    c = env["client"]
    # Clear cookies from register fixture.
    c.cookies.clear()
    for _ in range(5):
        r = c.post("/api/v1/auth/login", json={"email": "you@example.com", "password": "wrong-password-1"})
        assert r.status_code == 401
    r6 = c.post("/api/v1/auth/login", json={"email": "you@example.com", "password": "strong-password-1"})
    assert r6.status_code == 429

    # Reset throttle, log in with cookie, verify CSRF header required for cookie writes.
    env["app"].state.auth.throttle.reset("login:testclient:you@example.com")
    ok = c.post("/api/v1/auth/login", json={"email": "you@example.com", "password": "strong-password-1"})
    assert ok.status_code == 200
    assert "pds" in c.cookies

    no_csrf = c.post("/api/v1/keys", json={"name": "x", "scope": "read"})
    assert no_csrf.status_code == 403
    assert "X-Pingdesk" in no_csrf.json()["detail"]

    with_csrf = c.post("/api/v1/keys", json={"name": "x", "scope": "read"}, headers={"X-Pingdesk": "1"})
    assert with_csrf.status_code == 201


def test_auth_me_session_only_and_instance_id_and_apps_keys_hidden(env):
    c, tok = env["client"], env["tokens"]
    c.cookies.clear()

    # Session gets user + persistent instance_id.
    me = c.get("/api/v1/auth/me", headers=auth(tok["session"]))
    assert me.status_code == 200
    body = me.json()
    assert body["user"]["email"] == "you@example.com"
    assert len(body["instance_id"]) >= 16

    # All API keys (post, read, sweep, full) get 403 on /auth/me (Critic #8).
    for k in ("katori", "read", "sweep", "full"):
        assert c.get("/api/v1/auth/me", headers=auth(tok[k])).status_code == 403

    # Apps endpoint hides keys outside sessions (Critic #8).
    sess_apps = c.get("/api/v1/apps", headers=auth(tok["session"])).json()["apps"]
    assert any(a["app"] == "renewloft" and len(a["keys"]) == 1 for a in sess_apps)
    for k in ("read", "sweep", "full"):
        key_apps = c.get("/api/v1/apps", headers=auth(tok[k])).json()["apps"]
        assert all(a["keys"] == [] for a in key_apps)


def test_scope_matrix_and_body_cap(env):
    c, tok = env["client"], env["tokens"]
    c.cookies.clear()

    # post key cannot read or access MCP.
    assert c.get("/api/v1/overview", headers=auth(tok["renewloft"])).status_code == 403
    assert c.get("/api/v1/alerts", headers=auth(tok["renewloft"])).status_code == 403
    assert c.post("/mcp", headers=auth(tok["renewloft"]), json={}).status_code == 403

    # read key cannot write anything.
    assert c.post("/api/v1/alerts", headers=auth(tok["read"]), json=alert_payload()).status_code == 403
    assert c.post("/api/v1/alerts/claim", headers=auth(tok["read"]), json={}).status_code == 403
    assert c.put("/api/v1/playbooks/renewloft.entry.created", headers=auth(tok["read"]),
                 json={"mode": "handle", "instructions": "x"}).status_code == 403

    # sweep key cannot edit playbooks, dismiss, or manage keys/webhooks/settings.
    assert c.put("/api/v1/playbooks/renewloft.entry.created", headers=auth(tok["sweep"]),
                 json={"mode": "handle", "instructions": "x"}).status_code == 403
    assert c.get("/api/v1/keys", headers=auth(tok["sweep"])).status_code == 403
    assert c.get("/api/v1/settings", headers=auth(tok["sweep"])).status_code == 403

    # full key can edit playbooks & read webhooks, but cannot manage keys, settings, or write webhooks.
    assert c.put("/api/v1/playbooks/renewloft.entry.created", headers=auth(tok["full"]),
                 json={"mode": "handle", "instructions": "Organize"}).status_code == 200
    assert c.get("/api/v1/webhooks", headers=auth(tok["full"])).status_code == 200
    assert c.post("/api/v1/webhooks", headers=auth(tok["full"]),
                  json={"name": "w", "kind": "*", "url": "http://100.64.0.1:8750/x"}).status_code == 403
    assert c.get("/api/v1/settings", headers=auth(tok["full"])).status_code == 403

    # Body size cap: >256 KB on non-/alerts route returns 413.
    big = "x" * (300 * 1024)
    r413 = c.put(
        "/api/v1/playbooks/renewloft.entry.created",
        headers={**auth(tok["full"]), "Content-Type": "application/json"},
        content=('{"mode":"handle","instructions":"' + big + '"}').encode(),
    )
    assert r413.status_code == 413


def test_password_change_and_logout_all(env):
    c, tok = env["client"], env["tokens"]
    c.cookies.clear()
    # Issue second session.
    s2 = c.post("/api/v1/auth/login", json={"email": "you@example.com", "password": "strong-password-1"}).json()["token"]
    c.cookies.clear()
    # Change password using first session → second session voided.
    r = c.post(
        "/api/v1/auth/password",
        headers=auth(tok["session"]),
        json={"current": "strong-password-1", "new": "newer-password-2"},
    )
    assert r.status_code == 200
    assert c.get("/api/v1/auth/me", headers=auth(tok["session"])).status_code == 200
    assert c.get("/api/v1/auth/me", headers=auth(s2)).status_code == 401

    # logout-all revokes keys and session.
    assert c.post("/api/v1/auth/logout-all", headers=auth(tok["session"])).status_code == 200
    assert c.get("/api/v1/auth/me", headers=auth(tok["session"])).status_code == 401
    assert c.get("/api/v1/overview", headers=auth(tok["read"])).status_code == 401
