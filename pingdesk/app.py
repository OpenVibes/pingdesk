"""FastAPI application: REST under /api/v1, MCP at /mcp, /notify.py, web app at /app/, landing at /."""

from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack, asynccontextmanager, suppress
import logging
from pathlib import Path
import time
from typing import AsyncIterator, Callable

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.routing import Mount, Route

from . import NAME, SLOGAN, SLUG, __version__, changes
from .auth import Auth
from .bus import Bus
from .config import Settings
from .core import Desk
from .db import DB, AppError, Vault
from .guard import Guard
from .mcp_tools import create_mcp
from .routes import public as public_router
from .routes import router as api_router
from .routes_auth import router as auth_router

log = logging.getLogger("pingdesk")
WEB = Path(__file__).parent / "web"

HTML_CSP = (
    "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; connect-src 'self'; font-src 'self'; frame-ancestors 'none'; "
    "base-uri 'none'; form-action 'self'"
)

PLACEHOLDER = f"""<!doctype html><meta charset="utf-8"><title>{NAME}</title>
<body style="font:16px/1.5 system-ui,sans-serif;background:#F4F0E7;color:#1C1A17;margin:12vh auto;max-width:34rem;padding:0 1.25rem">
<h1 style="margin:0 0 .5rem">{NAME}</h1>
<p style="margin:0 0 1rem;color:#57524A">{SLOGAN}</p>
<p>The web app isn't installed in this build yet. The API docs are at <a href="/api/docs" style="color:#7A2E4D">/api/docs</a> and the sender helper is at <a href="/notify.py" style="color:#7A2E4D">/notify.py</a>.</p>
</body>"""


DOCS = f"""<!doctype html><meta charset="utf-8"><title>{NAME} API</title>
<body style="font:16px/1.5 system-ui,sans-serif;background:#F4F0E7;color:#1C1A17;margin:12vh auto;max-width:34rem;padding:0 1.25rem">
<h1 style="margin:0 0 .5rem">{NAME} API</h1>
<p>Every route is described in <a href="/api/openapi.json" style="color:#7A2E4D">/api/openapi.json</a>. Open that address in any OpenAPI viewer or API client.</p>
</body>"""


class Site(StaticFiles):
    """Serves static files from `directory` when present; shows a plain placeholder otherwise without creating folders."""

    def __init__(self, directory: Path, spa: bool = False) -> None:
        super().__init__(directory=directory, html=True, check_dir=False)
        self.root = Path(directory)
        self.spa = spa

    async def get_response(self, path: str, scope):  # type: ignore[no-untyped-def]
        if not (self.root / "index.html").is_file():
            return HTMLResponse(PLACEHOLDER)
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as e:
            if e.status_code == 404 and self.spa and "." not in path.rsplit("/", 1)[-1]:
                return await super().get_response("index.html", scope)
            raise


async def _worker(app: FastAPI, wake_event: asyncio.Event) -> None:
    desk: Desk = app.state.desk
    while True:
        try:
            await asyncio.to_thread(desk.run_tick, wait=False)
        except Exception:  # noqa: BLE001
            log.exception("Background tick failed")
        wake_event.clear()
        with suppress(asyncio.TimeoutError):
            await asyncio.wait_for(wake_event.wait(), timeout=5.0)


def create_app(settings: Settings | None = None, *, clock: Callable[[], float] | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    settings.data.mkdir(parents=True, exist_ok=True)
    db = DB(settings.data / "pingdesk.db")
    changes.fill(db)
    vault = Vault(settings.data)
    bus = Bus()
    desk = Desk(db, bus, vault, settings, clock=clock)
    auth = Auth(db, settings.session_days, settings.tz)

    @asynccontextmanager
    async def lifespan(a: FastAPI) -> AsyncIterator[None]:
        loop = asyncio.get_running_loop()
        bus.bind(loop)
        wake_event = asyncio.Event()
        desk.on_work = lambda: loop.call_soon_threadsafe(wake_event.set)
        tasks: list[asyncio.Task[Any]] = []
        if settings.run_background:
            tasks.append(asyncio.create_task(_worker(a, wake_event)))
            if settings.demo and settings.demo_tick > 0:
                from .demo import demo_ticker

                tasks.append(asyncio.create_task(demo_ticker(a, settings.demo_tick)))
        async with AsyncExitStack() as stack:
            for mgr in a.state.mcp.values():
                await stack.enter_async_context(mgr.run())
            yield
        desk.on_work = None
        for t in tasks:
            t.cancel()
        for t in tasks:
            with suppress(asyncio.CancelledError):
                await t

    app = FastAPI(
        title=NAME,
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.db = db
    app.state.vault = vault
    app.state.bus = bus
    app.state.desk = desk
    app.state.auth = auth
    app.state.started = time.time()

    app.include_router(auth_router)
    app.include_router(api_router)
    app.include_router(public_router)

    app.state.mcp, mcp_asgi = create_mcp(app)
    for path in ("/mcp", "/mcp/"):
        app.router.routes.append(
            Route(path, endpoint=mcp_asgi, methods=["GET", "POST", "DELETE"], include_in_schema=False)
        )

    @app.exception_handler(AppError)
    async def _err(_: Request, e: AppError) -> JSONResponse:
        return JSONResponse({"detail": e.detail}, status_code=e.status)

    @app.exception_handler(RequestValidationError)
    async def _invalid(_: Request, e: RequestValidationError) -> JSONResponse:
        first = e.errors()[0] if e.errors() else {}
        where = ".".join(str(x) for x in first.get("loc", ())[1:])
        return JSONResponse(
            {"detail": f"{where + ': ' if where else ''}{first.get('msg', 'Invalid request.')}"},
            status_code=422,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, e: StarletteHTTPException) -> JSONResponse:
        return JSONResponse(
            {"detail": e.detail if isinstance(e.detail, str) else "Error."},
            status_code=e.status_code,
            headers=getattr(e, "headers", None),
        )

    app.add_middleware(Guard, fastapi_app=app)

    @app.middleware("http")
    async def _headers(request: Request, call_next):  # type: ignore[no-untyped-def]
        r = await call_next(request)
        r.headers.setdefault("X-Content-Type-Options", "nosniff")
        r.headers.setdefault("Referrer-Policy", "no-referrer")
        if not request.url.path.startswith("/api/"):
            r.headers.setdefault("Cache-Control", "no-cache")
        if (r.headers.get("content-type") or "").lower().startswith("text/html"):
            r.headers.setdefault("Content-Security-Policy", HTML_CSP)
        return r

    @app.get("/api/v1/health")
    def health() -> dict[str, object]:
        return {"app": SLUG, "version": __version__, "ok": True}

    @app.get("/api/docs", include_in_schema=False)
    def docs() -> HTMLResponse:
        return HTMLResponse(DOCS)

    @app.get("/app", include_in_schema=False)
    def app_redirect() -> RedirectResponse:
        return RedirectResponse("/app/")

    app.router.routes.append(Mount("/app", app=Site(WEB / "app", spa=True), name="web"))
    app.router.routes.append(Mount("/", app=Site(WEB / "landing"), name="landing"))
    return app
