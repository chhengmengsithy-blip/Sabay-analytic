"""Real market data feed — ingestion, cache, refresh engine.

Two public, key-free sources are used:

  * Binance public market-data mirror (``data-api.binance.vision``) for crypto
    (BTCUSDT, ETHUSDT): klines and 24h tickers, no API key, no account.
  * Yahoo Finance chart endpoint for everything else: COMEX gold futures for
    XAUUSD, the cash FX pairs, the Nasdaq-100 cash index and WTI crude.

Design rules
------------
1. **Never lie.** If a provider fails, the caller is told so (``None`` /
   ``data_status``); the desk's deterministic tape is an explicit fallback, not a
   silent substitute.
2. **Never hammer.** One shared keep-alive HTTP client, one refresh in flight per
   key, exponential backoff with jitter and a per-symbol circuit breaker.
3. **Reads never block on a provider.** Browser reads are served from cache; a
   value a little older than the read TTL is returned immediately and refreshed
   in the background (stale-while-revalidate).
4. **The refresh cadence is the configuration, not the TTL.** The warm loop uses
   ``refresh_quote`` / ``refresh_candles`` which bypass the read TTL entirely.
5. **Closed and forming bars are different things.** ``candles()`` returns closed
   bars only (what the engines may use); ``chart_bars()`` also returns the
   forming bar with ``is_closed: false`` (what the chart draws).

Timeframes are aggregated on UTC-aligned buckets, never by array position.
"""

from __future__ import annotations

import contextlib
import math
import os
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

import httpx

from app.core.config import settings as cfg
from app.services import biquote, history_archive

BINANCE_HOST = "https://data-api.binance.vision"
YAHOO_HOST = "https://query1.finance.yahoo.com"

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"

# --------------------------------------------------------------------- timing
# The warm loop targets below are the refresh cadence. The read TTLs are what a
# browser request is allowed to serve without touching the provider; they are
# deliberately *shorter* than the warm loop so a burst of readers can never
# trigger a provider call.
QUOTE_REFRESH = 2.0  # warm loop target for quotes
CANDLE_REFRESH = 6.0  # warm loop target for bars
QUOTE_TTL = 2.0  # read TTL; the warmer refreshes at the same cadence
CANDLE_TTL = 6.0
STALE_MAX = 45.0  # serve a value this old while a refresh runs in the background
FAIL_TTL = 5.0  # legacy: seconds to stay quiet after a provider error
BACKOFF_BASE = 0.5  # exponential backoff floor, seconds
BACKOFF_MAX = 30.0
CIRCUIT_AFTER = 4  # consecutive failures before the breaker opens
CIRCUIT_HOLD = 60.0  # max seconds the breaker stays open
HISTORY = 500  # bars fetched per series

Provider = Literal["binance", "yahoo", "biquote"]
DataStatus = Literal["LIVE", "DELAYED", "STALE", "OFFLINE", "UNAVAILABLE"]


@dataclass(frozen=True)
class FeedSymbol:
    id: str
    provider: Provider
    ticker: str
    note: str = ""
    # How old a provider timestamp may be before the value stops being LIVE.
    # Crypto prints continuously; futures/index/FX feeds are slower by nature and
    # gold's futures feed is licensed with a ~10 minute delay, so this is a
    # per-instrument expectation — not a claim that everything updates at once.
    source_max_age_ms: int = 10_000
    # Beyond this the value is STALE regardless of cache state.
    stale_after_ms: int = 120_000


# The desk's symbol ids mapped to a real, publicly quoted instrument. `note` is
# shown in the UI so nobody has to guess what the price actually is.
FEED: dict[str, FeedSymbol] = {
    # Biquote publishes a live XAUUSD tick (mid) over SignalR. It is the preferred
    # source for gold; the Yahoo/COMEX contract stays as an explicitly labelled
    # fallback when the adapter has nothing fresh (never merged into one series).
    "XAUUSD": FeedSymbol(
        "XAUUSD", "biquote", "XAUUSD", "Biquote live mid", source_max_age_ms=15_000, stale_after_ms=120_000
    ),
    "BTCUSDT": FeedSymbol("BTCUSDT", "binance", "BTCUSDT", "Binance spot", source_max_age_ms=8_000),
    "ETHUSDT": FeedSymbol("ETHUSDT", "binance", "ETHUSDT", "Binance spot", source_max_age_ms=8_000),
    # FX majors also stream from Biquote's live mid; Yahoo stays the labelled fallback.
    "EURUSD": FeedSymbol(
        "EURUSD", "biquote", "EURUSD", "Biquote live mid", source_max_age_ms=15_000, stale_after_ms=120_000
    ),
    "GBPUSD": FeedSymbol(
        "GBPUSD", "biquote", "GBPUSD", "Biquote live mid", source_max_age_ms=15_000, stale_after_ms=120_000
    ),
    "NAS100": FeedSymbol(
        "NAS100", "yahoo", "^NDX", "Nasdaq-100 cash", source_max_age_ms=300_000, stale_after_ms=900_000
    ),
    "USO": FeedSymbol("USO", "yahoo", "CL=F", "WTI front month", source_max_age_ms=300_000, stale_after_ms=900_000),
}

# timeframe -> (binance interval, yahoo interval, aggregation factor)
INTERVALS: dict[str, tuple[str, str, int]] = {
    "1m": ("1m", "1m", 1),
    "5m": ("5m", "5m", 1),
    "15m": ("15m", "15m", 1),
    "30m": ("30m", "30m", 1),
    "1h": ("1h", "60m", 1),
    "4h": ("4h", "60m", 4),
    "1d": ("1d", "1d", 1),
    "1w": ("1w", "1wk", 1),
    "1mo": ("1M", "1mo", 1),
}

# Yahoo rejects an interval whose range exceeds its own window.
YAHOO_RANGE = {"1m": "7d", "5m": "1mo", "15m": "1mo", "30m": "1mo", "60m": "6mo", "1d": "1y", "1wk": "5y", "1mo": "10y"}

#: Used only when the primary provider for a symbol has nothing usable. The
#: fallback is labelled as itself on the wire — provider and price basis are never
#: blended into one unlabelled candle series.
FALLBACK: dict[str, tuple[Provider, str, str]] = {
    "XAUUSD": ("yahoo", "GC=F", "COMEX gold front month (venue delay)"),
    "EURUSD": ("yahoo", "EURUSD=X", "Yahoo cash FX (indicative)"),
    "GBPUSD": ("yahoo", "GBPUSD=X", "Yahoo cash FX (indicative)"),
}

TF_SECONDS = {
    "1m": 60,
    "5m": 300,
    "15m": 900,
    "30m": 1_800,
    "1h": 3_600,
    "4h": 14_400,
    "1d": 86_400,
    "1w": 604_800,
}

SPAN_MS = {**{tf: seconds * 1000 for tf, seconds in TF_SECONDS.items()}, "1mo": 30 * 86_400_000}


def _utc(ts_ms: int) -> datetime:
    return datetime.fromtimestamp(ts_ms / 1000, tz=UTC)


def bucket_start_ms(ts_ms: int, timeframe: str) -> int:
    """UTC-aligned start of the bucket that contains `ts_ms`.

    This is the fix for the old 4h bug: bars are grouped by the time they belong
    to, never by their position in the response array. Weekly buckets start on
    Monday 00:00 UTC; monthly buckets start on the 1st at 00:00 UTC.
    """
    if timeframe == "1mo":
        moment = _utc(ts_ms)
        return int(datetime(moment.year, moment.month, 1, tzinfo=UTC).timestamp() * 1000)
    span = TF_SECONDS.get(timeframe, TF_SECONDS["15m"]) * 1000
    if timeframe == "1w":
        # 1970-01-01 was a Thursday; shift by 4 days so weeks start on Monday.
        offset = 4 * 86_400_000
        return ((ts_ms - offset) // span) * span + offset
    return (ts_ms // span) * span


def bucket_end_ms(ts_ms: int, timeframe: str) -> int:
    start = bucket_start_ms(ts_ms, timeframe)
    if timeframe == "1mo":
        moment = _utc(start)
        year = moment.year + (1 if moment.month == 12 else 0)
        month = 1 if moment.month == 12 else moment.month + 1
        return int(datetime(year, month, 1, tzinfo=UTC).timestamp() * 1000)
    return start + TF_SECONDS.get(timeframe, TF_SECONDS["15m"]) * 1000


@dataclass
class LiveStatus:
    live: bool = False
    last_ok: float | None = None
    last_error: str | None = None
    last_error_at: float | None = None
    calls: int = 0
    failures: int = 0
    by_symbol: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "live": self.live,
            "last_ok": int(self.last_ok * 1000) if self.last_ok else None,
            "last_error": self.last_error,
            "last_error_at": int(self.last_error_at * 1000) if self.last_error_at else None,
            "calls": self.calls,
            "failures": self.failures,
            "by_symbol": dict(self.by_symbol),
        }


# ------------------------------------------------------------------- plumbing
_lock = threading.Lock()
_key_locks: dict[str, threading.Lock] = {}
_inflight: set[str] = set()
_candles: dict[tuple[str, str], dict[str, Any]] = {}
_quotes: dict[str, dict[str, Any]] = {}
_penalty: dict[str, dict[str, float]] = {}
_status = LiveStatus()
_http: httpx.Client | None = None
_http_lock = threading.Lock()


def _client() -> httpx.Client:
    """One keep-alive client for the whole process.

    A new client per call meant a new TLS handshake per fetch: 590–650 ms against
    Yahoo versus 104–340 ms on a warm connection. The pool is deliberately small
    (this process serves 7 symbols) and connections expire after a minute.
    """
    global _http
    if _http is not None and not _http.is_closed:
        return _http
    with _http_lock:
        if _http is None or _http.is_closed:
            _http = httpx.Client(
                timeout=httpx.Timeout(10.0, connect=4.0, read=10.0, write=6.0, pool=4.0),
                headers={"User-Agent": UA, "Accept-Encoding": "gzip"},
                limits=httpx.Limits(max_connections=12, max_keepalive_connections=8, keepalive_expiry=60.0),
                follow_redirects=True,
            )
        return _http


def close_client() -> None:
    """Close pooled connections on shutdown."""
    global _http
    with _http_lock:
        if _http is not None:
            try:
                _http.close()
            finally:
                _http = None


def _flight(key: str) -> threading.Lock | None:
    """Return the key's lock if it can be taken, else None (someone else is on it).

    Non-blocking by design: a browser request that arrives while a refresh is
    running should read the cache, not queue behind the provider.
    """
    with _lock:
        lock = _key_locks.setdefault(key, threading.Lock())
    if not lock.acquire(blocking=False):
        return None
    return lock


def _release(lock: threading.Lock | None) -> None:
    if lock is not None and lock.locked():
        lock.release()


def _next_attempt_at(key: str) -> float:
    with _lock:
        entry = _penalty.get(key)
        return entry["next_at"] if entry else 0.0


def _on_failure(key: str, symbol: str, exc: Exception) -> None:
    now = time.time()
    with _lock:
        entry = _penalty.get(key) or {"failures": 0.0, "next_at": 0.0}
        failures = entry["failures"] + 1
        # exponential backoff with jitter, capped, and a breaker after N misses
        delay = min(BACKOFF_MAX, BACKOFF_BASE * (2 ** min(failures - 1, 6)))
        delay += random.uniform(0, delay * 0.25)
        if failures >= CIRCUIT_AFTER:
            delay = max(delay, min(CIRCUIT_HOLD, 5.0 * failures))
        _penalty[key] = {"failures": failures, "next_at": now + delay}
    _status.failures += 1
    _status.last_error = f"{type(exc).__name__}: {exc}"[:300]
    _status.last_error_at = now
    _status.by_symbol[symbol] = "error"


def _on_success(key: str, symbol: str) -> None:
    with _lock:
        _penalty.pop(key, None)
    _status.live = True
    _status.last_ok = time.time()
    _status.calls += 1
    _status.by_symbol[symbol] = "live"


# ------------------------------------------------------------------- providers
def _binance_rows(ticker: str, interval: str) -> list[dict[str, float]]:
    response = _client().get(
        f"{BINANCE_HOST}/api/v3/klines",
        params={"symbol": ticker, "interval": interval, "limit": HISTORY},
    )
    response.raise_for_status()
    rows = response.json()
    return [
        {
            "t": int(row[0]),
            "o": float(row[1]),
            "h": float(row[2]),
            "l": float(row[3]),
            "c": float(row[4]),
            "v": float(row[5]),
        }
        for row in rows
    ]


def _binance_quote_row(ticker: str) -> dict[str, Any]:
    response = _client().get(f"{BINANCE_HOST}/api/v3/ticker/24hr", params={"symbol": ticker})
    response.raise_for_status()
    data = response.json()
    price = float(data["lastPrice"])
    change = float(data.get("priceChangePercent", 0) or 0)
    prev = float(data.get("prevClosePrice") or price)
    return {
        "price": price,
        "change_pct": change,
        "prev_close": prev,
        "provider_ts": int(data.get("closeTime") or time.time() * 1000),
    }


def _yahoo_chart(ticker: str, interval: str, span: str) -> dict[str, Any]:
    response = _client().get(
        f"{YAHOO_HOST}/v8/finance/chart/{ticker}",
        params={"interval": interval, "range": span, "includePrePost": "false"},
    )
    response.raise_for_status()
    payload = response.json()
    chart = payload.get("chart") or {}
    result = chart.get("result")
    if not result:
        raise ValueError(f"yahoo: no data for {ticker} ({(chart.get('error') or {}).get('description')})")
    return result[0]


def _yahoo_rows(ticker: str, interval: str) -> list[dict[str, float]]:
    """Native provider rows, including the bar that is still forming.

    Nothing is dropped here: the forming/closed decision is made once, in
    `_normalise`, so both providers follow the same rule.
    """
    block = _yahoo_chart(ticker, interval, YAHOO_RANGE.get(interval, "1mo"))
    times = block.get("timestamp") or []
    quotes = (block.get("indicators") or {}).get("quote") or [{}]
    q = quotes[0]
    opens, highs, lows, closes = q.get("open") or [], q.get("high") or [], q.get("low") or [], q.get("close") or []
    volumes = q.get("volume") or []
    out: list[dict[str, float]] = []
    for i, ts in enumerate(times):
        try:
            o, h, low, c = opens[i], highs[i], lows[i], closes[i]
        except IndexError:
            continue
        if None in (o, h, low, c):
            continue
        out.append(
            {
                "t": int(ts) * 1000,
                "o": float(o),
                "h": float(h),
                "l": float(low),
                "c": float(c),
                "v": float(volumes[i] or 0) if i < len(volumes) else 0.0,
            }
        )
    return out


def _yahoo_quote_row(ticker: str) -> dict[str, Any]:
    block = _yahoo_chart(ticker, "5m", "1d")
    meta = block.get("meta") or {}
    price = meta.get("regularMarketPrice")
    if price is None:
        raise ValueError(f"yahoo: no regularMarketPrice for {ticker}")
    prev = meta.get("chartPreviousClose") or meta.get("previousClose") or price
    change = (float(price) - float(prev)) / float(prev) * 100 if prev else 0.0
    return {
        "price": float(price),
        "change_pct": round(change, 3),
        "prev_close": float(prev),
        "provider_ts": int((meta.get("regularMarketTime") or time.time()) * 1000),
    }


# --------------------------------------------------------------- normalisation
def _aggregate(rows: list[dict[str, float]], timeframe: str) -> list[dict[str, float]]:
    """Fold native bars into UTC buckets.

    Only buckets that actually contain provider bars are emitted: a gap in the
    source (a session break, a provider outage) stays a gap, it is never filled.
    """
    buckets: dict[int, dict[str, float]] = {}
    order: list[int] = []
    for row in rows:
        start = bucket_start_ms(int(row["t"]), timeframe)
        current = buckets.get(start)
        if current is None:
            buckets[start] = {
                "t": start,
                "o": row["o"],
                "h": row["h"],
                "l": row["l"],
                "c": row["c"],
                "v": row.get("v", 0.0),
            }
            order.append(start)
        else:
            current["h"] = max(current["h"], row["h"])
            current["l"] = min(current["l"], row["l"])
            current["c"] = row["c"]
            current["v"] = current.get("v", 0.0) + row.get("v", 0.0)

    out: list[dict[str, float]] = []
    for start in sorted(order):
        bar = buckets[start]
        out.append(bar)
    return out


def _normalise(
    symbol: str,
    timeframe: str,
    provider: str,
    rows: list[dict[str, float]],
    now_ms: int,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Split provider rows into (closed bars, forming bar).

    Both providers now go through this one function, so the rule is identical:
    a bar is closed once its UTC bucket has ended. The forming bar is the single
    newest bucket if it is still open. Future bars are dropped, never inserted.
    """
    received_at = now_ms
    aggregated = _aggregate(rows, timeframe) if rows else []
    closed: list[dict[str, Any]] = []
    forming: dict[str, Any] | None = None

    for bar in aggregated:
        end = bucket_end_ms(int(bar["t"]), timeframe)
        payload = {
            "t": int(bar["t"]),
            "o": round(float(bar["o"]), 8),
            "h": round(float(bar["h"]), 8),
            "l": round(float(bar["l"]), 8),
            "c": round(float(bar["c"]), 8),
            "v": round(float(bar.get("v", 0.0)), 8),
            "symbol": symbol,
            "timeframe": timeframe,
            "provider": provider,
            "provider_ts": int(bar["t"]),
            "received_at": received_at,
        }
        if end <= now_ms:
            closed.append({**payload, "is_closed": True})
        elif bar["t"] <= now_ms < end:
            forming = {**payload, "is_closed": False}
        # a bar that starts in the future is dropped on purpose
    closed.sort(key=lambda b: b["t"])
    return closed, forming


def _candle_status(info: FeedSymbol, entry: dict[str, Any] | None, now_ms: int) -> str:
    """Feed health for a candle series.

    A bar's *start* is old by definition (a 4h bucket starts 4h ago), so candle
    status is measured from when we last heard from the provider, not from the
    bar's own timestamp. Bar recency is reported separately as `provider_ts` and
    the forming bar.
    """
    if entry is None:
        return "OFFLINE"
    age = now_ms - int(entry.get("received_at") or 0)
    if age <= 60_000:
        return "LIVE"
    if age <= max(300_000, info.stale_after_ms):
        return "DELAYED"
    return "STALE"


# Freshness expectations per *actual* provider, not per symbol. When gold falls
# back from Biquote to Yahoo/COMEX the number is a delayed futures print, so it
# must be judged by the futures venue's clock — otherwise a perfectly normal
# 10-minute-old print would be flagged STALE forever.
_PROVIDER_EXPECTATION: dict[tuple[str, str], tuple[int, int]] = {
    ("XAUUSD", "yahoo"): (930_000, 2_400_000),
    ("XAUUSD", "biquote"): (15_000, 120_000),
    ("EURUSD", "biquote"): (15_000, 120_000),
    ("GBPUSD", "biquote"): (15_000, 120_000),
    ("EURUSD", "yahoo"): (180_000, 600_000),
    ("GBPUSD", "yahoo"): (180_000, 600_000),
}


def _expectation(info: FeedSymbol, actual_provider: str | None) -> tuple[int, int]:
    return _PROVIDER_EXPECTATION.get((info.id, actual_provider or ""), (info.source_max_age_ms, info.stale_after_ms))


# Venues that are licensed to publish with a delay. A print from one of these is
# never presented as real-time, however recently we fetched it.
_DELAYED_VENUES = {("XAUUSD", "yahoo"), ("USO", "yahoo"), ("NAS100", "yahoo")}


def _data_status(info: FeedSymbol, bar_or_quote: dict[str, Any] | None, now_ms: int) -> str:
    if bar_or_quote is None:
        return "OFFLINE"
    provider_ts = int(bar_or_quote.get("provider_ts") or bar_or_quote.get("received_at") or 0)
    age = now_ms - provider_ts
    actual = bar_or_quote.get("provider")
    max_age, stale_after = _expectation(info, actual)
    if age > stale_after:
        return "STALE"
    if age > max_age:
        return "DELAYED"
    return "DELAYED" if (info.id, actual) in _DELAYED_VENUES else "LIVE"


# -------------------------------------------------------------------- refresh
def _fallback_info(info: FeedSymbol) -> FeedSymbol | None:
    """The explicitly labelled alternative provider for a symbol, if any."""
    alt = FALLBACK.get(info.id)
    if alt is None:
        return None
    provider, ticker, note = alt
    return FeedSymbol(info.id, provider, ticker, note, source_max_age_ms=60_000, stale_after_ms=2_400_000)


# ----------------------------------------------------------------- historical data
# Ranged OHLCV pulled from the real providers. Nothing here ever invents a bar:
# if the provider cannot answer the requested window the result says so
# (``complete: False`` / ``bars: []``) and the caller must treat it as missing
# history, never as a signal to synthesize data.
HISTORY_CACHE_TTL = 300.0
HISTORY_CACHE_MAX = 128
_HISTORY_FAIL_TTL = 20.0
_history_cache: dict[tuple[str, str, int, int], tuple[float, dict[str, Any]]] = {}
_history_lock = threading.Lock()

#: Yahoo refuses an interval whose requested span exceeds its own window.
YAHOO_MAX_SPAN_DAYS: dict[str, int] = {
    "1m": 6,
    "5m": 55,
    "15m": 55,
    "30m": 55,
    "60m": 175,
    "1d": 3000,
    "1wk": 9000,
    "1mo": 9000,
}
_BINANCE_HISTORY_PAGE = 1000
_MAX_HISTORY_PAGES = 14


def _yahoo_block_rows(block: dict[str, Any]) -> list[dict[str, float]]:
    """Parse one /v8/finance/chart result block into native OHLCV rows."""
    times = block.get("timestamp") or []
    quotes = (block.get("indicators") or {}).get("quote") or [{}]
    q = quotes[0]
    opens, highs, lows, closes = q.get("open") or [], q.get("high") or [], q.get("low") or [], q.get("close") or []
    volumes = q.get("volume") or []
    out: list[dict[str, float]] = []
    for i, ts in enumerate(times):
        try:
            o, h, low, c = opens[i], highs[i], lows[i], closes[i]
        except IndexError:
            continue
        if None in (o, h, low, c):
            continue
        out.append(
            {
                "t": int(ts) * 1000,
                "o": float(o),
                "h": float(h),
                "l": float(low),
                "c": float(c),
                "v": float(volumes[i] or 0) if i < len(volumes) else 0.0,
            }
        )
    return out


def _binance_history_rows(ticker: str, interval: str, start_ms: int, end_ms: int) -> list[dict[str, float]]:
    """Paginated Binance klines for an explicit [start, end] window."""
    rows: list[dict[str, float]] = []
    cursor = int(start_ms)
    end = int(end_ms)
    for _page in range(_MAX_HISTORY_PAGES):
        if cursor > end:
            break
        response = _client().get(
            f"{BINANCE_HOST}/api/v3/klines",
            params={
                "symbol": ticker,
                "interval": interval,
                "startTime": cursor,
                "endTime": end,
                "limit": _BINANCE_HISTORY_PAGE,
            },
        )
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, list) or not data:
            break
        for row in data:
            rows.append(
                {
                    "t": int(row[0]),
                    "o": float(row[1]),
                    "h": float(row[2]),
                    "l": float(row[3]),
                    "c": float(row[4]),
                    "v": float(row[5]),
                }
            )
        last = int(data[-1][0])
        if last < cursor:
            break
        cursor = last + 1
        if len(data) < _BINANCE_HISTORY_PAGE:
            break
    return rows


def _yahoo_history_rows(ticker: str, interval: str, start_ms: int, end_ms: int) -> list[dict[str, float]]:
    """Yahoo chart rows for an explicit [start, end] window, chunked to fit limits."""
    max_days = YAHOO_MAX_SPAN_DAYS.get(interval, 55)
    span_ms = max_days * 86_400_000
    rows: list[dict[str, float]] = []
    cursor = int(start_ms)
    end = int(end_ms)
    for _chunk in range(_MAX_HISTORY_PAGES):
        if cursor >= end:
            break
        chunk_end = min(end, cursor + span_ms)
        response = _client().get(
            f"{YAHOO_HOST}/v8/finance/chart/{ticker}",
            params={
                "interval": interval,
                "period1": int(cursor // 1000),
                "period2": int(chunk_end // 1000) + 1,
                "includePrePost": "false",
            },
        )
        response.raise_for_status()
        payload = response.json()
        chart = payload.get("chart") or {}
        result = chart.get("result")
        if not result:
            if _chunk == 0:
                raise ValueError(
                    f"yahoo: no data for {ticker} ({(chart.get('error') or {}).get('description')})"
                )
            break
        rows.extend(_yahoo_block_rows(result[0]))
        cursor = chunk_end
    return rows


def _biquote_history_rows(symbol: str, timeframe: str) -> list[dict[str, float]]:
    """Whatever real history the Biquote REST endpoint holds for one symbol/timeframe."""
    if timeframe in biquote.TIMEFRAMES:
        series = biquote.bars(timeframe, biquote.HISTORY_LIMIT.get(timeframe, 192), symbol=symbol)
        if not series:
            return []
    else:
        # weekly/monthly: aggregate the real daily bars the same way live charts do
        daily = biquote.bars("1d", biquote.HISTORY_LIMIT.get("1d", 500), symbol=symbol)
        if not daily:
            return []
        items = list(daily.get("candles") or [])
        if daily.get("forming") is not None:
            items.append(daily["forming"])
        return [
            {
                "t": float(b["t"]),
                "o": float(b["o"]),
                "h": float(b["h"]),
                "l": float(b["l"]),
                "c": float(b["c"]),
                "v": float(b.get("v") or 0.0),
            }
            for b in items
        ]
    closed = list(series.get("candles") or [])
    return [
        {
            "t": float(b["t"]),
            "o": float(b["o"]),
            "h": float(b["h"]),
            "l": float(b["l"]),
            "c": float(b["c"]),
            "v": float(b.get("v") or 0.0),
        }
        for b in closed
    ]


def _validate_history_bars(
    bars: list[dict[str, Any]], *, start_ms: int, end_ms: int, timeframe: str
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Order, de-duplicate, check OHLC integrity, keep closed bars in range."""
    step = TF_SECONDS.get(timeframe, TF_SECONDS["15m"]) * 1000
    seen: dict[int, dict[str, Any]] = {}
    invalid = 0
    duplicates = 0
    for bar in bars or []:
        try:
            t = int(bar["t"])
            o, h, low, c = float(bar["o"]), float(bar["h"]), float(bar["l"]), float(bar["c"])
            v = float(bar.get("v") or 0.0)
        except (KeyError, TypeError, ValueError):
            invalid += 1
            continue
        if not all(math.isfinite(x) for x in (o, h, low, c, v)) or low <= 0 or h < max(o, c) or low > min(o, c):
            invalid += 1
            continue
        if t in seen:
            duplicates += 1
        seen[t] = {"t": t, "o": round(o, 8), "h": round(h, 8), "l": round(low, 8), "c": round(c, 8), "v": round(v, 8)}
    ordered = [seen[key] for key in sorted(seen)]
    kept: list[dict[str, Any]] = []
    for index, bar in enumerate(ordered):
        bar_end = bucket_end_ms(bar["t"], timeframe) if timeframe != "1mo" else bar["t"] + step
        if bar_end > end_ms + 1000:
            continue
        if bar_end <= start_ms:
            continue
        prev = ordered[index - 1]["t"] if index > 0 else None
        missing_before = 0
        if prev is not None and bar["t"] - prev > step * 1.5:
            missing_before = round((bar["t"] - prev) / step) - 1
        kept.append({**bar, "gap_before": missing_before})
    gaps = sum(int(bar.pop("gap_before", 0)) for bar in kept)
    # first kept bar has no gap_before claim relative to the requested start
    return kept, {
        "invalid": invalid,
        "duplicates": duplicates,
        "gaps": max(0, gaps),
        "sorted": True,
        "closed_only": True,
    }


def _fetch_history(prov: FeedSymbol, timeframe: str, start_ms: int, end_ms: int) -> dict[str, Any]:
    """Fetch + aggregate + validate one provider's history for the range."""
    tf = timeframe if timeframe in INTERVALS else "15m"
    if prov.provider == "biquote":
        rows = _biquote_history_rows(prov.ticker, tf)
        provider_used = "biquote"
        ticker_used = prov.ticker
    else:
        binance_interval, yahoo_interval, _factor = INTERVALS[tf]
        if prov.provider == "binance":
            rows = _binance_history_rows(prov.ticker, binance_interval, start_ms, end_ms)
        else:
            rows = _yahoo_history_rows(prov.ticker, yahoo_interval, start_ms, end_ms)
        provider_used = prov.provider
        ticker_used = prov.ticker
    aggregated = _aggregate(rows, tf) if rows else []
    bars, quality = _validate_history_bars(aggregated, start_ms=start_ms, end_ms=end_ms, timeframe=tf)
    step = TF_SECONDS.get(tf, TF_SECONDS["15m"]) * 1000
    earliest = bars[0]["t"] if bars else None
    latest = bars[-1]["t"] if bars else None
    complete = bool(
        bars
        and earliest is not None
        and earliest <= start_ms + 2 * step
        and latest is not None
        and latest >= end_ms - 2 * step
    )
    return {
        "symbol": prov.id,
        "timeframe": tf,
        "bars": bars,
        "provider": provider_used,
        "provider_symbol": ticker_used,
        "basis": prov.note,
        "source": "history",
        "complete": complete,
        "requested_start": int(start_ms),
        "requested_end": int(end_ms),
        "earliest": earliest,
        "latest": latest,
        "count": len(bars),
        "quality": quality,
        "fetched_at": int(time.time() * 1000),
    }


def history_cache_clear() -> None:
    """Drop cached historical series (tests, or after a provider change)."""
    with _history_lock:
        _history_cache.clear()


def _archive_enabled() -> bool:
    """The local bar archive is on outside the test suite (tests use temp DBs)."""
    if os.environ.get("SPT_ENV") == "test":
        return False
    return bool(getattr(cfg, "history_archive", True))


def history_candles(
    symbol: str,
    timeframe: str,
    start_ms: int,
    end_ms: int,
    *,
    allow_fallback: bool = True,
) -> dict[str, Any]:
    """Real historical OHLCV for [start_ms, end_ms], oldest first, closed only.

    Returns a metadata envelope even on failure (``bars: []`` plus ``error``).
    The deterministic tape is never produced here.
    """
    info = FEED.get(symbol.upper())
    tf = timeframe if timeframe in INTERVALS else "15m"
    start = int(start_ms)
    end = int(end_ms)
    if info is None:
        return {
            "symbol": symbol.upper(),
            "timeframe": tf,
            "bars": [],
            "provider": None,
            "provider_symbol": None,
            "source": "history",
            "complete": False,
            "error": "unknown_symbol",
            "quality": {"invalid": 0, "duplicates": 0, "gaps": 0, "sorted": True, "closed_only": True},
            "requested_start": start,
            "requested_end": end,
            "count": 0,
        }
    if end <= start:
        end = start + TF_SECONDS.get(tf, TF_SECONDS["15m"]) * 1000
    key = (info.id, tf, start // 60_000, end // 60_000)
    now = time.time()
    with _history_lock:
        hit = _history_cache.get(key)
        if hit is not None:
            stored_at, payload = hit
            ttl = HISTORY_CACHE_TTL if payload.get("bars") else _HISTORY_FAIL_TTL
            if now - stored_at <= ttl:
                return payload
    step_ms = TF_SECONDS.get(tf, TF_SECONDS["15m"]) * 1000
    archive: dict[str, Any] = {"bars": [], "count": 0, "earliest": None, "latest": None, "providers": []}
    if _archive_enabled():
        archive = history_archive.read(info.id, tf, start, end)
        if (
            archive["count"]
            and archive["earliest"] is not None
            and archive["latest"] is not None
            and archive["earliest"] <= start + 2 * step_ms
            and archive["latest"] >= end - 2 * step_ms
        ):
            archived_bars, archived_quality = _validate_history_bars(
                [dict(bar) for bar in archive["bars"]], start_ms=start, end_ms=end, timeframe=tf
            )
            if (
                archived_bars
                and archived_bars[0]["t"] <= start + 2 * step_ms
                and archived_bars[-1]["t"] >= end - 2 * step_ms
            ):
                payload = {
                    "symbol": info.id,
                    "timeframe": tf,
                    "bars": archived_bars,
                    "provider": history_archive.ARCHIVE_SOURCE,
                    "provider_symbol": info.id,
                    "basis": "archive",
                    "source": "history",
                    "complete": True,
                    "requested_start": start,
                    "requested_end": end,
                    "earliest": archived_bars[0]["t"],
                    "latest": archived_bars[-1]["t"],
                    "count": len(archived_bars),
                    "quality": archived_quality,
                    "fetched_at": int(now * 1000),
                    "archive_bars": len(archived_bars),
                    "providers": archive["providers"],
                    "note": "served from the local archive of validated provider bars",
                }
                with _history_lock:
                    _history_cache[key] = (now, payload)
                return payload

    candidates = [info]
    if allow_fallback:
        alt = _fallback_info(info)
        if alt is not None:
            candidates.append(alt)
    chosen: dict[str, Any] | None = None
    errors: list[str] = []
    for candidate in candidates:
        try:
            result = _fetch_history(candidate, tf, start, end)
        except Exception as exc:  # provider error: try the labelled fallback, report it
            errors.append(f"{candidate.provider}:{type(exc).__name__}: {exc}"[:160])
            continue
        if not result["bars"]:
            errors.append(f"{candidate.provider}: no bars in range")
            continue
        if chosen is None or (result["complete"] and not chosen.get("complete")):
            chosen = result
        if chosen.get("complete"):
            break
    if chosen is None:
        if archive["bars"]:
            # No fresh provider bar, but the archive already holds validated real
            # history: return it honestly (incomplete for the requested range).
            archived_bars, archived_quality = _validate_history_bars(
                [dict(bar) for bar in archive["bars"]], start_ms=start, end_ms=end, timeframe=tf
            )
            earliest = archived_bars[0]["t"] if archived_bars else None
            latest = archived_bars[-1]["t"] if archived_bars else None
            payload = {
                "symbol": info.id,
                "timeframe": tf,
                "bars": archived_bars,
                "provider": history_archive.ARCHIVE_SOURCE,
                "provider_symbol": info.id,
                "basis": "archive",
                "source": "history",
                "complete": bool(
                    archived_bars
                    and earliest is not None
                    and earliest <= start + 2 * step_ms
                    and latest is not None
                    and latest >= end - 2 * step_ms
                ),
                "error": "; ".join(errors) if errors else "no_history",
                "requested_start": start,
                "requested_end": end,
                "earliest": earliest,
                "latest": latest,
                "count": len(archived_bars),
                "quality": archived_quality,
                "fetched_at": int(now * 1000),
                "archive_bars": len(archived_bars),
                "providers": archive["providers"],
            }
        else:
            payload = {
                "symbol": info.id,
                "timeframe": tf,
                "bars": [],
                "provider": None,
                "provider_symbol": None,
                "basis": None,
                "source": "history",
                "complete": False,
                "error": "; ".join(errors) if errors else "no_history",
                "requested_start": start,
                "requested_end": end,
                "earliest": None,
                "latest": None,
                "count": 0,
                "quality": {"invalid": 0, "duplicates": 0, "gaps": 0, "sorted": True, "closed_only": True},
                "fetched_at": int(now * 1000),
            }
    else:
        payload = dict(chosen)
        fetched_bars = list(chosen.get("bars") or [])
        if _archive_enabled() and fetched_bars:
            history_archive.upsert(
                info.id,
                tf,
                fetched_bars,
                provider=chosen.get("provider"),
                provider_symbol=chosen.get("provider_symbol"),
                basis=chosen.get("basis"),
                fetched_at=int(now * 1000),
            )
            archive_times = {int(bar["t"]) for bar in archive["bars"]}
            merged_map: dict[int, dict[str, Any]] = {
                int(bar["t"]): dict(bar) for bar in archive["bars"]
            }
            for bar in fetched_bars:
                merged_map[int(bar["t"])] = dict(bar)
            merged = [merged_map[key] for key in sorted(merged_map)]
            merged_bars, merged_quality = _validate_history_bars(
                merged, start_ms=start, end_ms=end, timeframe=tf
            )
            earliest = merged_bars[0]["t"] if merged_bars else None
            latest = merged_bars[-1]["t"] if merged_bars else None
            payload.update(
                {
                    "bars": merged_bars,
                    "count": len(merged_bars),
                    "earliest": earliest,
                    "latest": latest,
                    "complete": bool(
                        merged_bars
                        and earliest is not None
                        and earliest <= start + 2 * step_ms
                        and latest is not None
                        and latest >= end - 2 * step_ms
                    ),
                    "quality": merged_quality,
                    "archive_bars": sum(1 for bar in merged_bars if int(bar["t"]) in archive_times),
                    "providers": sorted(
                        {prov for prov in (*archive["providers"], chosen.get("provider")) if prov}
                    ),
                    "source": "history",
                }
            )
        if errors:
            payload["attempt_errors"] = errors
    with _history_lock:
        _history_cache[key] = (now, payload)
        if len(_history_cache) > HISTORY_CACHE_MAX:
            overflow = max(1, len(_history_cache) - HISTORY_CACHE_MAX)
            oldest = sorted(_history_cache.items(), key=lambda item: item[1][0])[:overflow]
            for old_key, _ in oldest:
                _history_cache.pop(old_key, None)
    return payload


def _biquote_quote(info: FeedSymbol) -> dict[str, Any] | None:
    """Live Biquote tick in feed shape, or None when the adapter has nothing."""
    try:
        payload = biquote.quote(info.ticker)
    except Exception:
        return None
    return _decorate_quote(payload, info) if payload else None


def _biquote_chart(info: FeedSymbol, timeframe: str, count: int) -> dict[str, Any] | None:
    """Biquote bars for one timeframe, including the live forming bar.

    The documented API covers 1m…1d; weekly/monthly views are aggregated from the
    real daily bars with the same UTC bucketing every other provider uses.
    """
    try:
        if timeframe in biquote.TIMEFRAMES:
            series = biquote.bars(timeframe, max(count, 60), symbol=info.ticker)
            if series is None:
                return None
            closed = series["candles"]
            forming = series["forming"]
            status = series["data_status"]
            received_at = series["received_at"]
            provider_ts = series["provider_ts"]
            market_state = series.get("market_state")
        else:
            daily = biquote.bars("1d", biquote.HISTORY_LIMIT["1d"], symbol=info.ticker)
            if daily is None:
                return None
            rows = [
                {
                    "t": float(bar["t"]),
                    "o": float(bar["o"]),
                    "h": float(bar["h"]),
                    "l": float(bar["l"]),
                    "c": float(bar["c"]),
                    "v": float(bar.get("v", 0.0)),
                }
                for bar in daily["candles"]
            ]
            if daily["forming"] is not None:
                live_bar = daily["forming"]
                rows.append(
                    {
                        "t": float(live_bar["t"]),
                        "o": float(live_bar["o"]),
                        "h": float(live_bar["h"]),
                        "l": float(live_bar["l"]),
                        "c": float(live_bar["c"]),
                        "v": float(live_bar.get("v", 0.0)),
                    }
                )
            now_ms = int(time.time() * 1000)
            closed, forming = _normalise(info.id, timeframe, "biquote", rows, now_ms)
            status = daily["data_status"]
            received_at = daily["received_at"]
            provider_ts = daily["provider_ts"]
            market_state = daily.get("market_state")
    except Exception as exc:  # adapter problem, not a market move
        _on_failure(f"biquote:{info.id}", info.id, exc)
        return None
    if not closed and forming is None:
        return None
    now_ms = int(time.time() * 1000)
    newest = forming or (closed[-1] if closed else None)
    return {
        "candles": closed[-count:],
        "forming": forming,
        "provider": "biquote",
        "provider_symbol": info.ticker,
        "received_at": received_at,
        "provider_ts": provider_ts or (int(newest["t"]) if newest else None),
        "age_ms": max(0, now_ms - int(received_at)),
        "data_status": status,
        "cache_age_ms": 0,
        "market_state": market_state,
    }


def refresh_quote(symbol: str, prov: FeedSymbol | None = None) -> dict[str, Any] | None:
    """Fetch one quote from the provider, bypassing the read TTL.

    This is what the warm loop and stale-while-revalidate call. Concurrent calls
    for the same symbol collapse: the loser returns the last known good value.
    ``prov`` forces a specific (fallback) provider for this one call.
    """
    info = FEED.get(symbol.upper())
    if info is None:
        return None
    target = prov or info
    if target.provider == "biquote":
        live = _biquote_quote(info)
        if live is not None:
            with _lock:
                _quotes[info.id] = live
            _on_success(f"quote:{info.id}", info.id)
            return live
        alt = _fallback_info(info)
        if alt is None:
            _on_failure(f"quote:{info.id}", info.id, RuntimeError("biquote unavailable"))
            return None
        target = alt
    key = f"quote:{info.id}"
    if _next_attempt_at(key) > time.time():
        return _quotes.get(info.id)

    lock = _flight(key)
    if lock is None:
        return _quotes.get(info.id)
    now = time.time()
    try:
        row = _binance_quote_row(target.ticker) if target.provider == "binance" else _yahoo_quote_row(target.ticker)
        payload = {
            **row,
            "symbol": info.id,
            "provider": target.provider,
            "ticker": target.ticker,
            "note": target.note,
            "fetched_at": int(now * 1000),
            "received_at": int(now * 1000),
            # `ts` is the provider event time, kept for every existing consumer;
            # `provider_ts` is the same number under the explicit new name.
            "ts": int(row["provider_ts"]),
            "provider_age_ms": max(0, int(now * 1000) - int(row["provider_ts"])),
            "data_status": "LIVE",
        }
        payload["data_status"] = _data_status(target, payload, int(now * 1000))
        with _lock:
            _quotes[info.id] = payload
        _on_success(key, info.id)
        return payload
    except Exception as exc:  # provider refused, timed out, malformed
        _on_failure(key, info.id, exc)
        return _quotes.get(info.id)
    finally:
        _release(lock)


def refresh_candles(symbol: str, timeframe: str, prov: FeedSymbol | None = None) -> dict[str, Any] | None:
    """Fetch one series from the provider, bypassing the read TTL."""
    info = FEED.get(symbol.upper())
    if info is None:
        return None
    tf = timeframe if timeframe in INTERVALS else "15m"
    target = prov or info
    if target.provider == "biquote":
        chart = _biquote_chart(info, tf, HISTORY)
        if chart is not None:
            entry = {
                "at": time.time(),
                "closed": chart["candles"],
                "forming": chart["forming"],
                "provider": "biquote",
                "provider_symbol": info.ticker,
                "received_at": chart["received_at"],
                "data_status": chart["data_status"],
                "count": len(chart["candles"]),
            }
            with _lock:
                _candles[(info.id, tf)] = entry
            _on_success(f"candles:{info.id}:{tf}", info.id)
            return entry
        alt = _fallback_info(info)
        if alt is None:
            return _candles.get((info.id, tf))
        target = alt
    key = f"candles:{info.id}:{tf}"
    if _next_attempt_at(key) > time.time():
        return _candles.get((info.id, tf))

    lock = _flight(key)
    if lock is None:
        return _candles.get((info.id, tf))
    now = time.time()
    now_ms = int(now * 1000)
    try:
        binance_interval, yahoo_interval, _factor = INTERVALS[tf]
        rows = (
            _binance_rows(target.ticker, binance_interval)
            if target.provider == "binance"
            else _yahoo_rows(target.ticker, yahoo_interval)
        )
        if target.provider != "binance" and len(rows) < 40 and yahoo_interval in ("60m", "1d"):
            # Yahoo refuses 60m windows often enough that a chart switch would
            # otherwise dead-end. Same provider, finer interval, folded up here.
            finer = "30m" if yahoo_interval == "60m" else "60m"
            retry = _yahoo_rows(target.ticker, finer)
            if len(retry) > len(rows):
                rows = _aggregate(retry, tf)
        closed, forming = _normalise(info.id, tf, target.provider, rows, now_ms)
        if len(closed) < 20:
            raise ValueError(f"only {len(closed)} closed bars returned for {tf}")
        entry = {
            "at": now,
            "closed": closed,
            "forming": forming,
            "provider": target.provider,
            "provider_symbol": target.ticker,
            "received_at": now_ms,
            "data_status": "LIVE",
            "count": len(closed),
        }
        with _lock:
            _candles[(info.id, tf)] = entry
        _on_success(key, info.id)
        return entry
    except Exception as exc:
        _on_failure(key, info.id, exc)
        older = _candles.get((info.id, tf))
        if older is not None:
            older = {**older, "data_status": "STALE"}
        return older
    finally:
        _release(lock)


# ----------------------------------------------------------------- public API
def quote(symbol: str) -> dict[str, Any] | None:
    """Last price plus the session change, served from cache when possible.

    Symbols whose primary provider is Biquote are answered from the live tick
    snapshot with no HTTP at all. If that snapshot is missing the labelled
    fallback provider answers instead — never a silent substitution.
    """
    info = FEED.get(symbol.upper())
    if info is None:
        return None
    if info.provider == "biquote":
        live = _biquote_quote(info)
        if live is not None:
            return live
        alt = _fallback_info(info)
        if alt is None:
            return None
        return _cached_quote(alt)
    return _cached_quote(info)


def _cached_quote(info: FeedSymbol) -> dict[str, Any] | None:
    cached = _quotes.get(info.id)
    age = time.time() - (cached["fetched_at"] / 1000) if cached else None

    if cached is not None and age is not None and age < QUOTE_TTL:
        return _decorate_quote(cached, info)
    if cached is not None and age is not None and age < STALE_MAX:
        # stale-while-revalidate: answer now, refresh behind the request
        refresh_in_background("quote", info.id)
        return _decorate_quote(cached, info)
    fresh = refresh_quote(info.id, prov=info)
    return _decorate_quote(fresh, info) if fresh else None


def _decorate_quote(payload: dict[str, Any] | None, info: FeedSymbol) -> dict[str, Any] | None:
    if payload is None:
        return None
    now_ms = int(time.time() * 1000)
    cache_age_ms = max(0, now_ms - int(payload.get("fetched_at") or now_ms))
    status = _data_status(info, payload, now_ms)
    # A provider that measures its own freshness wins over the generic heuristic.
    measured = payload.get("data_status")
    if measured in {"LIVE", "DELAYED", "STALE", "OFFLINE"} and payload.get("provider") == "biquote":
        status = measured
    if cache_age_ms > STALE_MAX * 1000:
        status = "STALE"
    return {
        **payload,
        "digits": None,  # filled by market.py, which owns the display metadata
        "cache_age_ms": cache_age_ms,
        "provider_age_ms": max(0, now_ms - int(payload.get("provider_ts") or now_ms)),
        "data_status": status,
    }


def cached_candles(symbol: str, timeframe: str, count: int = HISTORY) -> list[dict[str, Any]] | None:
    """Closed bars from the in-memory cache only. **Never** calls a provider.

    Used on hot paths (signal publication) and in tests, where a network round
    trip would be both slow and non-deterministic. Returns ``None`` when the feed
    has not been read yet, which callers must treat as "unknown", never as an
    empty market.
    """
    info = FEED.get(symbol.upper())
    if info is None:
        return None
    tf = timeframe if timeframe in INTERVALS else "15m"
    entry = _candles.get((info.id, tf))
    if not entry or not entry.get("closed"):
        return None
    closed = entry["closed"]
    return closed[-count:] if count else closed


def candles(symbol: str, timeframe: str, count: int = HISTORY) -> list[dict[str, Any]] | None:
    """Closed bars only, oldest first — the series every engine is allowed to use."""
    entry = chart_bars(symbol, timeframe, count)
    if entry is None:
        return None
    return entry["candles"]


def chart_bars(symbol: str, timeframe: str, count: int = HISTORY) -> dict[str, Any] | None:
    """Closed bars plus the forming bar and the freshness header, for the chart.

    Biquote symbols are served from the adapter's live book so the forming bar
    moves with the tick stream; the labelled fallback is used only when the
    adapter has nothing at all.
    """
    info = FEED.get(symbol.upper())
    if info is None:
        return None
    tf = timeframe if timeframe in INTERVALS else "15m"
    if info.provider == "biquote":
        live = _biquote_chart(info, tf, count)
        if live is not None:
            return live
        alt = _fallback_info(info)
        if alt is None:
            return None
        return _cached_chart(alt, tf, count)
    return _cached_chart(info, tf, count)


def _cached_chart(info: FeedSymbol, tf: str, count: int) -> dict[str, Any] | None:
    cached = _candles.get((info.id, tf))
    age = time.time() - cached["at"] if cached else None

    if cached is None or (age is not None and age >= STALE_MAX):
        cached = refresh_candles(info.id, tf, prov=info) or cached
    elif age is not None and age >= CANDLE_TTL:
        refresh_in_background("candles", f"{info.id}|{tf}")

    if cached is None:
        return None

    now_ms = int(time.time() * 1000)
    closed = cached["closed"][-count:]
    forming = cached["forming"]
    status = _candle_status(info, cached, now_ms)
    newest = forming or (closed[-1] if closed else None)
    # A bar that sits several of its own buckets behind the clock is a delayed
    # feed, whatever the fetch time says. This is what keeps a licensed/delayed
    # source from being labelled LIVE just because we asked for it recently.
    if newest is not None:
        span = TF_SECONDS.get(tf, 900) * 1000
        lag_ms = now_ms - (int(newest["t"]) + span)
        if lag_ms > span * 3:
            status = "STALE" if lag_ms > max(10 * span, 900_000) else "DELAYED"
    return {
        "candles": closed,
        "forming": forming,
        "provider": cached["provider"],
        "provider_symbol": cached["provider_symbol"],
        "received_at": cached["received_at"],
        "provider_ts": int(newest["t"]) if newest else None,
        "age_ms": max(0, now_ms - int(cached["received_at"])),
        "data_status": status,
        "cache_age_ms": int(age * 1000) if age is not None else 0,
    }


def refresh_in_background(kind: str, key: str) -> None:
    """Kick one refresh for a key, never twice at the same time."""
    token = f"{kind}:{key}"
    with _lock:
        if token in _inflight:
            return
        _inflight.add(token)

    def run() -> None:
        try:
            if kind == "quote":
                refresh_quote(key)
            else:
                symbol, _, timeframe = key.partition("|")
                refresh_candles(symbol, timeframe)
        except Exception:
            pass
        finally:
            with _lock:
                _inflight.discard(token)

    _pool.submit(run)


_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="feed")
_warmer: threading.Thread | None = None
_warm_stop = threading.Event()

WARM_SYMBOLS = tuple(FEED.keys())
WARM_TIMEFRAMES = ("1m", "5m", "15m", "30m", "1h", "4h", "1d")
#: series warmed per cycle, taken round-robin so a full sweep is quick without
#: hammering a provider with 60+ calls in one burst
WARM_BUDGET = 8
_warm_cursor = 0


def _warm_quotes() -> None:
    """Refresh every symbol once per cycle.

    Three workers, not seven: enough to keep the 2 s cadence when Yahoo is slow,
    few enough that we never look like an attacker to the provider. Each worker
    still goes through the per-symbol single-flight lock.
    """
    list(_pool.map(refresh_quote, WARM_SYMBOLS))


def _warm_candles() -> None:
    """Keep every symbol x timeframe a trader can open already hot.

    The whole matrix is swept round-robin, a few series per cycle: opening any
    chart then costs a dictionary read instead of a cold provider round trip,
    and no single cycle looks like a burst to Yahoo.
    """
    global _warm_cursor
    combos = [(symbol, timeframe) for symbol in WARM_SYMBOLS for timeframe in WARM_TIMEFRAMES]
    if not combos:
        return
    for offset in range(min(WARM_BUDGET, len(combos))):
        symbol, timeframe = combos[(_warm_cursor + offset) % len(combos)]
        with contextlib.suppress(Exception):
            refresh_candles(symbol, timeframe)
    _warm_cursor = (_warm_cursor + WARM_BUDGET) % len(combos)


def _warmer_loop() -> None:
    last_quotes = last_candles = 0.0
    while not _warm_stop.is_set():
        now = time.time()
        try:
            if now - last_quotes >= QUOTE_REFRESH:
                last_quotes = now
                _warm_quotes()
            if now - last_candles >= CANDLE_REFRESH:
                last_candles = now
                _warm_candles()
        except Exception:
            pass
        _warm_stop.wait(0.2)


def start_warmer() -> None:
    global _warmer
    if _warmer and _warmer.is_alive():
        return
    _warm_stop.clear()
    _warmer = threading.Thread(target=_warmer_loop, name="feed-warmer", daemon=True)
    _warmer.start()


def stop_warmer() -> None:
    _warm_stop.set()


def quotes() -> list[dict[str, Any]]:
    """Every symbol's quote from cache, refreshing only what is cold.

    There is no thread-pool fan-out any more: the warmer keeps the cache hot, so
    a browser request is a dictionary read. A cold symbol is fetched inline once.
    """
    out: list[dict[str, Any]] = []
    for info in FEED.values():
        data = quote(info.id)
        if data:
            out.append(data)
    return out


def series(symbol: str, timeframe: str, count: int = HISTORY) -> tuple[list[dict[str, Any]], dict[str, Any]] | None:
    bars = candles(symbol, timeframe, count)
    if not bars:
        return None
    return bars, quote(symbol) or {}


def status() -> dict[str, Any]:
    payload = _status.as_dict()
    try:
        payload["biquote"] = biquote.snapshot()
    except Exception:
        payload["biquote"] = None
    payload["symbols"] = {
        sym: {
            "provider": info.provider,
            "ticker": info.ticker,
            "note": info.note,
            "source_max_age_ms": info.source_max_age_ms,
        }
        for sym, info in FEED.items()
    }
    return payload


def diagnostics() -> dict[str, Any]:
    """Freshness and cache state for every symbol — used by /markets/diagnostics."""
    now_ms = int(time.time() * 1000)
    rows: dict[str, Any] = {}
    for symbol, info in FEED.items():
        cached = _quotes.get(info.id)
        bars = {tf: entry for (sym, tf), entry in _candles.items() if sym == info.id}
        rows[symbol] = {
            "provider": info.provider,
            "provider_symbol": info.ticker,
            "quote": None
            if cached is None
            else {
                "data_status": _data_status(info, cached, now_ms),
                "provider_age_ms": max(0, now_ms - int(cached.get("provider_ts") or now_ms)),
                "cache_age_ms": max(0, now_ms - int(cached.get("fetched_at") or now_ms)),
                "price": cached.get("price"),
            },
            "candles": {
                tf: {
                    "closed": entry["count"],
                    "forming": entry["forming"] is not None,
                    "data_status": _candle_status(info, entry, now_ms),
                    "cache_age_ms": max(0, now_ms - int(entry["at"] * 1000)),
                    "received_at": entry["received_at"],
                }
                for tf, entry in bars.items()
            },
            "breaker": {
                "open": _next_attempt_at(f"quote:{info.id}") > time.time(),
                "next_attempt_in_ms": max(0, int(_next_attempt_at(f"quote:{info.id}") * 1000 - now_ms)),
            },
        }
    return {
        "server_time": now_ms,
        "feed": _status.as_dict(),
        "refresh": {
            "quote_target_s": QUOTE_REFRESH,
            "candle_target_s": CANDLE_REFRESH,
            "quote_ttl_s": QUOTE_TTL,
            "candle_ttl_s": CANDLE_TTL,
            "stale_max_s": STALE_MAX,
        },
        "cache": {
            "quotes": len(_quotes),
            "candle_series": len(_candles),
        },
        "symbols": rows,
    }
