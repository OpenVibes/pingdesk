"""Urgent-kind webhook matching, slim payloads, encrypted targets, retries and test ping."""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable

import httpx

from .config import Settings
from .db import DB, Vault, jdump, jload
from .outgoing import UNUSABLE, send

log = logging.getLogger("pingdesk.webhooks")

PRIORITY_RANK = {"low": 0, "normal": 1, "urgent": 2}
RETRY_DELAYS = (15.0, 60.0, 300.0, 900.0)
DEADLINE_S = 15.0
MAX_IN_A_ROW = 30


def webhook_matches(wh_kind: str, alert_app: str, alert_kind: str, min_priority: str, alert_priority: str) -> bool:
    if PRIORITY_RANK.get(alert_priority, 1) < PRIORITY_RANK.get(min_priority, 1):
        return False
    if wh_kind == "*":
        return True
    if wh_kind.endswith(".*"):
        return alert_app == wh_kind[:-2]
    return wh_kind == alert_kind


def build_payload(
    delivery_id: int,
    alert: dict[str, Any],
    public_url: str,
    event: str = "alert.open",
) -> dict[str, Any]:
    """Slim pointer payload: receiver fetches live alert text & playbook on claim."""
    base = (public_url or "").strip().rstrip("/")
    url = f"{base}/app/#/alert/{alert['id']}" if base and alert["id"] else ""
    return {
        "event": event,
        "delivery_id": delivery_id,
        "alert": {
            "id": int(alert["id"]),
            "app": alert["app"],
            "kind": alert["kind"],
            "priority": alert["priority"],
            "count": int(alert["count"]),
        },
        "pingdesk_url": url,
    }


class WebhookRunner:
    def __init__(
        self,
        db: DB,
        vault: Vault,
        settings: Settings,
        clock: Callable[[], float],
        on_change: Callable[[dict[str, Any]], None],
    ) -> None:
        self.db = db
        self.vault = vault
        self.settings = settings
        self.clock = clock
        self.on_change = on_change
        self._lock = threading.Lock()
        self._busy: set[int] = set()

    def enqueue_for_alert(self, alert: dict[str, Any], public_url: str, *, allow_refire: bool = False) -> list[int]:
        """Must run inside an active DB transaction. Never enqueues for non-open or stuck alerts."""
        if alert["status"] != "open" or alert.get("stuck"):
            return []
        hooks = self.db.q("SELECT * FROM webhooks WHERE enabled=1 ORDER BY id")
        if not hooks:
            return []
        if allow_refire:
            existing = {
                int(r["webhook_id"])
                for r in self.db.q(
                    "SELECT webhook_id FROM webhook_deliveries WHERE alert_id=? AND status='pending'",
                    (alert["id"],),
                )
            }
        else:
            existing = {
                int(r["webhook_id"])
                for r in self.db.q("SELECT webhook_id FROM webhook_deliveries WHERE alert_id=?", (alert["id"],))
            }
        now = self.clock()
        made: list[int] = []
        for wh in hooks:
            wid = int(wh["id"])
            if wid in existing:
                continue
            if not webhook_matches(wh["kind"], alert["app"], alert["kind"], wh["min_priority"], alert["priority"]):
                continue
            cur = self.db.x(
                "INSERT INTO webhook_deliveries(webhook_id, alert_id, payload_json, status, attempts, "
                "next_try_at, created_at) VALUES(?, ?, '', 'pending', 0, ?, ?)",
                (wid, alert["id"], now, now),
            )
            did = int(cur.lastrowid)
            payload = build_payload(did, alert, public_url)
            self.db.x("UPDATE webhook_deliveries SET payload_json=? WHERE id=?", (jdump(payload), did))
            made.append(did)
        return made

    def process_due(self, *, wait: bool = True) -> None:
        """Send what is due: webhooks side by side, one request at a time for each of them."""
        if self.settings.demo:
            return
        due = self.db.q(
            "SELECT DISTINCT webhook_id FROM webhook_deliveries "
            "WHERE status='pending' AND next_try_at IS NOT NULL AND next_try_at <= ?",
            (self.clock(),),
        )
        started: list[threading.Thread] = []
        for r in due:
            wid = int(r["webhook_id"])
            with self._lock:
                if wid in self._busy:
                    continue
                self._busy.add(wid)
            th = threading.Thread(target=self._drain, args=(wid,), name=f"webhook-{wid}", daemon=True)
            th.start()
            started.append(th)
        if wait:
            for th in started:
                th.join()

    def _drain(self, webhook_id: int) -> None:
        try:
            for _ in range(MAX_IN_A_ROW):
                d = self.db.one(
                    "SELECT d.*, w.origin AS wh_origin, w.url_enc AS wh_url_enc, w.token_enc AS wh_token_enc, "
                    "w.enabled AS wh_enabled, a.status AS alert_status, a.stuck AS alert_stuck "
                    "FROM webhook_deliveries d "
                    "JOIN webhooks w ON w.id = d.webhook_id "
                    "JOIN alerts a ON a.id = d.alert_id "
                    "WHERE d.webhook_id=? AND d.status='pending' AND d.next_try_at IS NOT NULL AND d.next_try_at <= ? "
                    "ORDER BY d.next_try_at, d.id LIMIT 1",
                    (webhook_id, self.clock()),
                )
                if d is None:
                    return
                self._deliver_one(d)
        except Exception:  # noqa: BLE001
            log.exception("Webhook %d: delivery failed", webhook_id)
        finally:
            self.db.close_thread()
            with self._lock:
                self._busy.discard(webhook_id)

    def _deliver_one(self, d: dict[str, Any]) -> None:
        did = int(d["id"])
        wid = int(d["webhook_id"])

        # Skip if alert was handled, converted to info, marked stuck, or webhook disabled before attempt ran.
        if d["alert_status"] in ("resolved", "dismissed", "info") or d["alert_stuck"] or not d["wh_enabled"]:
            with self.db.tx():
                self.db.x(
                    "UPDATE webhook_deliveries SET status='skipped', next_try_at=NULL, finished_at=? WHERE id=?",
                    (self.clock(), did),
                )
            self.on_change({"type": "webhook.delivery", "id": did})
            return

        target_url = self.vault.open(d["wh_url_enc"])
        origin = d["wh_origin"] or "webhook target"
        payload = jload(d["payload_json"], {})
        headers = {"X-Pingdesk-Delivery": str(did)}
        token = self.vault.open(d["wh_token_enc"])
        if token:
            headers["Authorization"] = f"Bearer {token}"

        http_status: int | None = None
        err = ""
        permanent = False
        if not target_url:
            err = "Webhook target URL could not be decrypted."
            permanent = True
        else:
            try:
                http_status, _ = send("POST", target_url, deadline=DEADLINE_S, body=payload, headers=headers)
                if 200 <= http_status < 300:
                    pass
                elif http_status in (408, 429) or http_status >= 500:
                    err = f"{origin} answered HTTP {http_status}."
                else:
                    # 3xx redirects and other 4xx/unlisted codes fail immediately without retry.
                    err = f"{origin} rejected with HTTP {http_status}."
                    permanent = True
            except UNUSABLE as e:
                err = f"The address or token for {origin} can't be used: {type(e).__name__}. Save the webhook again."
                permanent = True
            except httpx.HTTPError as e:
                # Never include full URL path/query/credentials in stored errors.
                err = f"Can't reach {origin}: {type(e).__name__}."

        now = self.clock()
        attempts = int(d["attempts"]) + 1
        ok = http_status is not None and 200 <= http_status < 300

        with self.db.tx():
            if ok:
                self.db.x(
                    "UPDATE webhook_deliveries SET status='delivered', attempts=?, http_status=?, error='', "
                    "next_try_at=NULL, finished_at=? WHERE id=?",
                    (attempts, http_status, now, did),
                )
                self.db.x(
                    "UPDATE webhooks SET last_status='delivered', last_http=?, last_error='', last_fired_at=?, "
                    "consecutive_failures=0, updated_at=? WHERE id=?",
                    (http_status, now, now, wid),
                )
            elif not permanent and attempts - 1 < len(RETRY_DELAYS):
                delay = RETRY_DELAYS[attempts - 1]
                self.db.x(
                    "UPDATE webhook_deliveries SET attempts=?, http_status=?, error=?, next_try_at=? WHERE id=?",
                    (attempts, http_status, err[:500], now + delay, did),
                )
                self.db.x(
                    "UPDATE webhooks SET last_status='retrying', last_http=?, last_error=?, last_fired_at=?, "
                    "consecutive_failures=consecutive_failures+1, updated_at=? WHERE id=?",
                    (http_status, err[:500], now, now, wid),
                )
            else:
                self.db.x(
                    "UPDATE webhook_deliveries SET status='failed', attempts=?, http_status=?, error=?, "
                    "next_try_at=NULL, finished_at=? WHERE id=?",
                    (attempts, http_status, err[:500], now, did),
                )
                self.db.x(
                    "UPDATE webhooks SET last_status='failed', last_http=?, last_error=?, last_fired_at=?, "
                    "consecutive_failures=consecutive_failures+1, updated_at=? WHERE id=?",
                    (http_status, err[:500], now, now, wid),
                )
        self.on_change({"type": "webhook.delivery", "id": did})

    def test_webhook(self, wh: dict[str, Any], public_url: str) -> dict[str, Any]:
        if self.settings.demo:
            return {"ok": True, "status_code": 202, "error": ""}
        target_url = self.vault.open(wh.get("url_enc"))
        origin = wh.get("origin") or "webhook target"
        if not target_url:
            return {"ok": False, "status_code": None, "error": "Webhook target URL is not configured."}
        fake_alert = {
            "id": 0,
            "app": "pingdesk",
            "kind": "pingdesk.webhook.test",
            "priority": "normal",
            "count": 1,
        }
        payload = build_payload(0, fake_alert, public_url, event="webhook.test")
        headers = {"X-Pingdesk-Delivery": "0"}
        token = self.vault.open(wh.get("token_enc"))
        if token:
            headers["Authorization"] = f"Bearer {token}"
        try:
            code, _ = send("POST", target_url, deadline=10.0, body=payload, headers=headers)
            ok = 200 <= code < 300
            return {"ok": ok, "status_code": code, "error": "" if ok else f"{origin} answered HTTP {code}."}
        except (httpx.HTTPError, *UNUSABLE) as e:
            return {"ok": False, "status_code": None, "error": f"Can't reach {origin}: {type(e).__name__}."}
