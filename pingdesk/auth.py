"""Accounts, scrypt passwords, login throttle, pds_ sessions and pdk_ API keys."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time
from typing import Any

from . import changes as chg
from .db import DB, Forbidden, Invalid, NotFound, TooMany, Unauthorized
from .times import fmt_ts

SESSION_PREFIX = "pds_"
KEY_PREFIX = "pdk_"
MIN_PASSWORD = 10
TRIES_PER_ACCOUNT = 5  # from one address, so nobody elsewhere can lock the owner out
TRIES_PER_ADDRESS = 20
OWNER_ONLY = "Pingdesk has one owner, and this account isn't it."
SCOPES = ("post", "sweep", "read", "full")
APP_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")


def _h(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**15, r=8, p=1, maxmem=64 * 1024 * 1024, dklen=32)
    return f"scrypt$32768$8$1${salt.hex()}${dk.hex()}"


def verify_password(stored: str | None, password: str) -> bool:
    try:
        algo, n, r, p, salt, dk = (stored or "").split("$")
        if algo != "scrypt":
            return False
        got = hashlib.scrypt(
            password.encode("utf-8"),
            salt=bytes.fromhex(salt),
            n=int(n),
            r=int(r),
            p=int(p),
            maxmem=64 * 1024 * 1024,
            dklen=len(bytes.fromhex(dk)),
        )
        return hmac.compare_digest(got, bytes.fromhex(dk))
    except (ValueError, TypeError):
        return False


def normalize_email(email: str) -> str:
    email = (email or "").strip().lower()
    if "@" not in email or "." not in email.split("@")[-1] or " " in email or len(email) > 320:
        raise Invalid("Enter a valid email address.")
    return email


def check_password_rules(password: str) -> None:
    if len(password or "") < MIN_PASSWORD:
        raise Invalid(f"Password must be at least {MIN_PASSWORD} characters.")
    if len(password) > 256:
        raise Invalid("That password is too long.")


class Throttle:
    """Counts password tries per key in the last `window` seconds."""

    def __init__(self, window: float = 600.0) -> None:
        self.window = window
        self._tries: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def take(self, limits: dict[str, int]) -> None:
        """Count one try against every key, or refuse it when any key has reached its limit."""
        with self._lock:
            now = time.time()
            recent = {k: [t for t in ts if now - t < self.window] for k, ts in self._tries.items()}
            self._tries = {k: ts for k, ts in recent.items() if ts}
            if any(len(self._tries.get(k, [])) >= limit for k, limit in limits.items()):
                raise TooMany("Too many tries. Wait a few minutes and try again.")
            for k in limits:
                self._tries.setdefault(k, []).append(now)

    def reset(self, *keys: str) -> None:
        with self._lock:
            for k in keys:
                self._tries.pop(k, None)


class Auth:
    def __init__(self, db: DB, session_days: int = 30, tz: str = "UTC") -> None:
        self.db = db
        self.session_days = session_days
        self.tz = tz
        self.throttle = Throttle(window=600.0)
        self._touch: dict[int, float] = {}

    def user_out(self, u: dict[str, Any], tz: str | None = None) -> dict[str, Any]:
        return {
            "id": u["id"],
            "email": u["email"],
            "name": u.get("name") or u["email"].split("@")[0],
            "role": u["role"],
            "created_at": fmt_ts(u["created_at"], tz or self.tz),
        }

    def key_out(self, t: dict[str, Any], tz: str | None = None) -> dict[str, Any]:
        z = tz or self.tz
        return {
            "id": t["id"],
            "name": t["name"],
            "scope": t["scope"],
            "app": t.get("app_scope"),
            "prefix": t["prefix"],
            "created_at": fmt_ts(t["created_at"], z),
            "last_used_at": fmt_ts(t.get("last_used_at"), z),
        }

    def has_users(self) -> bool:
        return bool(self.db.val("SELECT COUNT(*) FROM users", default=0))

    def registration_open(self) -> bool:
        return not self.has_users()

    def get_user(self, user_id: int) -> dict[str, Any]:
        u = self.db.one("SELECT * FROM users WHERE id=?", (user_id,))
        if not u:
            raise NotFound("No such account.")
        return u

    def find_user(self, email: str) -> dict[str, Any] | None:
        return self.db.one("SELECT * FROM users WHERE email=?", ((email or "").strip().lower(),))

    def register(self, email: str, password: str, name: str = "") -> dict[str, Any]:
        email = normalize_email(email)
        check_password_rules(password)
        with self.db.tx():
            if self.has_users():
                raise Forbidden("Sign-up is closed on this server.")
            uid = self.db.x(
                "INSERT INTO users(email, name, pass_hash, role, created_at) VALUES(?,?,?,?,?)",
                (email, (name or "").strip()[:80], hash_password(password), "owner", time.time()),
            ).lastrowid
        return self.get_user(int(uid))

    def login(self, email: str, password: str, address: str = "") -> dict[str, Any]:
        email = (email or "").strip().lower()
        by_account, by_address = f"login:{address}:{email}", f"address:{address}"
        self.throttle.take({by_account: TRIES_PER_ACCOUNT, by_address: TRIES_PER_ADDRESS})
        u = self.find_user(email)
        if u is None or not verify_password(u.get("pass_hash"), password or ""):
            raise Unauthorized("Wrong email or password.")
        self.throttle.reset(by_account, by_address)
        if u["role"] != "owner":
            raise Forbidden(OWNER_ONLY)
        return u

    def set_password(self, user_id: int, new_password: str, keep_token: int | None = None) -> None:
        check_password_rules(new_password)
        with self.db.tx():
            self.db.x("UPDATE users SET pass_hash=? WHERE id=?", (hash_password(new_password), user_id))
            self.db.x("DELETE FROM tokens WHERE user_id=? AND kind='session' AND id IS NOT ?", (user_id, keep_token))

    def change_password(self, user_id: int, current: str, new_password: str, keep_token: int | None) -> None:
        u = self.get_user(user_id)
        self.throttle.take({f"pw:{user_id}": TRIES_PER_ACCOUNT})
        if not verify_password(u.get("pass_hash"), current or ""):
            raise Unauthorized("Your current password isn't right.")
        self.throttle.reset(f"pw:{user_id}")
        self.set_password(user_id, new_password, keep_token)

    def issue(
        self,
        user_id: int,
        kind: str,
        name: str = "",
        scope: str = "full",
        app_scope: str | None = None,
        by: chg.Actor = chg.ITSELF,
    ) -> tuple[str, dict[str, Any]]:
        if kind not in ("session", "key"):
            raise Invalid("kind must be session or key.")
        if scope not in SCOPES or (kind == "session" and scope != "full"):
            raise Invalid("scope must be post, sweep, read, or full.")
        cleaned_app: str | None = None
        if app_scope is not None and str(app_scope).strip():
            if scope != "post":
                raise Invalid("app restriction is only allowed for keys with scope 'post'.")
            cleaned_app = str(app_scope).strip().lower()
            if not APP_SLUG_RE.match(cleaned_app):
                raise Invalid("App slug must be 1–40 lowercase letters, digits, hyphens, or underscores.")
        raw = (SESSION_PREFIX if kind == "session" else KEY_PREFIX) + secrets.token_urlsafe(32)
        now = time.time()
        row: dict[str, Any] = {
            "user_id": user_id,
            "kind": kind,
            "name": (name or ("Browser" if kind == "session" else "API key")).strip()[:80],
            "scope": scope,
            "app_scope": cleaned_app,
            "prefix": raw[:8],
            "token_hash": _h(raw),
            "created_at": now,
            "last_used_at": now if kind == "session" else None,
            "expires_at": now + self.session_days * 86400 if kind == "session" else None,
        }
        with self.db.tx():
            row["id"] = int(
                self.db.x(
                    "INSERT INTO tokens(user_id,kind,name,scope,app_scope,prefix,token_hash,created_at,last_used_at,expires_at) "
                    "VALUES(:user_id,:kind,:name,:scope,:app_scope,:prefix,:token_hash,:created_at,:last_used_at,:expires_at)",
                    row,
                ).lastrowid
            )
            if kind == "key":
                if cleaned_app:
                    chg.app_seen(self.db, now, by, cleaned_app, "Its first key")
                chg.record(self.db, now, by, "key.created", f"key:{row['id']}", row["name"], f"New key, scope {scope}")
        return raw, row

    def check(self, raw: str | None) -> tuple[dict[str, Any], dict[str, Any]] | None:
        if not raw or not raw.startswith((SESSION_PREFIX, KEY_PREFIX)):
            return None
        t = self.db.one("SELECT * FROM tokens WHERE token_hash=?", (_h(raw),))
        if not t:
            return None
        now = time.time()
        if t["expires_at"] and now > t["expires_at"]:
            self.db.x("DELETE FROM tokens WHERE id=?", (t["id"],))
            return None
        u = self.db.one("SELECT * FROM users WHERE id=?", (t["user_id"],))
        if not u:
            return None
        if now - self._touch.get(t["id"], 0) > 60:
            self._touch[t["id"]] = now
            exp = now + self.session_days * 86400 if t["kind"] == "session" else None
            self.db.x("UPDATE tokens SET last_used_at=?, expires_at=COALESCE(?, expires_at) WHERE id=?", (now, exp, t["id"]))
        return u, t

    def still_valid(self, token_id: int) -> bool:
        """Whether a token still exists, without counting as use of it."""
        return bool(
            self.db.val("SELECT 1 FROM tokens WHERE id=? AND (expires_at IS NULL OR expires_at > ?)", (token_id, time.time()))
        )

    def _drop(self, rows: list[dict[str, Any]], by: chg.Actor) -> int:
        for t in rows:
            self.db.x("DELETE FROM tokens WHERE id=?", (t["id"],))
            if t["kind"] == "key":
                chg.record(self.db, time.time(), by, "key.deleted", f"key:{t['id']}", t["name"], "Key removed")
        return len(rows)

    def revoke(self, user_id: int, token_id: int, kind: str | None = None, by: chg.Actor = chg.ITSELF) -> bool:
        with self.db.tx():
            rows = self.db.q(
                "SELECT id, kind, name FROM tokens WHERE id=? AND user_id=? AND (? IS NULL OR kind=?)", (token_id, user_id, kind, kind)
            )
            return self._drop(rows, by) > 0

    def revoke_all(self, user_id: int, by: chg.Actor = chg.ITSELF) -> int:
        with self.db.tx():
            return self._drop(self.db.q("SELECT id, kind, name FROM tokens WHERE user_id=?", (user_id,)), by)

    def rename(self, user_id: int, name: str) -> dict[str, Any]:
        self.db.x("UPDATE users SET name=? WHERE id=?", ((name or "").strip()[:80], user_id))
        return self.get_user(user_id)

    def keys(self, user_id: int) -> list[dict[str, Any]]:
        return self.db.q("SELECT * FROM tokens WHERE user_id=? AND kind='key' ORDER BY created_at", (user_id,))
