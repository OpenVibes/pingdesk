"""Optional Ping Mail link for `needs_me` alerts (one mail per question, stale-revision cancel, retries)."""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable

import httpx

from .admin import validate_http_url, validate_secret
from .config import Settings
from .db import DB, Vault
from .outgoing import UNUSABLE, send_for_json
from .times import one_line, origin_of

log = logging.getLogger("pingdesk.mail")
RETRY_DELAYS = (60.0, 240.0, 600.0)


class MailLink:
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
        self._polled_up_to = 0  # alert id; each round of reply checks starts after it

    # ---------------------------------------------------------------- config

    def state(self) -> dict[str, Any]:
        saved = self.db.meta("mail")
        if isinstance(saved, dict):
            key = self.vault.open(saved.get("key_enc"))
            url = str(saved.get("url") or "").strip().rstrip("/")
            enabled = bool(saved.get("enabled", True))
            return {
                "enabled": enabled,
                "url": url,
                "key": key,
                "key_last4": key[-4:] if key else "",
                "source": "settings",
                "ok": saved.get("ok"),
                "error": str(saved.get("error") or ""),
            }
        url = self.settings.mail_url.strip().rstrip("/")
        key = self.settings.mail_key.strip()
        if url or key:
            return {
                "enabled": bool(url and key),
                "url": url,
                "key": key,
                "key_last4": key[-4:] if key else "",
                "source": "env",
                "ok": None,
                "error": "",
            }
        return {
            "enabled": False,
            "url": "",
            "key": "",
            "key_last4": "",
            "source": "none",
            "ok": None,
            "error": "",
        }

    def public_state(self) -> dict[str, Any]:
        s = self.state()
        return {
            "enabled": s["enabled"],
            "url": origin_of(s["url"]) or s["url"],
            "key_last4": s["key_last4"],
            "source": s["source"],
            "ok": s["ok"],
            "error": s["error"],
        }

    def target(self) -> tuple[str, str] | None:
        if self.settings.demo:
            return None
        s = self.state()
        return (s["url"], s["key"]) if s["enabled"] and s["url"] and s["key"] else None

    def prepare(self, patch: dict[str, Any]) -> dict[str, Any]:
        """Check a settings change and return the row to store. Call it outside a transaction: it uses the network."""
        cur = self.state()
        saved = self.db.meta("mail")
        key_enc = saved.get("key_enc") if isinstance(saved, dict) else self.vault.lock(cur["key"])
        enabled = bool(patch["enabled"]) if "enabled" in patch and patch["enabled"] is not None else cur["enabled"]
        old_origin = origin_of(cur["url"])
        url = cur["url"]
        origin_changed = False
        if "url" in patch and patch["url"] is not None:
            url = str(patch["url"]).strip().rstrip("/")
            if url:
                url, new_origin = validate_http_url(url, "Ping Mail URL")
                if old_origin and new_origin != old_origin:
                    origin_changed = True
            elif old_origin:
                origin_changed = True

        # Changing the mail origin clears any retained key unless a new key is supplied in this patch.
        if "key" in patch and patch["key"] is not None:
            raw_key = validate_secret(str(patch["key"]), "The Ping Mail key")
            key_enc = self.vault.lock(raw_key) if raw_key else None
        elif origin_changed:
            key_enc = None

        ok: bool | None = None
        error = ""
        if enabled and url and not self.settings.demo:
            ok, error = self.health(url)
        elif not enabled:
            ok, error = None, ""
        return {"enabled": enabled, "url": url, "key_enc": key_enc, "ok": ok, "error": error}

    @staticmethod
    def health(url: str) -> tuple[bool, str]:
        org = origin_of(url) or "Ping Mail"
        try:
            code, data = send_for_json("GET", url.rstrip("/") + "/api/v1/health", deadline=8.0)
            if code != 200 or not data.get("ok"):
                return False, f"{org} answered HTTP {code}."
            return True, ""
        except (httpx.HTTPError, httpx.InvalidURL, ValueError, AttributeError) as e:
            return False, f"Can't reach {org}: {type(e).__name__}."

    def test(self) -> dict[str, Any]:
        s = self.state()
        if not s["url"]:
            return {"ok": False, "error": "Set the Ping Mail URL first."}
        if self.settings.demo:
            return {"ok": True, "error": ""}
        ok, error = self.health(s["url"])
        saved = self.db.meta("mail")
        if isinstance(saved, dict):
            saved["ok"], saved["error"] = ok, error
            self.db.set_meta("mail", saved)
        self.on_change({"type": "settings.changed", "id": 0})
        return {"ok": ok, "error": error}

    def _note_health(self, ok: bool, error: str = "") -> None:
        saved = self.db.meta("mail")
        if isinstance(saved, dict) and (saved.get("ok"), saved.get("error")) != (ok, error):
            saved["ok"], saved["error"] = ok, error
            self.db.set_meta("mail", saved)

    # ---------------------------------------------------------------- sending

    def compose(self, alert: dict[str, Any], public_url: str) -> dict[str, Any]:
        app_clean = one_line(alert["app"], 40)
        q_clean = one_line(alert["question"], 140) or "Needs your input"
        subject = one_line(f"{app_clean}: {q_clean}", 200)
        sender = one_line(f"Pingdesk · {app_clean}", 80)

        parts = [str(alert["question"] or "").strip()]
        if alert.get("details"):
            parts.append(str(alert["details"]).strip())
        obj_part = f" · {alert['object']}" if alert.get("object") else ""
        parts.append(f"Alert #{alert['id']} ({alert['kind']}{obj_part})\nSummary: {alert['summary']}")
        base = (public_url or "").strip().rstrip("/")
        links = []
        if base:
            link = f"{base}/app/#/alert/{alert['id']}"
            parts.append(link)
            links.append({"label": "Open alert in Pingdesk", "url": link})

        q_num = int(alert.get("question_count") or 1)
        dedupe_key = f"pingdesk:alert:{alert['id']}" if q_num <= 1 else f"pingdesk:alert:{alert['id']}:q{q_num}"
        payload: dict[str, Any] = {
            "subject": subject,
            "body": "\n\n".join(p for p in parts if p),
            "priority": "high",
            "sender": sender,
            "kind": "agent",
            "needs_reply": True,
            "thread": f"pingdesk-alert-{alert['id']}",
            "dedupe": dedupe_key,
            "source": {"app": "pingdesk", "ref": f"alert-{alert['id']}"},
        }
        if links:
            payload["links"] = links
        return payload

    def deliver_alert(self, alert_id: int, public_url: str) -> tuple[bool, int | None, str]:
        """Attempt one delivery for a pending/retry needs_me alert. Cancels stale revisions safely."""
        with self._lock:
            row = self.db.one("SELECT * FROM alerts WHERE id=?", (alert_id,))
            if not row or row["mail_sent_at"] is not None:
                return False, row["mail_id"] if row else None, ""
            if row["mail_status"] not in ("pending", "retry"):
                return False, row["mail_id"], row["mail_error"]

            # Cancel if the alert was dismissed, reopened, or mutated since needs_me was recorded.
            if row["status"] != "needs_me" or (
                row["mail_revision"] is not None and int(row["revision"]) != int(row["mail_revision"])
            ):
                with self.db.tx():
                    self.db.x(
                        "UPDATE alerts SET mail_status='none', mail_due_at=NULL WHERE id=?",
                        (alert_id,),
                    )
                return False, None, ""

            target = self.target()
            if not target:
                err = "Ping Mail is not configured."
                with self.db.tx():
                    self.db.x(
                        "UPDATE alerts SET mail_status='off', mail_error=?, mail_due_at=NULL WHERE id=?",
                        (err, alert_id),
                    )
                return False, None, err

            url, key = target
            org = origin_of(url) or "Ping Mail"
            payload = self.compose(row, public_url)
            now = self.clock()
            mail_id: int | None = None
            err = ""
            permanent = False
            try:
                code, data = send_for_json(
                    "POST", url + "/api/v1/mails", deadline=15.0, body=payload, headers={"Authorization": f"Bearer {key}"}
                )
                if 200 <= code < 300:
                    mail_id = int((data.get("mail") or data)["id"])
                elif 300 <= code < 400 or (400 <= code < 500 and code not in (408, 429)):
                    err = f"{org} rejected the request (HTTP {code})."
                    permanent = True
                else:
                    err = f"{org} answered HTTP {code}."
            except UNUSABLE as e:
                err = f"The Ping Mail address or key can't be used ({type(e).__name__})."
                permanent = True
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
                err = f"Can't reach {org} ({type(e).__name__})."

            if mail_id is not None:
                with self.db.tx():
                    kept = self.db.x(
                        "UPDATE alerts SET mail_id=?, mail_sent_at=?, mail_status='sent', mail_error='', "
                        "mail_due_at=NULL, updated_at=? WHERE id=? AND mail_revision IS ?",
                        (mail_id, now, now, alert_id, row["mail_revision"]),
                    ).rowcount
                self._note_health(True)
                if not kept:  # Reopened while the mail was on its way: it belongs to an older question.
                    return False, None, ""
                self.on_change({"type": "alert.needs_me", "id": alert_id, "app": row["app"], "kind": row["kind"]})
                return True, mail_id, ""

            tries = int(row["mail_tries"])
            if not permanent and tries < len(RETRY_DELAYS):
                next_due = now + RETRY_DELAYS[tries]
                with self.db.tx():
                    self.db.x(
                        "UPDATE alerts SET mail_status='retry', mail_error=?, mail_tries=?, mail_due_at=?, "
                        "updated_at=? WHERE id=? AND mail_revision IS ?",
                        (err[:500], tries + 1, next_due, now, alert_id, row["mail_revision"]),
                    )
                self._note_health(False, err)
                return False, None, err

            with self.db.tx():
                self.db.x(
                    "UPDATE alerts SET mail_status='error', mail_error=?, mail_tries=?, mail_due_at=NULL, "
                    "updated_at=? WHERE id=? AND mail_revision IS ?",
                    (err[:500], tries + 1, now, alert_id, row["mail_revision"]),
                )
            self._note_health(False, err)
            self.on_change({"type": "alert.needs_me", "id": alert_id, "app": row["app"], "kind": row["kind"]})
            return False, None, err

    def compose_stuck(self, alert: dict[str, Any], public_url: str) -> dict[str, Any]:
        app_clean = one_line(alert["app"], 40)
        reason_raw = (alert.get("last_failure_reason") or alert.get("last_release_reason") or "Lease expired without response.").strip()
        reason_clean = one_line(reason_raw, 110)
        failed = int(alert.get("failed_count") or 5)
        subject = one_line(f"{app_clean}: Stuck after {failed} tries — {reason_clean}", 200)
        sender = one_line(f"Pingdesk · {app_clean}", 80)

        obj_part = f" · {alert['object']}" if alert.get("object") else ""
        parts = [
            f"This alert failed {failed} times and has been paused so sweeps don't loop on it.",
            f"Last reason: {reason_raw}",
            f"Alert #{alert['id']} ({alert['kind']}{obj_part})\nSummary: {alert['summary']}",
        ]
        base = (public_url or "").strip().rstrip("/")
        links = []
        if base:
            link = f"{base}/app/#/alert/{alert['id']}"
            parts.append(link)
            links.append({"label": "Open alert in Pingdesk", "url": link})

        payload: dict[str, Any] = {
            "subject": subject,
            "body": "\n\n".join(parts),
            "priority": "high",
            "sender": sender,
            "kind": "agent",
            "thread": f"pingdesk-alert-{alert['id']}",
            "dedupe": f"pingdesk:stuck:{alert['id']}",
            "source": {"app": "pingdesk", "ref": f"alert-{alert['id']}"},
        }
        if links:
            payload["links"] = links
        return payload

    def deliver_stuck(self, alert_id: int, public_url: str) -> tuple[bool, int | None, str]:
        """Deliver at most one Ping Mail for a stuck alert; cancels if reopened/resolved/dismissed."""
        with self._lock:
            row = self.db.one("SELECT * FROM alerts WHERE id=?", (alert_id,))
            if not row or row["stuck_mail_sent_at"] is not None:
                return False, row["stuck_mail_id"] if row else None, ""
            if row["stuck_mail_status"] not in ("pending", "retry"):
                return False, row["stuck_mail_id"], row["stuck_mail_error"]

            if row["status"] != "open" or not row["stuck"] or (
                row["stuck_mail_revision"] is not None and int(row["revision"]) != int(row["stuck_mail_revision"])
            ):
                with self.db.tx():
                    self.db.x(
                        "UPDATE alerts SET stuck_mail_status='none', stuck_mail_due_at=NULL WHERE id=?",
                        (alert_id,),
                    )
                return False, None, ""

            target = self.target()
            if not target:
                err = "Ping Mail is not configured."
                with self.db.tx():
                    self.db.x(
                        "UPDATE alerts SET stuck_mail_status='off', stuck_mail_error=?, stuck_mail_due_at=NULL WHERE id=?",
                        (err, alert_id),
                    )
                return False, None, err

            url, key = target
            org = origin_of(url) or "Ping Mail"
            payload = self.compose_stuck(row, public_url)
            now = self.clock()
            mail_id: int | None = None
            err = ""
            permanent = False
            try:
                code, data = send_for_json(
                    "POST", url + "/api/v1/mails", deadline=15.0, body=payload, headers={"Authorization": f"Bearer {key}"}
                )
                if 200 <= code < 300:
                    mail_id = int((data.get("mail") or data)["id"])
                elif 300 <= code < 400 or (400 <= code < 500 and code not in (408, 429)):
                    err = f"{org} rejected the request (HTTP {code})."
                    permanent = True
                else:
                    err = f"{org} answered HTTP {code}."
            except UNUSABLE as e:
                err = f"The Ping Mail address or key can't be used ({type(e).__name__})."
                permanent = True
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
                err = f"Can't reach {org} ({type(e).__name__})."

            if mail_id is not None:
                with self.db.tx():
                    self.db.x(
                        "UPDATE alerts SET stuck_mail_id=?, stuck_mail_sent_at=?, stuck_mail_status='sent', "
                        "stuck_mail_error='', stuck_mail_due_at=NULL, updated_at=? WHERE id=?",
                        (mail_id, now, now, alert_id),
                    )
                self._note_health(True)
                self.on_change({"type": "alert.stuck", "id": alert_id, "app": row["app"], "kind": row["kind"]})
                return True, mail_id, ""

            tries = int(row["stuck_mail_tries"])
            if not permanent and tries < len(RETRY_DELAYS):
                next_due = now + RETRY_DELAYS[tries]
                with self.db.tx():
                    self.db.x(
                        "UPDATE alerts SET stuck_mail_status='retry', stuck_mail_error=?, stuck_mail_tries=?, "
                        "stuck_mail_due_at=?, updated_at=? WHERE id=?",
                        (err[:500], tries + 1, next_due, now, alert_id),
                    )
                self._note_health(False, err)
                return False, None, err

            with self.db.tx():
                self.db.x(
                    "UPDATE alerts SET stuck_mail_status='error', stuck_mail_error=?, stuck_mail_tries=?, "
                    "stuck_mail_due_at=NULL, updated_at=? WHERE id=?",
                    (err[:500], tries + 1, now, alert_id),
                )
            self._note_health(False, err)
            self.on_change({"type": "alert.stuck", "id": alert_id, "app": row["app"], "kind": row["kind"]})
            return False, None, err

    def process_due(self, public_url: str) -> int:
        now = self.clock()
        due = self.db.q(
            "SELECT id FROM alerts WHERE mail_sent_at IS NULL AND mail_status IN ('pending','retry') "
            "AND mail_due_at IS NOT NULL AND mail_due_at <= ? ORDER BY mail_due_at, id LIMIT 20",
            (now,),
        )
        sent = 0
        for row in due:
            ok, _, err = self.deliver_alert(int(row["id"]), public_url)
            if err:
                break  # Don't wait for a dead mail server once per mail; the rest go next round.
            sent += int(ok)
        due_stuck = self.db.q(
            "SELECT id FROM alerts WHERE stuck_mail_sent_at IS NULL AND stuck_mail_status IN ('pending','retry') "
            "AND stuck_mail_due_at IS NOT NULL AND stuck_mail_due_at <= ? ORDER BY stuck_mail_due_at, id LIMIT 20",
            (now,),
        )
        for row in due_stuck:
            ok, _, err = self.deliver_stuck(int(row["id"]), public_url)
            if err:
                break
            sent += int(ok)
        return sent

    def poll_replies(self, on_reply: Callable[[int, str, int], None]) -> int:
        """Check Ping Mail for owner replies to open needs_me mails (7-day window, non-blocking wait=0)."""
        target = self.target()
        if not target:
            return 0
        url, key = target
        cutoff = self.clock() - 7 * 86400.0
        # `revision=mail_revision`: a reply only counts for the question its mail asked.
        waiting = self.db.q(
            "SELECT id, mail_id, revision FROM alerts "
            "WHERE status='needs_me' AND mail_id IS NOT NULL AND revision=mail_revision "
            "AND answered_at IS NULL AND mail_sent_at >= ? ORDER BY id <= ?, id LIMIT 20",
            (cutoff, self._polled_up_to),
        )
        applied = 0
        for row in waiting:
            self._polled_up_to = int(row["id"])
            try:
                code, data = send_for_json(
                    "GET",
                    f"{url}/api/v1/mails/{int(row['mail_id'])}/replies",
                    deadline=5.0,
                    params={"wait": 0},
                    headers={"Authorization": f"Bearer {key}"},
                )
                if code != 200:
                    continue
                replies = data.get("replies") or []
            except (httpx.HTTPError, httpx.InvalidURL):
                break  # The mail server is away; go on from here next time.
            except (ValueError, AttributeError):
                continue
            for m in replies:
                if not isinstance(m, dict):
                    continue
                text = str(m.get("body") or m.get("text") or m.get("choice") or "").strip()
                if text:
                    on_reply(int(row["id"]), text[:2000], int(row["revision"]))
                    applied += 1
                    break
        return applied
