"""Market data — real prices first, deterministic tape as an offline fallback.

`app.services.feed` supplies live quotes and OHLC candles from public, key-free
sources (Binance market-data mirror + Yahoo Finance). Every desk feature
(analysis cards, indicators, grading, plans) reads quotes and candles through
this module, so when the feed is reachable the whole desk is trading real data.

The deterministic generator below is kept as an **explicit fallback**: a build
with no network, and historical replay windows (`end_ts` in the past, used by
grading and backtests) still get a stable series. `source()` reports which one
answered, and the UI surfaces it instead of pretending.
"""

from __future__ import annotations

import hashlib
import math
import os
from dataclasses import dataclass
from datetime import UTC, datetime

from app.core.config import settings as cfg
from app.core.timeutil import TZ
from app.services import feed

# A quote this close to "now" is asked of the live feed; anything older is a
# historical replay and uses the deterministic tape.
LIVE_WINDOW_MS = 120_000


@dataclass(frozen=True)
class SymbolInfo:
    id: str
    label: str
    base: float
    digits: int
    pip: float
    session: str
    contract_size: float  # units per lot, used by the sizing helper


SYMBOLS: dict[str, SymbolInfo] = {
    "XAUUSD": SymbolInfo("XAUUSD", "Gold", 4150.50, 2, 0.10, "London", 100.0),
    "BTCUSDT": SymbolInfo("BTCUSDT", "Bitcoin", 85030.00, 2, 1.0, "24/7", 1.0),
    "ETHUSDT": SymbolInfo("ETHUSDT", "Ethereum", 1466.22, 2, 0.10, "24/7", 1.0),
    "EURUSD": SymbolInfo("EURUSD", "Euro", 1.08221, 5, 0.0001, "London", 100_000.0),
    "GBPUSD": SymbolInfo("GBPUSD", "Sterling", 1.29867, 5, 0.0001, "New York", 100_000.0),
    "NAS100": SymbolInfo("NAS100", "Nasdaq 100", 21460.5, 1, 1.0, "New York", 1.0),
    "USO": SymbolInfo("USO", "US Crude", 71.42, 2, 0.01, "New York", 1000.0),
}

#: A resting limit gets at least this many timeframe bars to be touched.
#: A fixed 90-minute window meant a 4h limit only saw the remainder of its
#: publication bar and never the next 4h candle, so it almost never filled.
PLAN_TTL_BARS = 6

TIMEFRAMES = ("1m", "5m", "15m", "30m", "1h", "4h", "1d", "1w", "1mo")
TIMEFRAME_MINUTES = {
    "1m": 1,
    "5m": 5,
    "15m": 15,
    "30m": 30,
    "1h": 60,
    "4h": 240,
    "1d": 1440,
    "1w": 10080,
    "1mo": 43200,
}


def plan_ttl_ms(timeframe: str, base_minutes: int = 90) -> int:
    """How long a plan/limit stays live: at least 6 bars and the base TTL.

    15m: 90m (base), 30m: 3h, 1h: 6h, 4h: 24h, 1d: 6d. The same value is used by
    the card expiry and the grader's limit-fill deadline so the UI and the track
    record agree on when a waiting order is over.
    """
    step_ms = TIMEFRAME_MINUTES.get(timeframe, 15) * 60_000
    return max(int(base_minutes) * 60_000, PLAN_TTL_BARS * step_ms)


def _unit(*parts: object) -> float:
    """Deterministic value in [0, 1) from arbitrary parts."""
    digest = hashlib.sha256("|".join(str(p) for p in parts).encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


#: Common spellings that map onto a desk symbol. USOIL is the name the UI uses
#: for WTI crude (USO), GOLD/BTC/ETH are common shorthand.
SYMBOL_ALIASES: dict[str, str] = {
    "GOLD": "XAUUSD",
    "XAU": "XAUUSD",
    "BTC": "BTCUSDT",
    "BTCUSD": "BTCUSDT",
    "ETH": "ETHUSDT",
    "ETHUSD": "ETHUSDT",
    "EUR": "EURUSD",
    "GBP": "GBPUSD",
    "US100": "NAS100",
    "NASDAQ": "NAS100",
    "USOIL": "USO",
    "WTI": "USO",
    "CL": "USO",
    "CRUDE": "USO",
}


def canonical_symbol(symbol: str) -> str:
    upper = str(symbol or "").strip().upper().replace("/", "")
    return SYMBOL_ALIASES.get(upper, upper)


def symbol_info(symbol: str) -> SymbolInfo:
    return SYMBOLS.get(canonical_symbol(symbol), SYMBOLS["XAUUSD"])


def now_ms() -> int:
    return int(datetime.now(tz=UTC).timestamp() * 1000)


def spread(symbol: str, at_ms: int | None = None) -> float | None:
    """Current bid/ask spread in price units, or None when the feed has none.

    Never invented: a provider that does not publish bid/ask returns None and the
    risk validator reports the input as missing instead of guessing a number.
    """
    if at_ms is not None and at_ms < now_ms() - LIVE_WINDOW_MS:
        return None
    live = feed.quote(symbol)
    if not live:
        return None
    raw = live.get("spread")
    if isinstance(raw, (int, float)) and float(raw) >= 0:
        return float(raw)
    bid, ask = live.get("bid"), live.get("ask")
    if isinstance(bid, (int, float)) and isinstance(ask, (int, float)) and ask >= bid:
        return float(ask) - float(bid)
    return None


def quote(symbol: str, at_ms: int | None = None) -> float:
    """Live price when the feed has one, else the deterministic tape.

    `at_ms=None` means "right now" and always prefers the live feed. An explicit
    timestamp inside the live window does too; an older one is a replay and is
    answered by the deterministic function so past cards never move under you.
    """
    # A timestamp at or ahead of now (the close of the candle that is forming)
    # is also "now": engines pass candle_ts + step - 1, which is in the future.
    if at_ms is None or at_ms >= now_ms() - LIVE_WINDOW_MS:
        live = feed.quote(symbol)
        if live:
            return float(live["price"])
    return _tape_quote(symbol, at_ms if at_ms is not None else now_ms())


# The synthetic series is anchored to the first live price the desk saw for each
# symbol, so replay data and live data live in the same price universe. Without
# this, a stop computed from live bars would be compared against a tape drawn
# around a different base — the classic way a "backtest" silently lies.
_ANCHOR: dict[str, float] = {}


def tape_anchor(symbol: str) -> float:
    """Price the deterministic series is drawn around: the live price, once."""
    key = symbol.upper()
    if key not in _ANCHOR:
        info = symbol_info(key)
        live = feed.quote(info.id)
        _ANCHOR[key] = float(live["price"]) if live else info.base
    return _ANCHOR[key]


def _tape_quote(symbol: str, at_ms: int) -> float:
    """Deterministic fallback price. Same input, same number, forever."""
    info = symbol_info(symbol)
    t = at_ms / 1000.0
    seed = _unit(symbol, "phase") * math.tau
    slow = math.sin(t / 7_776_000 * math.tau + seed * 0.7) * 0.022
    daily = math.sin(t / 86_400 * math.tau + seed) * 0.012
    fourh = math.sin(t / 14_400 * math.tau + seed * 1.7) * 0.004
    hourly = math.sin(t / 3_600 * math.tau + seed * 2.3) * 0.0012
    value = tape_anchor(symbol) * (1 + slow + daily + fourh + hourly)
    return round(value, info.digits + 2)


def candle_close(symbol: str, timeframe: str, candle_ts: int) -> float:
    minutes = TIMEFRAME_MINUTES.get(timeframe, 15)
    return quote(symbol, candle_ts + minutes * 60_000 - 1)


def live_quotes() -> list[dict]:
    """Every symbol the feed can answer for, with its session change."""
    out = []
    for symbol, info in SYMBOLS.items():
        data = feed.quote(symbol)
        if data:
            # `symbol` is the key every consumer groups by; a provider adapter that
            # omits it must not be able to break the watchlist map.
            out.append({**data, "symbol": info.id, "digits": info.digits, "label": info.label})
    return out


def source(symbol: str) -> dict:
    """Where the price for this symbol comes from right now, and how fresh it is."""
    data = feed.quote(symbol)
    info = symbol_info(symbol)
    if data:
        return {
            "symbol": symbol,
            "live": True,
            "provider": data["provider"],
            "ticker": data["ticker"],
            "note": data["note"],
            "price": data["price"],
            "change_pct": data["change_pct"],
            "digits": info.digits,
            "data_status": data.get("data_status", "LIVE"),
            "provider_age_ms": data.get("provider_age_ms"),
            "cache_age_ms": data.get("cache_age_ms"),
            "received_at": data.get("fetched_at"),
        }
    return {"symbol": symbol, "live": False, "provider": "desk tape", "price": quote(symbol), "digits": info.digits}


def feed_status() -> dict:
    return feed.status()


def tape_allowed(allow_tape: bool | None = None) -> bool:
    """Whether the synthetic tape may answer a historical request.

    Production (dev/prod) never serves the tape on a candle request: missing
    history is reported as missing, never invented. Unit tests keep the old
    deterministic fixture unless they pass ``allow_tape=False`` explicitly.
    """
    if allow_tape is not None:
        return bool(allow_tape)
    return str(cfg.env) == "test" and bool(getattr(cfg, "test_tape", True))


def _round_bars(bars: list[dict], symbol: str, count: int) -> list[dict]:
    step = symbol_info(symbol).digits + 2
    return [
        {
            "t": int(bar["t"]),
            "o": round(float(bar["o"]), step),
            "h": round(float(bar["h"]), step),
            "l": round(float(bar["l"]), step),
            "c": round(float(bar["c"]), step),
            **({"v": round(float(bar.get("v") or 0.0), 4)} if bar.get("v") is not None else {}),
        }
        for bar in bars[-count:]
    ]


def history(
    symbol: str,
    timeframe: str,
    count: int,
    end_ts: int | None = None,
    *,
    allow_fallback: bool = True,
) -> dict:
    """Real historical closed OHLCV plus its quality/source metadata.

    Always asks the provider (never the tape). Returns ``bars: []`` with
    ``complete: False`` when the provider cannot supply the window.
    """
    info = symbol_info(symbol)
    tf = timeframe if timeframe in TIMEFRAMES else "15m"
    minutes = TIMEFRAME_MINUTES.get(tf, 15)
    step = minutes * 60_000
    end = int(end_ts) if end_ts is not None else now_ms()
    # Ask one extra bar on each side so the last closed bucket is complete.
    start = end - (max(1, int(count)) + 1) * step
    meta = feed.history_candles(info.id, tf, start, end, allow_fallback=allow_fallback)
    bars = _round_bars(meta.get("bars") or [], info.id, int(count))
    return {
        **meta,
        "bars": bars,
        "count": len(bars),
        "symbol": info.id,
        "timeframe": tf,
    }


def _merge_live_with_history(symbol: str, timeframe: str, live: list[dict], count: int) -> list[dict]:
    """Fill a short live window with older real bars from history/archive.

    A provider's live cache can hold fewer bars than the caller asked for (Biquote
    publishes ~190 15m bars). Returning only those silently shortened every engine
    and backtest window; this merges earlier real bars from the ranged history /
    local archive, keeping the live bars on overlapping timestamps.
    """
    if not live:
        return []
    first_t = min(int(bar["t"]) for bar in live)
    meta = history(symbol, timeframe, max(count, 60), first_t)
    older = [dict(bar) for bar in (meta.get("bars") or []) if int(bar["t"]) < first_t]
    if not older:
        return []
    merged: dict[int, dict] = {int(bar["t"]): dict(bar) for bar in older}
    for bar in live:
        merged[int(bar["t"])] = dict(bar)
    return [merged[key] for key in sorted(merged)][-max(1, count) :]


def candles(
    symbol: str,
    timeframe: str,
    count: int,
    end_ts: int | None = None,
    *,
    allow_tape: bool | None = None,
) -> list[dict]:
    """Closed candles, oldest first.

    No `end_ts` (or one inside the live window) asks the live feed cache. A
    historical `end_ts` (grading a past signal, running a backtest) is answered
    by **real provider history** (`feed.history_candles`). If the provider
    cannot supply it the list is empty unless ``allow_tape`` is true (an
    explicit test/demo fixture); the synthetic tape never silently substitutes
    for missing market history.
    """
    info = symbol_info(symbol)
    tf = timeframe if timeframe in TIMEFRAMES else "15m"
    if end_ts is None or abs(end_ts - now_ms()) <= LIVE_WINDOW_MS:
        live = feed.candles(info.id, tf, max(count, 60))
        if live:
            if len(live) >= count or tape_allowed(allow_tape) or os.environ.get("SPT_ENV") == "test":
                if len(live) >= min(count, 20):
                    return _round_bars(live, info.id, count)
            else:
                # Short live cache: fill older bars from real history / the archive so
                # a 260-bar engine or 500-bar backtest is not silently truncated.
                merged = _merge_live_with_history(symbol, tf, live, count)
                if merged:
                    return _round_bars(merged, info.id, count)
            if len(live) >= min(count, 20):
                return _round_bars(live, info.id, count)
    if tape_allowed(allow_tape):
        return _tape_candles(info.id, tf, count, end_ts)
    meta = history(symbol, tf, count, end_ts, allow_fallback=True)
    return list(meta.get("bars") or [])


def tape_candles(symbol: str, timeframe: str, count: int, end_ts: int | None = None) -> list[dict]:
    """The deterministic demo/test series, only ever called explicitly."""
    info = symbol_info(symbol)
    return _tape_candles(info.id, timeframe, count, end_ts)


def _round_bar(bar: dict, digits: int) -> dict:
    step = digits + 2
    return {
        **bar,
        "o": round(float(bar["o"]), step),
        "h": round(float(bar["h"]), step),
        "l": round(float(bar["l"]), step),
        "c": round(float(bar["c"]), step),
        "v": round(float(bar.get("v") or 0.0), 4),
    }


def chart(symbol: str, timeframe: str, count: int = 300) -> dict | None:
    """Closed bars + the forming bar + the freshness header, for the chart.

    Engines keep using `candles()`, which returns closed bars only; this is the
    display contract and it never pretends the forming bar is closed.
    """
    info = symbol_info(symbol)
    data = feed.chart_bars(info.id, timeframe, count)
    if not data:
        return None
    return {
        "candles": [_round_bar(bar, info.digits) for bar in data["candles"]],
        "forming": _round_bar(data["forming"], info.digits) if data["forming"] else None,
        "provider": data["provider"],
        "provider_symbol": data["provider_symbol"],
        "received_at": data["received_at"],
        "provider_ts": data["provider_ts"],
        "age_ms": data["age_ms"],
        "cache_age_ms": data["cache_age_ms"],
        "data_status": data["data_status"],
    }


def diagnostics() -> dict:
    return feed.diagnostics()


def _tape_candles(symbol: str, timeframe: str, count: int, end_ts: int | None = None) -> list[dict]:
    minutes = TIMEFRAME_MINUTES.get(timeframe, 15)
    step = minutes * 60_000
    end = end_ts if end_ts is not None else now_ms()
    start = end - count * step
    out: list[dict] = []
    for i in range(count):
        ts = start + i * step
        close = _tape_quote(symbol, ts + step - 1)
        open_ = _tape_quote(symbol, ts)
        wick = abs(close - open_) + symbol_info(symbol).base * 0.0004
        high = round(max(open_, close) + wick * 0.6, symbol_info(symbol).digits)
        low = round(min(open_, close) - wick * 0.6, symbol_info(symbol).digits)
        out.append({"t": ts, "o": open_, "h": high, "l": low, "c": close})
    return out


def high_low_between(symbol: str, timeframe: str, start_ms: int, end_ms: int) -> tuple[float, float]:
    """High and low over a window, sampled on the timeframe's bars."""
    minutes = TIMEFRAME_MINUTES.get(timeframe, 15)
    step = minutes * 60_000
    # A recent window can be answered with real bars; older ones use the tape.
    if abs(end_ms - now_ms()) <= LIVE_WINDOW_MS:
        span = max(2, min(400, int((end_ms - start_ms) / step) + 2))
        bars = candles(symbol, timeframe, span)
        if bars:
            window = [b for b in bars if start_ms <= b["t"] <= end_ms]
            if window:
                return max(b["h"] for b in window), min(b["l"] for b in window)
    ts = start_ms - (start_ms % step)
    hi = -math.inf
    lo = math.inf
    guard = 0
    while ts < end_ms and guard < 20_000:
        ts += step
        guard += 1
        bar = _tape_candles(symbol, timeframe, 1, end_ts=ts + step)
        if not bar:
            continue
        hi = max(hi, bar[0]["h"])
        lo = min(lo, bar[0]["l"])
    if hi == -math.inf:
        price = quote(symbol, end_ms)
        return price, price
    return hi, lo


def session_now(at_ms: int) -> str:
    hour = datetime.fromtimestamp(at_ms / 1000, tz=TZ).hour
    if 13 <= hour < 18:
        return "London / New York overlap"
    if 8 <= hour < 13:
        return "London"
    if 18 <= hour < 22:
        return "New York"
    return "Quiet hours"


def digits(symbol: str) -> int:
    return symbol_info(symbol).digits


def pretty(value: float | None, digits: int | None = None) -> str:
    """Price with thousands separators and the instrument's own decimals."""
    if value is None:
        return "—"
    d = symbol_info("XAUUSD").digits if digits is None else digits
    return f"{value:,.{d}f}"
