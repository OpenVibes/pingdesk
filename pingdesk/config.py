"""Settings from environment variables. Generic defaults; personal values live only in server/.env."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path


@dataclass
class Settings:
    data: Path = Path("/data")
    bind: str = "0.0.0.0"
    port: int = 8650
    tz: str = "UTC"
    registration: str = "closed"
    session_days: int = 30
    fold_seconds: int = 600
    lease_seconds: int = 900
    retention_days: int = 30
    public_url: str = ""
    mail_url: str = ""
    mail_key: str = ""
    demo: bool = False
    demo_tick: int = 0
    run_background: bool = True

    @classmethod
    def from_env(cls) -> "Settings":
        e = os.environ.get
        return cls(
            data=Path(e("PINGDESK_DATA", "/data")),
            bind=e("PINGDESK_BIND", "0.0.0.0").strip(),
            port=int(e("PINGDESK_PORT", "8650")),
            tz=e("PINGDESK_TZ", "UTC").strip() or "UTC",
            registration=e("PINGDESK_REGISTRATION", "closed").strip().lower(),
            session_days=max(1, int(e("PINGDESK_SESSION_DAYS", "30"))),
            fold_seconds=max(0, int(e("PINGDESK_FOLD_SECONDS", "600"))),
            lease_seconds=max(60, min(3600, int(e("PINGDESK_LEASE_SECONDS", "900")))),
            retention_days=max(1, int(e("PINGDESK_RETENTION_DAYS", "30"))),
            public_url=e("PINGDESK_PUBLIC_URL", "").strip().rstrip("/"),
            mail_url=e("PINGDESK_MAIL_URL", "").strip().rstrip("/"),
            mail_key=e("PINGDESK_MAIL_KEY", "").strip(),
            demo=e("PINGDESK_DEMO", "off").strip().lower() in ("1", "on", "true", "yes"),
            demo_tick=max(0, int(e("PINGDESK_DEMO_TICK", "0"))),
        )
