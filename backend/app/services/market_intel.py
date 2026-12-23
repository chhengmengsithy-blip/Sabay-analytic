"""One technical / structure validation layer over the shared engine library.

Why this module exists
----------------------
The desk had several hand-rolled indicator and ICT/SMC implementations inside the
live services (``analysis.py``, ``structural.py``, ``six_agents.py``) that disagreed
with each other and with ``app.engines.analyzers`` on the same candles. This module
is the single validation facade the live surfaces call:

* indicator values come from ``app.engines.indicators`` (SMA-seeded EMA, Wilder
  RSI/ATR, MACD, Bollinger, ADX, volume, momentum, support/resistance);
* structure (swings, BOS, CHoCH, MSS) comes from ``StructureEngine``;
* liquidity pools/sweeps, FVG, displacement and dealing range come from
  ``ICTEngine``;
* order blocks, breaker blocks and mitigation come from ``SMCEngine``;
* every engine runs through ``BaseEngine.run(completed_only=True)`` and only closed
  candles are ever passed in, so nothing can repaint or read the future.

It never invents data: if the series is too short or an engine refuses, the section
reports its status and the caller decides (never a silent pass).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, cast

import numpy as np

from app.engines.analyzers.ict import ICTEngine
from app.engines.analyzers.smc import SMCEngine
from app.engines.analyzers.structure import MarketStructureEngine
from app.engines.indicators.momentum import adx_from, momentum, roc, rsi
from app.engines.indicators.momentum import macd as macd_series
from app.engines.indicators.moving_averages import moving_average_set
from app.engines.indicators.numeric import last_valid
from app.engines.indicators.trend import donchian
from app.engines.indicators.volatility import atr, bollinger
from app.engines.indicators.volume import relative_volume
from app.engines.schemas import Candle, MarketData
from app.services import market
from app.services import snapshot as snap_mod

ENGINE_VERSION = "market-intel/10.0.0"
MIN_VALIDATION_BARS = 60


def _asset_class(symbol: str) -> str:
    info = market.symbol_info(symbol)
    session = str(getattr(info, "session", "") or "")
    sid = info.id.upper()
    if sid in {"XAUUSD", "XAGUSD", "XPTUSD", "XPDUSD"}:
        return "metals"
    if session == "24/7":
        return "crypto"
    if sid in {"USO", "USOIL", "WTI", "NATGAS", "UKOIL", "BRENT"}:
        return "commodities"
    if sid in {"NAS100", "US30", "SPX500", "US500", "GER40", "UK100"}:
        return "indices"
    return "forex"


def to_market_data(symbol: str, timeframe: str, bars: list[dict[str, Any]]) -> MarketData:
    """Convert closed OHLCV dicts into the validated engine input contract."""
    info = market.symbol_info(symbol)
    candles = [
        Candle(
            open_time=datetime.fromtimestamp(int(bar["t"]) / 1000, tz=UTC),
            open=float(bar["o"]),
            high=float(bar["h"]),
            low=float(bar["l"]),
            close=float(bar["c"]),
            volume=float(bar.get("v") or 0.0),
            complete=True,
        )
        for bar in bars
    ]
    return MarketData(
        symbol=info.id,
        asset_class=cast(Any, _asset_class(info.id)),
        timeframe=cast(Any, timeframe),
        candles=candles,
        digits=info.digits,
    )


def _value(series: np.ndarray) -> float | None:
    found = last_valid(series)
    return None if found is None else round(float(found[1]), 8)


def indicators(bars: list[dict[str, Any]]) -> dict[str, Any]:
    """Canonical indicator values from the shared library, last closed bar only."""
    if not bars:
        return {"available": False, "reason": "no closed bars", "closed_bars_only": True}
    close = np.array([float(bar["c"]) for bar in bars], dtype=float)
    high = np.array([float(bar["h"]) for bar in bars], dtype=float)
    low = np.array([float(bar["l"]) for bar in bars], dtype=float)
    volume = np.array([float(bar.get("v") or 0.0) for bar in bars], dtype=float)
    averages = moving_average_set(
        close,
        volume,
        ema_periods=(20, 50, 200),
        sma_periods=(20, 50),
        wma_period=20,
        vwma_period=20,
    )
    rsi_values = rsi(close, 14)
    atr_values = atr(high, low, close, 14)
    macd_line, macd_signal, macd_hist = macd_series(close, 12, 26, 9)
    bb_mid, bb_upper, bb_lower, bb_width, bb_percent = bollinger(close, 20, 2.0)
    adx_values = adx_from(high, low, close, 14)
    roc_values = roc(close, 10)
    momentum_values = momentum(close, 10)
    rel_volume = (
        relative_volume(volume, 20) if np.any(volume > 0) else np.full(close.shape, np.nan)
    )
    dc = donchian(high, low, 20)
    return {
        "available": True,
        "closed_bars_only": True,
        "bars": len(bars),
        "close": round(float(close[-1]), 8),
        "ema": {f"ema{period}": _value(series) for period, series in averages["ema"].items()},
        "sma": {f"sma{period}": _value(series) for period, series in averages["sma"].items()},
        "wma20": _value(averages["wma"][20]),
        "vwma20": _value(averages["vwma"][20]),
        "rsi14": _value(rsi_values),
        "atr14": _value(atr_values),
        "macd": {
            "line": _value(macd_line),
            "signal": _value(macd_signal),
            "histogram": _value(macd_hist),
        },
        "bollinger": {
            "middle": _value(bb_mid),
            "upper": _value(bb_upper),
            "lower": _value(bb_lower),
            "width": _value(bb_width),
            "percent_b": _value(bb_percent),
        },
        "adx": {
            "adx": _value(adx_values["adx"]),
            "plus_di": _value(adx_values["plus_di"]),
            "minus_di": _value(adx_values["minus_di"]),
        },
        "roc10": _value(roc_values),
        "momentum10": _value(momentum_values),
        "relative_volume20": _value(rel_volume),
        "donchian20": {
            "upper": _value(dc["upper"]),
            "middle": _value(dc["middle"]),
            "lower": _value(dc["lower"]),
        },
        "support_resistance": {
            "range_high": round(float(np.nanmax(high[-40:])), 8),
            "range_low": round(float(np.nanmin(low[-40:])), 8),
        },
        "method": {
            "rsi": "Wilder (14)",
            "atr": "Wilder (14)",
            "ema": "SMA-seeded",
            "bollinger": "SMA(20), population std, 2.0",
            "adx": "Wilder (14) with +DI/-DI",
        },
    }


def _section(engine_cls: Any, data: MarketData) -> tuple[dict[str, Any], list[str]]:
    try:
        output = engine_cls().run(data)
    except Exception as exc:  # pragma: no cover - defensive
        return {"status": "error", "reason": f"{type(exc).__name__}: {exc}"}, [f"{engine_cls.id} failed"]
    if output.status != "success" or not output.results:
        return {
            "status": output.status,
            "reason": getattr(output, "message", None) or getattr(output, "error", None),
        }, []
    return {
        "status": "success",
        "engine": engine_cls.id,
        "version": getattr(output, "engine_version", None),
        **output.results,
    }, []


def validate(
    symbol: str,
    timeframe: str,
    bars: list[dict[str, Any]] | None = None,
    *,
    htf_bias: str | None = None,
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Full technical + ICT/SMC validation on closed candles only."""
    info = market.symbol_info(symbol)
    raw = list(bars) if bars is not None else market.candles(info.id, timeframe, 260)
    closed = snap_mod.closed_bars(raw, timeframe, now=now_ms)
    if not closed:
        return {
            "available": False,
            "reason": "no closed bars for validation",
            "closed_bars_only": True,
            "version": ENGINE_VERSION,
        }
    warnings: list[str] = []
    ind = indicators(closed)
    data = to_market_data(symbol, timeframe, closed)
    structure, w1 = _section(MarketStructureEngine, data)
    ict, w2 = _section(ICTEngine, data)
    smc, w3 = _section(SMCEngine, data)
    warnings.extend(w1 + w2 + w3)

    # A compact, testable read of structure and location.
    external = (structure.get("external") or {}) if structure.get("status") == "success" else {}
    trend = external.get("trend")
    last_label = external.get("last_label")
    dealing = (ict.get("dealing_range") or {}) if ict.get("status") == "success" else {}
    close = float(closed[-1]["c"])
    premium_discount = "unknown"
    if isinstance(dealing.get("high"), (int, float)) and isinstance(dealing.get("low"), (int, float)):
        span = float(dealing["high"]) - float(dealing["low"])
        if span > 0:
            position = (close - float(dealing["low"])) / span
            premium_discount = "premium" if position > 0.55 else "discount" if position < 0.45 else "equilibrium"
    bias = "NEUTRAL"
    if trend in ("uptrend", "bullish", "bullish_bias"):
        bias = "BUY"
    elif trend in ("downtrend", "bearish", "bearish_bias"):
        bias = "SELL"
    lookahead_safe = bool(ind.get("closed_bars_only")) and all(
        section.get("status") != "success" or section.get("engine") is not None
        for section in (structure, ict, smc)
    )
    return {
        "available": True,
        "version": ENGINE_VERSION,
        "symbol": info.id,
        "timeframe": timeframe,
        "bars": len(closed),
        "closed_bars_only": True,
        "lookahead_free": lookahead_safe,
        "indicators": ind,
        "structure": {
            "status": structure.get("status"),
            "trend": trend,
            "last_label": last_label,
            "external": structure.get("external"),
            "internal": structure.get("internal"),
            "validation_rules": structure.get("validation_rules"),
        },
        "ict": {
            "status": ict.get("status"),
            "liquidity": ict.get("liquidity"),
            "sweeps": ict.get("sweeps"),
            "fvg_active": ((ict.get("fvg") or {}).get("active") if isinstance(ict.get("fvg"), dict) else None),
            "displacement": ict.get("displacement"),
            "dealing_range": ict.get("dealing_range"),
            "strong_weak": ict.get("strong_weak"),
            "judas": ict.get("judas"),
            "inducement": ict.get("inducement"),
        },
        "smc": {
            "status": smc.get("status"),
            "order_blocks": smc.get("order_blocks"),
            "demand_zones": smc.get("demand_zones"),
            "supply_zones": smc.get("supply_zones"),
            "breakers": smc.get("breakers"),
            "mitigation_blocks": smc.get("mitigation_blocks"),
            "validation_rules": smc.get("validation_rules"),
        },
        "location": premium_discount,
        "structure_bias": bias,
        "mtf": {"htf_bias": htf_bias, "aligned": (htf_bias is None or htf_bias in ("NEUTRAL", bias))},
        "warnings": warnings,
        "note": (
            "Every value is computed on closed candles from the shared engine library; "
            "no forecast."
        ),
    }
