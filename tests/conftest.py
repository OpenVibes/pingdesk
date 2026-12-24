"""Shared fixtures for Pingdesk server tests."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
from typing import Any

from fastapi.testclient import TestClient
import pytest

from pingdesk.app import create_app
from pingdesk.config import Settings


class FakeClock:
    def __init__(self, start: float = 1_766_640_000.0) -> None:  # 2025-12-25T05:20:00Z
        self.t = start

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> float:
        self.t += seconds
        return self.t


class StubHTTP:
    """Controllable local HTTP server for testing Ping Mail and webhook deliveries."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.handler: Any = None
        parent = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                self._handle("GET")

            def do_POST(self) -> None:  # noqa: N802
                self._handle("POST")

            def _handle(self, method: str) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length else b""
                try:
                    body = json.loads(raw.decode("utf-8")) if raw else None
                except ValueError:
                    body = raw.decode("utf-8", errors="replace")
                rec = {
                    "method": method,
                    "path": self.path,
                    "auth": self.headers.get("Authorization", ""),
                    "delivery": self.headers.get("X-Pingdesk-Delivery", ""),
                    "body": body,
                }
                parent.requests.append(rec)
                if parent.handler:
                    status, headers, resp = parent.handler(rec)
                elif method == "GET" and self.path.endswith("/health"):
                    status, headers, resp = 200, {}, {"app": "smartmail", "ok": True}
                elif self.path.endswith("/api/v1/mails"):
                    status, headers, resp = 201, {}, {"mail": {"id": 500 + len(parent.requests)}}
                else:
                    status, headers, resp = 202, {}, {"ok": True}
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                if resp is not None:
                    data = json.dumps(resp).encode("utf-8")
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
def stub_http():
    s = StubHTTP()
    yield s
    s.close()


@pytest.fixture()
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture()
def env(tmp_path: Path, clock: FakeClock):
    """Create a fresh Pingdesk app + owner session + keys for every scope."""
    st = Settings(
        data=tmp_path / "data",
        tz="Asia/Kolkata",
        public_url="http://100.64.0.1:8650",
        run_background=False,
    )
    app = create_app(st, clock=clock)
    with TestClient(app) as client:
        r = client.post(
            "/api/v1/auth/register",
            json={"email": "you@example.com", "password": "strong-password-1", "name": "Owner"},
        )
        assert r.status_code == 201
        session_token = r.json()["token"]

        def make_key(name: str, scope: str, app_slug: str | None = None) -> str:
            body: dict[str, Any] = {"name": name, "scope": scope}
            if app_slug is not None:
                body["app"] = app_slug
            kr = client.post(
                "/api/v1/keys",
                json=body,
                headers={"Authorization": f"Bearer {session_token}"},
            )
            assert kr.status_code == 201, kr.text
            return kr.json()["token"]

        tokens = {
            "session": session_token,
            "katori": make_key("katori-app", "post", "katori"),
            "renewloft": make_key("renewloft-app", "post", "renewloft"),
            "post_unpinned": make_key("generic-post", "post"),
            "sweep": make_key("pingbuddy-1", "sweep"),
            "sweep2": make_key("pingbuddy-2", "sweep"),
            "read": make_key("claude-read", "read"),
            "full": make_key("owner-full", "full"),
        }
        yield {"app": app, "client": client, "clock": clock, "tokens": tokens, "data": st.data}


def auth(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}"}


def alert_payload(
    *,
    key: str = "renewloft:1",
    app: str = "renewloft",
    kind: str = "renewloft.entry.created",
    obj: str = "entry:412",
    summary: str = "Claude Max renewed today, monthly",
    actor: dict[str, str] | None = None,
    needs: str = "agent",
    priority: str = "normal",
    fetch: dict[str, Any] | None = None,
    at: str | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "key": key,
        "app": app,
        "kind": kind,
        "object": obj,
        "summary": summary,
        "actor": actor or {"type": "me", "name": "phone", "via": "phone"},
        "needs": needs,
        "priority": priority,
        "fetch": fetch if fetch is not None else {"tool": "get_entry", "arguments": {"id": 412}},
    }
    if at is not None:
        out["at"] = at
    return out
