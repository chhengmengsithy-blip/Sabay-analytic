"""FastAPI application: wiring, CORS, error envelope, startup seed."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import Callable
from contextlib import asynccontextmanager
from typing import Any, cast

from fastapi import APIRouter, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request

from app.api import (
    account,
    admin,
    agents,
    auth,
    charts,
    content,
    desk,
    engines,
    google,
    markets,
    meta,
    strategies,
    trading,
)
from app.core.config import settings
from app.core.db import init_db
from app.core.errors import ApiError, api_error_handler, http_error_handler, validation_handler
from app.smdi import gateway as market_data

log = logging.getLogger("spt")


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    # Warm the market cache in the background so the first price request is a
    # memory read, not a provider round-trip.
    # The warm loop makes real provider calls; tests must never leave it running
    # (it would race the suite and hit the network).
    if settings.env != "test":
        try:
            from app.services import feed

            feed.start_warmer()
        except Exception as exc:
            log.warning("feed warmer not started: %s", exc)
    # Biquote XAUUSD: one SignalR connection owned by the process. Ticks feed the
    # chart, the engine snapshot and the quote cache — never a second socket.
    if settings.env != "test":
        try:
            from app.services import biquote

            started = biquote.start()
            log.info("biquote stream %s", "started" if started else "not started")
        except Exception as exc:
            log.warning("biquote stream not started: %s", exc)
    # Real headlines: RSS refresher so the first page view is already warm.
    if settings.env != "test":
        try:
            from app.services import news as news_service
            from app.services import research_news

            news_service.start()
            research_news.register()
        except Exception as exc:
            log.warning("news refresher not started: %s", exc)
    # Calendar: the warmer keeps the release window in memory so a page view never
    # waits on the provider, and around a print it refreshes every 45 s so the
    # number appears as it lands rather than fifteen minutes later.
    if settings.env != "test":
        try:
            from app.services import calendar as calendar_service

            calendar_service.start()
        except Exception as exc:
            log.warning("calendar warmer not started: %s", exc)
    if settings.env != "test":
        try:
            from app.services import seed as seed_service

            if seed_service.demo_seed_enabled():
                seed_service.seed()
            else:
                # Production default: no auto-created demo account, and any demo
                # login still using the README's public password is locked (F-17).
                seed_service.lock_default_demo_login()
        except Exception as exc:  # a bad seed must never stop the API from booting
            log.warning("seed skipped: %s", exc)
    market_service = None
    if settings.smdi_autostart:
        from app.smdi.gateway import get_service

        market_service = get_service()
        market_service.start()
        log.info("smdi: market data service started")

    # Alert evaluation: a price level that was armed is watched until it is
    # reached, so the sweep has to run without a browser open.
    alert_stop = asyncio.Event()
    alert_task: asyncio.Task[None] | None = None
    # Signal broadcast rides the same lifecycle: a published setup reaches a linked
    # Telegram chat without a browser open.
    broadcast_stop = asyncio.Event()
    broadcast_task: asyncio.Task[None] | None = None
    expiry_stop = asyncio.Event()
    expiry_task: asyncio.Task[None] | None = None
    grading_stop = asyncio.Event()
    grading_task: asyncio.Task[None] | None = None
    if settings.env != "test" and settings.background_jobs:
        from app.services import alerts, desk_broadcast, grading, plan_expiry

        alert_task = asyncio.create_task(alerts.run_forever(alert_stop))
        # Desk broadcast supersedes the card-only loop: it sweeps every pair, stores
        # the strong setups as desk signals, delivers entries and then their results.
        broadcast_task = asyncio.create_task(desk_broadcast.run_forever(broadcast_stop))
        # Outcome grading is a write: it runs here on a clock, never inside a GET.
        grading_task = asyncio.create_task(grading.run_forever(grading_stop))
        # Staff-granted plans that reached their end date: the quota layer already
        # refuses them; this loop performs the visible downgrade to Free, hourly.
        expiry_task = asyncio.create_task(plan_expiry.run_forever(expiry_stop))

    log.info("desk api ready · env=%s version=%s", settings.env, settings.version)
    yield
    if broadcast_task is not None:
        broadcast_stop.set()
        with contextlib.suppress(asyncio.CancelledError):
            await broadcast_task
    if alert_task is not None:
        alert_stop.set()
        with contextlib.suppress(asyncio.CancelledError):
            await alert_task
    if expiry_task is not None:
        expiry_stop.set()
        with contextlib.suppress(asyncio.CancelledError):
            await expiry_task
    if grading_task is not None:
        grading_stop.set()
        with contextlib.suppress(asyncio.CancelledError):
            await grading_task
    if market_service is not None:
        await market_service.stop()
    try:
        from app.services import biquote, feed
        from app.services import news as news_service

        news_service.stop()
        biquote.stop()
        feed.stop_warmer()
        feed.close_client()
    except Exception:
        pass


# F-14: the interactive API docs and the OpenAPI schema are a development aid.
# In production they are switched off — the route map is not public.
def _docs_urls(env: str) -> tuple[str | None, str | None, str | None]:
    """(docs_url, redoc_url, openapi_url) for an environment name."""
    if env == "prod":
        return None, None, None
    return "/docs", "/redoc", "/openapi.json"


_IS_PROD = settings.env == "prod"
_DOCS_URL, _REDOC_URL, _OPENAPI_URL = _docs_urls(settings.env)

app = FastAPI(
    title=settings.app_name,
    version=settings.version,
    description=(
        "Desk API for the SABAY Analytics frontend.\n\n"
        "Every response is `{ok, data}` or `{ok: false, error}`. Auth is a HttpOnly "
        "session cookie or `Authorization: Bearer <token>`.\n\n"
        "Quota rule: a card that returns PLAN costs no daily signal; only LIVE BUY/SELL "
        "signals do. Every deduction commits in the same transaction as the thing it pays for."
    ),
    lifespan=lifespan,
    docs_url=_DOCS_URL,
    redoc_url=_REDOC_URL,
    openapi_url=_OPENAPI_URL,
)


class _SecurityHeadersMiddleware:
    """Baseline hardening on every response (F-14).

    Pure ASGI (not BaseHTTPMiddleware) so the SSE stream and the CSV export keep
    streaming untouched — only the response headers are amended.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("X-Content-Type-Options", "nosniff")
                headers.setdefault("Referrer-Policy", "no-referrer")
                headers.setdefault("X-Frame-Options", "DENY")
                headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
                headers.setdefault("X-Permitted-Cross-Domain-Policies", "none")
            await send(message)

        await self.app(scope, receive, send_with_headers)


#: Request bodies are small JSON documents. Screenshots travel base64 inside
#: JSON on the chart-analyzer routes, so those get a larger (still bounded) cap.
DEFAULT_BODY_LIMIT = 1 * 1024 * 1024
UPLOAD_BODY_LIMIT = 12 * 1024 * 1024
_UPLOAD_PATH_PREFIXES = ("/api/v1/chart-analyzer",)


class _BodyLimitMiddleware:
    """Reject oversized request bodies before any handler sees them (hardening).

    Pure ASGI: the body is read up to the cap and replayed to the app. A
    Content-Length over the cap is rejected immediately without reading it.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    @staticmethod
    def _limit_for(path: str) -> int:
        if any(path.startswith(prefix) for prefix in _UPLOAD_PATH_PREFIXES):
            return UPLOAD_BODY_LIMIT
        return DEFAULT_BODY_LIMIT

    @staticmethod
    async def _reject(send: Any) -> None:
        body = json.dumps(
            {
                "ok": False,
                "error": {"code": "payload_too_large", "message": "Request body is too large.", "details": None},
            }
        ).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http" or scope.get("method") not in ("POST", "PUT", "PATCH"):
            await self.app(scope, receive, send)
            return

        limit = self._limit_for(scope.get("path") or "")
        headers = Headers(scope=scope)
        declared = headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > limit:
            await self._reject(send)
            return

        chunks: list[bytes] = []
        total = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body") or b""
            total += len(chunk)
            if total > limit:
                await self._reject(send)
                return
            chunks.append(chunk)
            if not message.get("more_body"):
                break

        full_body = b"".join(chunks)
        delivered = False

        async def replay() -> dict[str, Any]:
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": full_body, "more_body": False}
            return {"type": "http.disconnect"}

        await self.app(scope, replay, send)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(_SecurityHeadersMiddleware)
app.add_middleware(_BodyLimitMiddleware)

# Starlette types the handler map by `Exception`; each handler below narrows to
# the concrete error it answers, which is what the framework does at runtime.
ExceptionHandler = Callable[[Request, Any], Any]

app.add_exception_handler(ApiError, cast(ExceptionHandler, api_error_handler))
app.add_exception_handler(RequestValidationError, cast(ExceptionHandler, validation_handler))
app.add_exception_handler(StarletteHTTPException, cast(ExceptionHandler, http_error_handler))

v1 = APIRouter(prefix="/api/v1")
v1.include_router(auth.router)
v1.include_router(auth.me_router)
v1.include_router(google.router)
v1.include_router(desk.router)
v1.include_router(trading.router)
v1.include_router(content.router)
v1.include_router(account.router)
v1.include_router(meta.router)
v1.include_router(engines.router)
v1.include_router(strategies.router)
v1.include_router(charts.router)
v1.include_router(agents.router)
v1.include_router(markets.router)
v1.include_router(admin.router)
v1.include_router(market_data.router)


@v1.get("/")
def api_index():
    if _IS_PROD:
        # F-14: no public route index in production.
        return {"ok": True, "data": {"name": settings.app_name, "version": settings.version}}
    return {
        "ok": True,
        "data": {
            "name": settings.app_name,
            "version": settings.version,
            "docs": "/docs",
            "routes": [
                "/api/v1/auth/register",
                "/api/v1/auth/login",
                "/api/v1/auth/google/start",
                "/api/v1/me",
                "/api/v1/cards/analyze",
                "/api/v1/cards/{id}/recheck",
                "/api/v1/indicators",
                "/api/v1/chart-analyzer/analyze",
                "/api/v1/signals",
                "/api/v1/trades",
                "/api/v1/journal",
                "/api/v1/alerts",
                "/api/v1/performance",
                "/api/v1/track-record",
                "/api/v1/news",
                "/api/v1/pulse",
                "/api/v1/news-signals",
                "/api/v1/chat/ask",
                "/api/v1/backtest",
                "/api/v1/billing/plans",
                "/api/v1/billing/checkout",
                "/api/v1/promo",
                "/api/v1/telegram",
                "/api/v1/settings",
                "/api/v1/account/export",
                "/api/v1/health",
                "/api/v1/meta",
                "/api/v1/engines/catalog",
                "/api/v1/engines/{id}/run",
                "/api/v1/stream",
            ],
        },
    }


app.include_router(v1)


@app.get("/", include_in_schema=False)
def root():
    return JSONResponse(
        {
            "ok": True,
            "data": {
                "service": settings.app_name,
                "version": settings.version,
                "api": "/api/v1",
                "docs": None if _IS_PROD else "/docs",
                "health": "/api/v1/health",
            },
        }
    )


@app.get("/healthz", include_in_schema=False)
def healthz():
    return {"ok": True}
