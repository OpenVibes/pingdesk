"""Time parsing/formatting in PINGDESK_TZ, URL origin helper, and plain-text helpers."""

from __future__ import annotations

from datetime import date, datetime, time as dt_time, timedelta
from functools import lru_cache
import re
from typing import Any
import urllib.parse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .db import Invalid

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CTRL_RE = re.compile(r"[\x00-\x1f\x7f]+")


@lru_cache(maxsize=64)
def zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo((name or "UTC").strip())
    except (ZoneInfoNotFoundError, ValueError, KeyError) as e:
        raise Invalid(f"Unknown time zone: {name!r}. Use a name like Asia/Kolkata or UTC.") from e


def fmt_ts(ts: float | None, tz: str = "UTC") -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, zone(tz)).isoformat(timespec="seconds")


def parse_iso(value: Any, tz: str = "UTC") -> float:
    s = str(value or "").strip()
    if not s:
        raise Invalid("Timestamp is required.")
    if _DATE_RE.match(s):
        try:
            d = date.fromisoformat(s)
        except ValueError as e:
            raise Invalid(f"Invalid date {s!r}.") from e
        return datetime.combine(d, dt_time.min, tzinfo=zone(tz)).timestamp()
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError as e:
        raise Invalid(f"Invalid timestamp {s!r}. Use ISO 8601 with an offset.") from e
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=zone(tz))
    if not 1970 <= dt.year <= 2200:
        raise Invalid("Timestamp year is out of range.")
    return dt.timestamp()


def parse_bound(value: str | None, *, end: bool, tz: str, now: float) -> float | None:
    """Parse a `from` (end=False) or `to` (end=True) filter value into a UTC epoch float."""
    if value is None or not str(value).strip():
        return None
    raw = str(value).strip()
    low = raw.lower()
    z = zone(tz)
    local_now = datetime.fromtimestamp(now, z)
    today = local_now.date()

    def start_of(d: date) -> float:
        return datetime.combine(d, dt_time.min, tzinfo=z).timestamp()

    def end_of(d: date) -> float:
        return datetime.combine(d, dt_time(23, 59, 59, 999999), tzinfo=z).timestamp()

    if low == "now":
        return now
    if low == "today":
        return end_of(today) if end else start_of(today)
    if low == "yesterday":
        y = today - timedelta(days=1)
        return end_of(y) if end else start_of(y)
    if low == "last 7 days":
        # 7 calendar dates inclusive: today plus the 6 preceding days.
        return end_of(today) if end else start_of(today - timedelta(days=6))
    if low == "this week":
        monday = today - timedelta(days=today.weekday())
        return end_of(today) if end else start_of(monday)
    if low == "this month":
        first = today.replace(day=1)
        return end_of(today) if end else start_of(first)
    if _DATE_RE.match(raw):
        try:
            d = date.fromisoformat(raw)
        except ValueError as e:
            raise Invalid(f"Invalid date {raw!r}.") from e
        return end_of(d) if end else start_of(d)

    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as e:
        raise Invalid(
            f"Can't read time {raw!r}. Use ISO 8601, YYYY-MM-DD, or today/yesterday/last 7 days/this week/this month."
        ) from e
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=z)
    return dt.timestamp()


def origin_of(url: str) -> str:
    """Return scheme://host[:port] with no credentials, path, or query."""
    try:
        p = urllib.parse.urlsplit((url or "").strip())
        port = f":{p.port}" if p.port else ""
    except ValueError:
        return ""
    if p.scheme not in ("http", "https") or not p.hostname:
        return ""
    host = f"[{p.hostname}]" if ":" in p.hostname else p.hostname
    return f"{p.scheme}://{host}{port}"


def one_line(text: str, limit: int = 200) -> str:
    """Collapse control chars/CR/LF and whitespace into one safe plain-text line."""
    clean = " ".join(_CTRL_RE.sub(" ", str(text or "")).split())
    if len(clean) <= limit:
        return clean
    return clean[: max(1, limit - 1)].rstrip() + "…"


def safe_fts_query(q: str) -> str:
    """Escape arbitrary user text into a safe FTS5 prefix query."""
    tokens = [t.strip() for t in str(q or "").split() if t.strip()]
    if not tokens:
        return ""
    parts = ['"' + t.replace('"', '""') + '"*' for t in tokens[:16]]
    return " ".join(parts)
