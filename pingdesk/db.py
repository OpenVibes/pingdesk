"""SQLite WAL storage, schema, errors, JSON helpers and Fernet secret vault."""

from __future__ import annotations

from contextlib import contextmanager, suppress
import json
import os
from pathlib import Path
import sqlite3
import threading
from typing import Any, Callable, Iterator
import uuid

from cryptography.fernet import Fernet, InvalidToken

SCHEMA_VERSION = 5

SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_version(version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);

CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL DEFAULT '',
  pass_hash TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'member',
  created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS tokens(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,                 -- session | key
  name TEXT NOT NULL DEFAULT '',
  scope TEXT NOT NULL DEFAULT 'full', -- post | sweep | read | full
  app_scope TEXT,                     -- optional app slug for post keys
  prefix TEXT NOT NULL,
  token_hash TEXT UNIQUE NOT NULL,
  created_at REAL NOT NULL,
  last_used_at REAL,
  expires_at REAL
);

CREATE TABLE IF NOT EXISTS alerts(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  revision INTEGER NOT NULL DEFAULT 1,
  key TEXT NOT NULL,
  app TEXT NOT NULL,
  kind TEXT NOT NULL,
  object TEXT NOT NULL DEFAULT '',
  summary TEXT NOT NULL,
  actor_type TEXT NOT NULL,
  actor_name TEXT NOT NULL,
  actor_via TEXT NOT NULL,
  needs TEXT NOT NULL,                -- agent | info
  priority TEXT NOT NULL DEFAULT 'normal', -- urgent | normal | low
  fetch_json TEXT,
  status TEXT NOT NULL,               -- open | claimed | needs_me | resolved | dismissed | info
  count INTEGER NOT NULL DEFAULT 1,
  first_at REAL NOT NULL,
  last_at REAL NOT NULL,
  first_seen_at REAL NOT NULL,
  last_seen_at REAL NOT NULL,
  claimed_by TEXT,
  claimed_token_id INTEGER,
  claimed_at REAL,
  lease_id TEXT,
  lease_until REAL,
  last_lease_id TEXT,
  last_lease_token_id INTEGER,
  last_lease_revision INTEGER,
  available_at REAL,
  release_count INTEGER NOT NULL DEFAULT 0,
  last_release_reason TEXT NOT NULL DEFAULT '',
  expired_count INTEGER NOT NULL DEFAULT 0,
  failed_count INTEGER NOT NULL DEFAULT 0,
  last_failure_reason TEXT NOT NULL DEFAULT '',
  stuck INTEGER NOT NULL DEFAULT 0,
  note TEXT NOT NULL DEFAULT '',
  question TEXT NOT NULL DEFAULT '',
  details TEXT NOT NULL DEFAULT '',
  answer TEXT NOT NULL DEFAULT '',
  answered_at REAL,
  question_count INTEGER NOT NULL DEFAULT 0,
  mail_id INTEGER,
  mail_sent_at REAL,
  mail_status TEXT NOT NULL DEFAULT 'none', -- none | off | pending | sent | retry | error
  mail_error TEXT NOT NULL DEFAULT '',
  mail_tries INTEGER NOT NULL DEFAULT 0,
  mail_due_at REAL,
  mail_revision INTEGER,
  stuck_mail_id INTEGER,
  stuck_mail_sent_at REAL,
  stuck_mail_status TEXT NOT NULL DEFAULT 'none', -- none | off | pending | sent | retry | error
  stuck_mail_error TEXT NOT NULL DEFAULT '',
  stuck_mail_tries INTEGER NOT NULL DEFAULT 0,
  stuck_mail_due_at REAL,
  stuck_mail_revision INTEGER,
  resolved_by TEXT,
  resolved_at REAL,
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_alerts_fold ON alerts(app, object, kind, needs, last_seen_at DESC);
CREATE INDEX IF NOT EXISTS idx_alerts_status ON alerts(status, stuck, lease_until, available_at);
CREATE INDEX IF NOT EXISTS idx_alerts_updated ON alerts(updated_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_alerts_created ON alerts(created_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_alerts_app ON alerts(app, status);
CREATE INDEX IF NOT EXISTS idx_alerts_mail_due ON alerts(mail_status, mail_due_at);
CREATE INDEX IF NOT EXISTS idx_alerts_stuck_mail_due ON alerts(stuck_mail_status, stuck_mail_due_at);

CREATE TABLE IF NOT EXISTS alert_keys(
  dedup_scope TEXT NOT NULL,
  key TEXT NOT NULL,
  alert_id INTEGER NOT NULL,
  folded INTEGER NOT NULL DEFAULT 0,
  seen_at REAL NOT NULL,
  PRIMARY KEY(dedup_scope, key)
);
CREATE INDEX IF NOT EXISTS idx_alert_keys_seen ON alert_keys(seen_at);
CREATE INDEX IF NOT EXISTS idx_alert_keys_alert ON alert_keys(alert_id);

CREATE VIRTUAL TABLE IF NOT EXISTS alerts_fts USING fts5(
  summary, object, kind, note, question,
  content='alerts', content_rowid='id'
);
CREATE TRIGGER IF NOT EXISTS alerts_ai AFTER INSERT ON alerts BEGIN
  INSERT INTO alerts_fts(rowid, summary, object, kind, note, question)
  VALUES (new.id, new.summary, new.object, new.kind, new.note, new.question);
END;
CREATE TRIGGER IF NOT EXISTS alerts_ad AFTER DELETE ON alerts BEGIN
  INSERT INTO alerts_fts(alerts_fts, rowid, summary, object, kind, note, question)
  VALUES ('delete', old.id, old.summary, old.object, old.kind, old.note, old.question);
END;
CREATE TRIGGER IF NOT EXISTS alerts_au AFTER UPDATE OF summary, object, kind, note, question ON alerts BEGIN
  INSERT INTO alerts_fts(alerts_fts, rowid, summary, object, kind, note, question)
  VALUES ('delete', old.id, old.summary, old.object, old.kind, old.note, old.question);
  INSERT INTO alerts_fts(rowid, summary, object, kind, note, question)
  VALUES (new.id, new.summary, new.object, new.kind, new.note, new.question);
END;

CREATE TABLE IF NOT EXISTS playbooks(
  kind TEXT PRIMARY KEY,
  app TEXT NOT NULL,
  mode TEXT NOT NULL DEFAULT 'handle',      -- handle | info
  read_tool TEXT NOT NULL DEFAULT '',
  instructions TEXT NOT NULL DEFAULT '',
  allow_agent_actors INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS webhooks(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  kind TEXT NOT NULL,
  min_priority TEXT NOT NULL DEFAULT 'normal', -- low | normal | urgent
  origin TEXT NOT NULL,
  url_enc TEXT NOT NULL,
  token_enc TEXT,
  token_last4 TEXT NOT NULL DEFAULT '',
  enabled INTEGER NOT NULL DEFAULT 1,
  last_status TEXT NOT NULL DEFAULT '',
  last_http INTEGER,
  last_error TEXT NOT NULL DEFAULT '',
  last_fired_at REAL,
  consecutive_failures INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS webhook_deliveries(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  webhook_id INTEGER NOT NULL REFERENCES webhooks(id) ON DELETE CASCADE,
  alert_id INTEGER NOT NULL REFERENCES alerts(id) ON DELETE CASCADE,
  payload_json TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending', -- pending | delivered | failed | skipped
  attempts INTEGER NOT NULL DEFAULT 0,
  http_status INTEGER,
  error TEXT NOT NULL DEFAULT '',
  next_try_at REAL,
  created_at REAL NOT NULL,
  finished_at REAL
);
CREATE INDEX IF NOT EXISTS idx_deliveries_due ON webhook_deliveries(status, next_try_at, id);
CREATE INDEX IF NOT EXISTS idx_deliveries_alert ON webhook_deliveries(alert_id, webhook_id);

CREATE TABLE IF NOT EXISTS ingest_rejections(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  app TEXT NOT NULL,
  key_id INTEGER,
  alert_key TEXT NOT NULL DEFAULT '',
  error TEXT NOT NULL,
  at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rejections_app ON ingest_rejections(app, at DESC);

CREATE TABLE IF NOT EXISTS changes(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at REAL NOT NULL,
  kind TEXT NOT NULL,
  object TEXT NOT NULL,
  title TEXT NOT NULL,
  actor_type TEXT NOT NULL,
  actor_name TEXT NOT NULL,
  actor_via TEXT NOT NULL,
  summary TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_changes_at ON changes(at DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_changes_object ON changes(object, kind);

CREATE TABLE IF NOT EXISTS tombstones(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,
  object_id TEXT NOT NULL,
  title TEXT NOT NULL,
  deleted_at REAL NOT NULL,
  by_name TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tombstones_at ON tombstones(deleted_at);
"""


class AppError(Exception):
    status = 400

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class Invalid(AppError):
    status = 400


class Unauthorized(AppError):
    status = 401


class Forbidden(AppError):
    status = 403


class NotFound(AppError):
    status = 404


class Conflict(AppError):
    status = 409


class TooLarge(AppError):
    status = 413


class TooMany(AppError):
    status = 429


def jload(v: Any, default: Any = None) -> Any:
    if v is None or v == "":
        return default
    try:
        return json.loads(v)
    except (TypeError, ValueError):
        return default


def jdump(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))


class Vault:
    """Encrypts webhook URLs, webhook bearer tokens and Ping Mail keys at rest with <data>/secret.key."""

    def __init__(self, data_dir: Path) -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        key_path = data_dir / "secret.key"
        if not key_path.exists():
            fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(Fernet.generate_key())
        self._f = Fernet(key_path.read_bytes().strip())

    def lock(self, value: str | None) -> str | None:
        return self._f.encrypt(value.encode("utf-8")).decode("ascii") if value else None

    def open(self, value: str | None) -> str:
        if not value:
            return ""
        try:
            return self._f.decrypt(value.encode("ascii")).decode("utf-8")
        except (InvalidToken, ValueError):
            return ""


class DB:
    def __init__(self, path: Path | str) -> None:
        self.path = str(path)
        self._local = threading.local()
        c = sqlite3.connect(self.path, timeout=30)
        with suppress(OSError):                     # some mounts know no owners
            os.chmod(self.path, 0o600)              # it holds password hashes; the files beside it copy this
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA foreign_keys=ON")
        c.executescript(SCHEMA)
        existing_cols = {r[1] for r in c.execute("PRAGMA table_info(alerts)").fetchall()}
        migrations = (
            ("last_lease_id", "TEXT"),
            ("last_lease_token_id", "INTEGER"),
            ("last_lease_revision", "INTEGER"),
            ("failed_count", "INTEGER NOT NULL DEFAULT 0"),
            ("last_failure_reason", "TEXT NOT NULL DEFAULT ''"),
            ("stuck", "INTEGER NOT NULL DEFAULT 0"),
            ("stuck_mail_id", "INTEGER"),
            ("stuck_mail_sent_at", "REAL"),
            ("stuck_mail_status", "TEXT NOT NULL DEFAULT 'none'"),
            ("stuck_mail_error", "TEXT NOT NULL DEFAULT ''"),
            ("stuck_mail_tries", "INTEGER NOT NULL DEFAULT 0"),
            ("stuck_mail_due_at", "REAL"),
            ("stuck_mail_revision", "INTEGER"),
            ("answer", "TEXT NOT NULL DEFAULT ''"),
            ("answered_at", "REAL"),
            ("question_count", "INTEGER NOT NULL DEFAULT 0"),
        )
        for col, ddl in migrations:
            if col not in existing_cols:
                c.execute(f"ALTER TABLE alerts ADD COLUMN {col} {ddl}")
        if c.execute("SELECT version FROM schema_version").fetchone() is None:
            c.execute("INSERT INTO schema_version(version) VALUES(?)", (SCHEMA_VERSION,))
        else:
            c.execute("UPDATE schema_version SET version=?", (SCHEMA_VERSION,))
        if c.execute("SELECT v FROM meta WHERE k='instance_id'").fetchone() is None:
            c.execute("INSERT INTO meta(k,v) VALUES('instance_id', ?)", (jdump(str(uuid.uuid4())),))
        c.commit()
        c.close()

    def conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "c", None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=30, isolation_level=None, check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA synchronous=NORMAL")
            c.execute("PRAGMA busy_timeout=30000")
            self._local.c = c
        return c

    def close_thread(self) -> None:
        c = getattr(self._local, "c", None)
        if c is not None:
            c.close()
            self._local.c = None

    def q(self, sql: str, args: tuple | list | dict = ()) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn().execute(sql, args).fetchall()]

    def one(self, sql: str, args: tuple | list | dict = ()) -> dict[str, Any] | None:
        r = self.conn().execute(sql, args).fetchone()
        return dict(r) if r else None

    def val(self, sql: str, args: tuple | list | dict = (), default: Any = None) -> Any:
        r = self.conn().execute(sql, args).fetchone()
        return r[0] if r and r[0] is not None else default

    def x(self, sql: str, args: tuple | list | dict = ()) -> sqlite3.Cursor:
        return self.conn().execute(sql, args)

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        c = self.conn()
        if c.in_transaction:
            yield c
            return
        c.execute("BEGIN IMMEDIATE")
        self._local.after = []
        try:
            yield c
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            self._local.after = []
            raise
        todo, self._local.after = self._local.after, []
        for fn in todo:
            fn()

    def after(self, fn: Callable[[], None]) -> None:
        if self.conn().in_transaction:
            self._local.after.append(fn)
        else:
            fn()

    def meta(self, k: str, default: Any = None) -> Any:
        return jload(self.val("SELECT v FROM meta WHERE k=?", (k,)), default)

    def set_meta(self, k: str, value: Any) -> None:
        self.x("INSERT INTO meta(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, jdump(value)))

    def instance_id(self) -> str:
        return str(self.meta("instance_id", ""))
