"""Pingdesk Desk coordinator: ties together ingest, leases, queries, playbooks, webhooks, settings & retention."""

from __future__ import annotations

import logging
import time
from typing import Any, Callable

from . import admin as adm
from . import changes as chg
from . import ingest as ing
from . import leases as lse
from . import queries as qry
from .bus import Bus
from .config import Settings
from .db import DB, Conflict, Invalid, NotFound, Vault
from .deps import Ctx
from .mail import MailLink
from .webhooks import WebhookRunner


log = logging.getLogger("pingdesk")


class Desk:
    def __init__(
        self,
        db: DB,
        bus: Bus,
        vault: Vault,
        settings: Settings,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.db = db
        self.bus = bus
        self.vault = vault
        self.settings = settings
        self.clock = clock or time.time
        self.mail = MailLink(db, vault, settings, self.clock, bus.publish)
        self.webhooks = WebhookRunner(db, vault, settings, self.clock, bus.publish)
        self._last_retention = 0.0
        self.on_work: Callable[[], None] | None = None

    # ---------------------------------------------------------------- settings

    def runtime_cfg(self) -> dict[str, Any]:
        ov = self.db.meta("settings")
        ov = ov if isinstance(ov, dict) else {}
        return {
            "tz": str(ov.get("tz") or self.settings.tz),
            "fold_seconds": int(ov["fold_seconds"]) if "fold_seconds" in ov else self.settings.fold_seconds,
            "default_lease_seconds": (
                int(ov["default_lease_seconds"]) if "default_lease_seconds" in ov else self.settings.lease_seconds
            ),
            "retention_days": int(ov["retention_days"]) if "retention_days" in ov else self.settings.retention_days,
            "public_url": str(ov["public_url"]) if "public_url" in ov else self.settings.public_url,
        }

    def tz(self) -> str:
        return self.runtime_cfg()["tz"]

    def get_settings(self) -> dict[str, Any]:
        return {**self.runtime_cfg(), "mail": self.mail.public_state()}

    def patch_settings(self, ctx: Ctx, patch: dict[str, Any]) -> dict[str, Any]:
        adm.validate_settings_patch(patch, self.runtime_cfg())
        mail_patch = patch.get("mail")
        # Asks the mail server for its health, so it must not hold the write lock.
        mail = self.mail.prepare(mail_patch) if isinstance(mail_patch, dict) else None
        with self.db.tx():
            self.db.set_meta("settings", adm.validate_settings_patch(patch, self.runtime_cfg()))
            if mail is not None:
                self.db.set_meta("mail", mail)
            adm.record_change(self.db, self.clock(), ctx, "settings.updated", "settings", "Settings", "Updated settings")
        self.bus.publish({"type": "settings.changed", "id": 0})
        return self.get_settings()

    # ---------------------------------------------------------------- ingest & leases

    def ingest(self, ctx: Ctx, items: list[Any]) -> dict[str, Any]:
        return ing.ingest_batch(self.db, self.bus, self.webhooks, self.runtime_cfg(), self.clock(), ctx, items, self.on_work)

    def expire_stale_leases(self) -> int:
        with self.db.tx():
            events, stuck_ids = lse.expire_due_in_tx(self.db, self.clock(), mail_enabled=self.mail.target() is not None)
        for ev in events:
            self.bus.publish(ev)
        if stuck_ids and self.on_work is not None:
            self.on_work()  # The mail goes out in the background, so a read never waits for the mail server.
        return len(events)

    def claim_alerts(self, ctx: Ctx, **kwargs: Any) -> dict[str, Any]:
        return lse.claim_alerts(self.db, self.bus, self.mail, self.runtime_cfg(), self.clock(), ctx, **kwargs)

    def claim_one(self, ctx: Ctx, alert_id: int, lease_seconds: int | None = None) -> dict[str, Any]:
        return lse.claim_one(self.db, self.bus, self.mail, self.runtime_cfg(), self.clock(), ctx, alert_id, lease_seconds)

    def renew_lease(self, ctx: Ctx, alert_id: int, lease_id: str, lease_seconds: int | None = None) -> dict[str, Any]:
        return lse.renew_lease(self.db, self.runtime_cfg(), self.clock(), ctx, alert_id, lease_id, lease_seconds)

    def resolve_alert(self, ctx: Ctx, alert_id: int, note: str, lease_id: str | None = None,
                      if_revision: int | None = None) -> dict[str, Any]:
        return lse.resolve_alert(self.db, self.bus, self.tz(), self.clock(), ctx, alert_id, note, lease_id, if_revision)

    def release_alert(self, ctx: Ctx, alert_id: int, reason: str, lease_id: str, retry_after_s: int | None = None) -> dict[str, Any]:
        return lse.release_alert(self.db, self.bus, self.mail, self.runtime_cfg(), self.clock(), ctx, alert_id, reason, lease_id, retry_after_s)

    def needs_me_alert(self, ctx: Ctx, alert_id: int, question: str, lease_id: str, details: str = "") -> dict[str, Any]:
        return lse.needs_me_alert(self.db, self.bus, self.mail, self.runtime_cfg(), self.clock(), ctx, alert_id, question, lease_id, details)

    def dismiss_alert(self, ctx: Ctx, alert_id: int, note: str = "", if_revision: int | None = None) -> dict[str, Any]:
        return lse.dismiss_alert(self.db, self.bus, self.tz(), self.clock(), ctx, alert_id, note, if_revision)

    def reopen_alert(self, ctx: Ctx, alert_id: int, note: str = "", answer: str | None = None,
                     if_revision: int | None = None) -> dict[str, Any]:
        return lse.reopen_alert(
            self.db, self.bus, self.webhooks, self.runtime_cfg(), self.clock(), ctx,
            alert_id, note, answer, if_revision, self.on_work,
        )

    def _apply_mail_reply(self, alert_id: int, answer_text: str, expected_revision: int) -> None:
        mail_ctx = Ctx(
            user={"id": 0, "email": "mail@local", "name": "Owner (Ping Mail)", "role": "owner"},
            token={"id": 0, "kind": "session", "scope": "full"},
            via="api",
        )
        try:
            self.reopen_alert(
                mail_ctx,
                alert_id,
                note="Answered via Ping Mail",
                answer=answer_text,
                if_revision=expected_revision,
            )
        except (Conflict, NotFound):
            pass

    # ---------------------------------------------------------------- reads

    def overview(self) -> dict[str, Any]:
        self.expire_stale_leases()
        return qry.overview(self.db, self.tz(), self.clock())

    def list_alerts(self, **kwargs: Any) -> dict[str, Any]:
        self.expire_stale_leases()
        return qry.list_alerts(self.db, self.tz(), self.clock(), **kwargs)

    def get_alert(self, alert_id: int) -> dict[str, Any]:
        self.expire_stale_leases()
        return qry.get_alert(self.db, self.tz(), alert_id)

    def since(self, **kwargs: Any) -> dict[str, Any]:
        self.expire_stale_leases()
        return qry.since(self.db, self.tz(), self.clock(), **kwargs)

    def changes(self, **kwargs: Any) -> dict[str, Any]:
        self.expire_stale_leases()
        return chg.listing(self.db, self.tz(), self.clock(), **kwargs)

    def list_apps(self, ctx: Ctx) -> dict[str, Any]:
        self.expire_stale_leases()
        return qry.list_apps(self.db, self.tz(), self.clock(), ctx)

    # ---------------------------------------------------------------- playbooks & webhooks

    def list_playbooks(self) -> dict[str, Any]:
        self.expire_stale_leases()
        tz = self.tz()
        pbs = self.db.q("SELECT * FROM playbooks ORDER BY app, kind")
        return {"playbooks": [adm.playbook_out(p, tz) for p in pbs], "new_kinds": adm.new_kinds_list(self.db, tz)}

    def get_playbook(self, kind: str) -> dict[str, Any]:
        k, _ = adm.validate_kind(kind)
        row = self.db.one("SELECT * FROM playbooks WHERE kind=?", (k,))
        if not row:
            raise NotFound(f"No playbook for '{k}'.")
        return {"playbook": adm.playbook_out(row, self.tz())}

    def put_playbook(
        self,
        ctx: Ctx,
        kind: str,
        *,
        mode: str = "handle",
        read_tool: str = "",
        instructions: str = "",
        allow_agent_actors: bool = False,
    ) -> dict[str, Any]:
        k, app = adm.validate_kind(kind)
        m = (mode or "handle").strip().lower()
        if m not in ("handle", "info"):
            raise Invalid("mode must be handle or info.")
        rt = adm.validate_read_tool(read_tool)
        inst = (instructions or "").strip()
        if m == "handle" and not 1 <= len(inst) <= 8000:
            raise Invalid("instructions must be 1–8000 characters when mode is handle.")
        if len(inst) > 8000:
            raise Invalid("instructions must be at most 8000 characters.")
        now = self.clock()
        tz = self.tz()
        updated_open = 0
        with self.db.tx():
            existed = self.db.one("SELECT kind FROM playbooks WHERE kind=?", (k,)) is not None
            self.db.x(
                "INSERT INTO playbooks(kind, app, mode, read_tool, instructions, allow_agent_actors, created_at, updated_at) "
                "VALUES(?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(kind) DO UPDATE SET mode=excluded.mode, read_tool=excluded.read_tool, "
                "instructions=excluded.instructions, allow_agent_actors=excluded.allow_agent_actors, "
                "updated_at=excluded.updated_at",
                (k, app, m, rt, inst, int(bool(allow_agent_actors)), now, now),
            )
            if m == "info":
                open_ids = [int(r["id"]) for r in self.db.q("SELECT id FROM alerts WHERE kind=? AND status='open'", (k,))]
                if open_ids:
                    marks = ",".join("?" * len(open_ids))
                    updated_open = self.db.x(
                        f"UPDATE alerts SET revision=revision+1, status='info', needs='info', stuck=0, "
                        f"last_lease_id=NULL, last_lease_token_id=NULL, last_lease_revision=NULL, "
                        f"stuck_mail_due_at=NULL, updated_at=? WHERE id IN ({marks})",
                        (now, *open_ids),
                    ).rowcount
                    self.db.x(
                        f"UPDATE webhook_deliveries SET status='skipped', next_try_at=NULL, finished_at=? "
                        f"WHERE alert_id IN ({marks}) AND status='pending'",
                        (now, *open_ids),
                    )
            ch_kind = "playbook.updated" if existed else "playbook.created"
            adm.record_change(self.db, now, ctx, ch_kind, f"playbook:{k}", k, f"Set mode={m}")
            row = self.db.one("SELECT * FROM playbooks WHERE kind=?", (k,))
        assert row is not None
        self.bus.publish({"type": "playbook.changed", "id": 0, "app": app, "kind": k})
        return {"playbook": adm.playbook_out(row, tz), "updated_open": int(updated_open)}

    def delete_playbook(self, ctx: Ctx, kind: str) -> dict[str, Any]:
        k, app = adm.validate_kind(kind)
        now = self.clock()
        with self.db.tx():
            if self.db.x("DELETE FROM playbooks WHERE kind=?", (k,)).rowcount == 0:
                raise NotFound(f"No playbook for '{k}'.")
            adm.record_tombstone(self.db, now, "playbook", k, k, ctx.actor_name)
            adm.record_change(self.db, now, ctx, "playbook.deleted", f"playbook:{k}", k, "Deleted playbook")
        self.bus.publish({"type": "playbook.deleted", "id": 0, "app": app, "kind": k})
        return {"ok": True}

    def list_webhooks(self) -> dict[str, Any]:
        tz = self.tz()
        return {"webhooks": [adm.webhook_out(r, tz) for r in self.db.q("SELECT * FROM webhooks ORDER BY id")]}

    def create_webhook(self, ctx: Ctx, data: dict[str, Any]) -> dict[str, Any]:
        now = self.clock()
        with self.db.tx():
            row = adm.create_or_update_webhook(self.db, self.vault, now, data)
            adm.record_change(
                self.db, now, ctx, "webhook.created", f"webhook:{row['id']}", row["name"],
                f"Created webhook for {row['kind']}",
            )
        self.bus.publish({"type": "webhook.changed", "id": int(row["id"])})
        return {"webhook": adm.webhook_out(row, self.tz())}

    def update_webhook(self, ctx: Ctx, webhook_id: int, data: dict[str, Any]) -> dict[str, Any]:
        now = self.clock()
        with self.db.tx():
            ex = self.db.one("SELECT * FROM webhooks WHERE id=?", (webhook_id,))
            if not ex:
                raise NotFound("Webhook not found.")
            row = adm.create_or_update_webhook(self.db, self.vault, now, data, existing=ex)
            adm.record_change(
                self.db, now, ctx, "webhook.updated", f"webhook:{webhook_id}", row["name"], "Updated webhook",
            )
        self.bus.publish({"type": "webhook.changed", "id": webhook_id})
        return {"webhook": adm.webhook_out(row, self.tz())}

    def delete_webhook(self, ctx: Ctx, webhook_id: int) -> dict[str, Any]:
        now = self.clock()
        with self.db.tx():
            ex = self.db.one("SELECT * FROM webhooks WHERE id=?", (webhook_id,))
            if not ex:
                raise NotFound("Webhook not found.")
            self.db.x("DELETE FROM webhooks WHERE id=?", (webhook_id,))
            adm.record_tombstone(self.db, now, "webhook", str(webhook_id), ex["name"], ctx.actor_name)
            adm.record_change(
                self.db, now, ctx, "webhook.deleted", f"webhook:{webhook_id}", ex["name"], "Deleted webhook",
            )
        self.bus.publish({"type": "webhook.changed", "id": webhook_id})
        return {"ok": True}

    def test_webhook(self, webhook_id: int) -> dict[str, Any]:
        ex = self.db.one("SELECT * FROM webhooks WHERE id=?", (webhook_id,))
        if not ex:
            raise NotFound("Webhook not found.")
        return self.webhooks.test_webhook(ex, self.runtime_cfg()["public_url"])

    def list_deliveries(self, webhook_id: int, limit: int = 30) -> dict[str, Any]:
        ex = self.db.one("SELECT id, name FROM webhooks WHERE id=?", (webhook_id,))
        if not ex:
            raise NotFound("Webhook not found.")
        lim = max(1, min(100, int(limit)))
        rows = self.db.q(
            "SELECT d.*, ? AS webhook_name FROM webhook_deliveries d WHERE d.webhook_id=? ORDER BY d.id DESC LIMIT ?",
            (ex["name"], webhook_id, lim),
        )
        return {"deliveries": [adm.delivery_out(r, self.tz()) for r in rows]}

    # ---------------------------------------------------------------- background maintenance

    def run_retention(self) -> dict[str, int]:
        now = self.clock()
        cutoff = now - self.runtime_cfg()["retention_days"] * 86400.0
        rej_cutoff = now - 7 * 86400.0
        with self.db.tx():
            old = self.db.q(
                "SELECT id, kind FROM alerts WHERE status IN ('resolved','dismissed','info') AND updated_at < ? ORDER BY id", (cutoff,)
            )
            for r in old:
                self.db.x("DELETE FROM alerts WHERE id=?", (r["id"],))
                chg.alert(self.db, now, chg.ITSELF, "deleted", r["id"], r["kind"], "Finished long ago, cleared away")
            del_alerts = len(old)
            chg.prune(self.db, now)
            del_deliv = self.db.x("DELETE FROM webhook_deliveries WHERE created_at < ?", (cutoff,)).rowcount
            del_tomb = self.db.x("DELETE FROM tombstones WHERE deleted_at < ?", (cutoff,)).rowcount
            del_rej = self.db.x("DELETE FROM ingest_rejections WHERE at < ?", (rej_cutoff,)).rowcount
            del_keys = self.db.x(
                "DELETE FROM alert_keys WHERE seen_at < ? AND alert_id NOT IN (SELECT id FROM alerts)",
                (cutoff,),
            ).rowcount
        return {
            "alerts": int(del_alerts),
            "deliveries": int(del_deliv),
            "tombstones": int(del_tomb),
            "rejections": int(del_rej),
            "keys": int(del_keys),
        }

    def _retention_due(self, force: bool) -> None:
        now = self.clock()
        if force or (now - self._last_retention >= 600.0):
            self._last_retention = now
            self.run_retention()

    def run_tick(self, *, force_retention: bool = False, wait: bool = True) -> None:
        """One round of upkeep. A step that fails is logged and never stops the others.

        `wait=False` leaves slow webhooks running, so one of them can't hold up the next round.
        """
        steps: tuple[Callable[[], object], ...] = (
            self.expire_stale_leases,
            lambda: self.webhooks.process_due(wait=wait),
            lambda: self.mail.poll_replies(self._apply_mail_reply),
            lambda: self.webhooks.process_due(wait=wait),  # an answered alert calls its webhooks again
            lambda: self.mail.process_due(self.runtime_cfg()["public_url"]),
            lambda: self._retention_due(force_retention),
        )
        for step in steps:
            try:
                step()
            except Exception:  # noqa: BLE001
                log.exception("An upkeep step failed")
