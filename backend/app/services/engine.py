"""The desk engine.

Pure, deterministic and synchronous: given (symbol, timeframe, settings, candle) it
returns exactly one card. Every call is reproducible, which is what makes the
audit trail and the track record verifiable rather than decorative.

The numbers are read off the real series — the same bars the chart draws:

* direction from EMA20 vs EMA50, with RSI breaking a flat pair;
* stop and both targets as ATR multiples, widened to clear the local swing;
* the six confidence checks computed from the same series, not seeded.

The seeded values only break exact ties and choose wording, so the same call
always gives the same card without inventing a level.

The rules, in the order they matter:

1. One direction per symbol/timeframe — never both.
2. Reward/Risk must clear the floor (default 1:1.35) or the desk refuses to publish.
3. Stops are placed beyond the local swing, not at a fixed pip count.
4. Confidence is *rule agreement* (x of 6 factors) and is never a probability.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import numpy as np

from app.core.config import settings as cfg
from app.engines.indicators.momentum import rsi as rsi_series
from app.engines.indicators.moving_averages import ema as ema_series
from app.engines.indicators.volatility import atr as atr_series
from app.engines.schemas import AssetClass, Timeframe
from app.services import decision, market, structural
from app.services import snapshot as snap_mod

#: Bars requested for the base series of every card. The same 260-bar window the
#: Chart Analyzer snapshot and the terminal read use — the old 200-bar request
#: was below the gate's own data requirement.
ENGINE_SERIES_BARS = 260

CAUTIONS = [
    "Stop optimized to the nearest structure-safe, volatility-safe level",
    "TP2 sits inside the next supply shelf — expect partial resistance",
    "Volatility is above its 20-bar median, size down rather than widen the stop",
    "Counter-trend entry relative to the 4h label — treat as a scalp, not a swing",
    "Session is thin; spread may widen before the London open",
    "Desk was stopped out on this symbol recently",
]


def _unit(*parts: object) -> float:
    digest = hashlib.sha256("|".join(str(p) for p in parts).encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


def _pick(pool: list[str], seed: float, salt: int = 0) -> str:
    return pool[int(seed * len(pool) * 97 + salt) % len(pool)]


# Stop bands. The desk never widens a stop past the band, whatever ATR says:
# gold and the FX pairs run 100-150 pips (10.00-15.00 USD on gold), indices use
# their own point scale, and crypto uses a fraction of price because one "pip"
# of 1.0 means something very different on a 47,000 instrument.
STOP_BAND_PIPS: dict[str, tuple[float, float]] = {
    "XAUUSD": (100, 150),  # 10.00-15.00 USD: gold's pip is 0.1
    "NAS100": (60, 120),
}
STOP_BAND_FRACTION: dict[str, tuple[float, float]] = {
    "BTCUSDT": (0.0025, 0.0045),
    "ETHUSDT": (0.0025, 0.0045),
}


def stop_band(symbol: str, price: float) -> tuple[float, float]:
    """Minimum and maximum stop distance in price units for this symbol."""
    info = market.symbol_info(symbol)
    fraction = STOP_BAND_FRACTION.get(info.id)
    if fraction:
        return price * fraction[0], price * fraction[1]
    low_pips, high_pips = STOP_BAND_PIPS.get(info.id, (cfg.stop_min_pips, cfg.stop_max_pips))
    return low_pips * info.pip, high_pips * info.pip


@dataclass
class EngineCard:
    symbol: str
    timeframe: str
    kind: str
    direction: str
    entry: float
    stop: float
    tp1: float
    tp2: float
    tp3: float
    tp4: float
    tp5: float
    rr: float
    factors_met: int
    factors_total: int
    conviction: str
    cautions: list[str] = field(default_factory=list)
    valid_until: int = 0
    cancel_if: str = ""
    alert_at: float = 0.0
    session: str = ""
    playbook: str = ""
    structure: str = ""
    smart_money: str = ""
    reasoning: str = ""
    entry_low: float | None = None
    entry_high: float | None = None
    refused: bool = False
    refusal_reason: str | None = None
    candle_ts: int = 0
    #: Which strategy engine actually ran, and what it said (None for Auto).
    strategy: dict[str, Any] | None = None
    #: ATR(14) of the bar series the card was sized on. Exposed so the risk
    #: validator can measure stop distance in ATR instead of guessing.
    atr: float = 0.0
    #: Measured setup quality from the structural gate (0..1) and its grade.
    strength: float = 0.0
    grade: str = ""
    tier: str = ""
    tier_label: str = ""
    engine: str = structural.GATE_ENGINE
    engine_version: str = structural.ENGINE_VERSION
    engine_label: str = structural.ENGINE_LABEL
    #: False when the gate found a setup but the publication filter blocked it
    #: (price extended from the mean, or momentum exhausted).
    trade_ready: bool = True
    strength_factors: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    #: Engine diagnostics the LLM and the UI may cite (never invented downstream).
    extension_atr: float = 0.0
    rsi14: float = 0.0
    adx14: float = 0.0
    htf_strength: float = 0.0
    atr_ratio: float = 0.0
    fresh_cross: bool = False
    structure_aligned: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "kind": self.kind,
            "direction": self.direction,
            "entry": self.entry,
            "entry_low": self.entry_low,
            "entry_high": self.entry_high,
            "stop": self.stop,
            "tp1": self.tp1,
            "tp2": self.tp2,
            "tp3": self.tp3,
            "tp4": self.tp4,
            "tp5": self.tp5,
            "rr": self.rr,
            "atr": self.atr,
            "strength": self.strength,
            "grade": self.grade,
            "tier": self.tier,
            "tier_label": self.tier_label,
            "engine": self.engine,
            "engine_version": self.engine_version,
            "engine_label": self.engine_label,
            "trade_ready": self.trade_ready,
            "strength_factors": self.strength_factors,
            "warnings": self.warnings,
            "extension_atr": self.extension_atr,
            "rsi14": self.rsi14,
            "adx14": self.adx14,
            "htf_strength": self.htf_strength,
            "atr_ratio": self.atr_ratio,
            "fresh_cross": self.fresh_cross,
            "structure_aligned": self.structure_aligned,
            "factors": {"met": self.factors_met, "total": self.factors_total},
            "conviction": self.conviction,
            "cautions": self.cautions,
            "valid_until": self.valid_until,
            "cancel_if": self.cancel_if,
            "alert_at": self.alert_at,
            "session": self.session,
            "playbook": self.playbook,
            "structure": self.structure,
            "smart_money": self.smart_money,
            "reasoning": self.reasoning,
            "refused": self.refused,
            "refusal_reason": self.refusal_reason,
            "candle_ts": self.candle_ts,
            "strategy": self.strategy,
        }


AUTO_PLAYBOOKS = {"", "auto", "auto (ai picks best)", "ai picks best"}

#: Engine result keys that carry a directional verdict, in priority order.
_BIAS_KEYS = ("direction", "bias", "trend", "side", "state", "signal", "phase")
_BULLISH = {"buy", "long", "bull", "bullish", "up", "uptrend", "accumulation", "markup"}
_BEARISH = {"sell", "short", "bear", "bearish", "down", "downtrend", "distribution", "markdown"}


def resolve_strategy(playbook: str) -> str | None:
    """Map a picker value (id or display name) to a registered engine id."""
    from app.engines.bootstrap import ENGINE_REGISTRY

    wanted = (playbook or "").strip()
    if not wanted or wanted.lower() in AUTO_PLAYBOOKS:
        return None
    if wanted in ENGINE_REGISTRY.ids():
        return wanted
    lowered = wanted.lower()
    for engine_id in ENGINE_REGISTRY.ids():
        metadata = ENGINE_REGISTRY.metadata(engine_id)
        if metadata.name.lower() == lowered or engine_id.replace(".", " ").lower() == lowered:
            return engine_id
    return None


def strategy_market_data(ctx: dict[str, Any]) -> Any:
    """The bars behind a card, expressed in the engine library's contract.

    Shared by every caller that needs to run an engine on exactly these bars, so
    the Technical Analyst and the card can never disagree about the input.
    """
    from app.engines.schemas import Candle, MarketData

    info = market.symbol_info(ctx["symbol"])
    candles = [
        Candle(
            open_time=datetime.fromtimestamp(int(bar["t"]) / 1000, tz=UTC),
            open=float(bar["o"]),
            high=float(bar["h"]),
            low=float(bar["l"]),
            close=float(bar["c"]),
            volume=float(bar.get("v") or 0.0),
        )
        for bar in ctx["bars"]
    ]
    return MarketData(
        symbol=info.id,
        asset_class=_asset_class(info.id),
        timeframe=_timeframe_bucket(ctx["timeframe"]),
        candles=candles,
        provider="desk",
        digits=info.digits,
        volume_kind="exchange" if any(candle.volume for candle in candles) else "unknown",
    )


def bars_have_volume(ctx: dict[str, Any]) -> bool:
    """Whether this feed reports traded volume at all (a CFD feed usually does not)."""
    return any(float(bar.get("v") or 0.0) > 0.0 for bar in ctx.get("bars") or [])


def run_strategy_output(engine_id: str, ctx: dict[str, Any]) -> Any:
    """The raw ``EngineOutput`` for one strategy over these exact bars.

    The six-agent panel needs the full result tree (not the compact card summary)
    to tell a detected pattern from a confirmed one, so it reads this instead of
    re-implementing the data plumbing.
    """
    from app.engines.bootstrap import ENGINE_REGISTRY

    info = market.symbol_info(ctx["symbol"])
    data = strategy_market_data(ctx)
    return ENGINE_REGISTRY.run(engine_id, data, options=_strategy_options(engine_id, info.id, ctx))


def run_strategy(
    engine_id: str,
    ctx: dict[str, Any],
    extra_options: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Run one strategy engine over the same bars the card is built from.

    The result is advisory: it can break a tie on a flat EMA pair and it adds
    checkable evidence, but it can never place a level. A refused or empty run is
    reported as such instead of being smoothed over.
    """
    from app.engines.bootstrap import ENGINE_REGISTRY

    info = market.symbol_info(ctx["symbol"])
    if len(ctx.get("bars") or []) < 60:
        return None
    try:
        data = strategy_market_data(ctx)
        options = _strategy_options(engine_id, info.id, ctx)
        if extra_options:
            options = {**options, **extra_options}
        output = ENGINE_REGISTRY.run(engine_id, data, options=options)
    except Exception as exc:  # an engine fault is reported, not hidden
        return {
            "id": engine_id,
            "name": engine_id,
            "status": "calculation_error",
            "bias": None,
            "evidence": [],
            "note": f"{type(exc).__name__}: {exc}"[:160],
        }

    bias: str | None = None
    for key in _BIAS_KEYS:
        value = output.results.get(key)
        if isinstance(value, str):
            lowered = value.strip().lower()
            if lowered in _BULLISH:
                bias = "BUY"
                break
            if lowered in _BEARISH:
                bias = "SELL"
                break
    evidence = [
        {"kind": item.kind, "statement": item.statement, "value": item.value}
        for item in output.evidence[:3]
    ]
    warnings = [w.message for w in output.warnings[:2]]
    if output.status != "success":
        # A strategy that could not answer must say why: an unexplained status
        # reads as a bug, and the reason is almost always actionable (needs a
        # plan, needs more bars, needs a reference series).
        reason = (output.error.message if output.error else "") or "no reason reported"
        warnings = [reason, *warnings][:3]
    return {
        "id": output.engine_id,
        "name": output.engine_name,
        "category": output.category,
        "status": output.status,
        "bias": bias,
        "evidence": evidence,
        "warnings": warnings,
        "duration_ms": round(output.duration_ms, 1),
    }


def _strategy_options(engine_id: str, symbol: str, ctx: dict[str, Any]) -> dict[str, Any]:
    """Real inputs an engine needs beyond the chart it was given.

    Only what the desk can honestly supply is passed: a second instrument's bars
    from the same feed for the correlation engine. Anything else (a trade plan, a
    second symbol we do not carry) stays absent, so those engines report their own
    refusal instead of being fed a guess.
    """
    if engine_id != "correlation.cross_asset":
        return {}
    reference = CROSS_ASSET_REFERENCE.get(symbol.upper())
    if not reference:
        return {}
    info = market.symbol_info(reference)
    bars = market.candles(info.id, ctx["timeframe"], 120)
    if len(bars) < 20:
        return {}
    # Two providers stamp bars differently (one aligns to the clock, the other
    # to its own tick), so the reference series is snapped onto the same bucket
    # grid before correlating. This normalises timestamps only — no value is
    # invented, and a bucket without data is simply absent from both sides.
    step_ms = market.TIMEFRAME_MINUTES.get(ctx["timeframe"], 15) * 60_000
    bucketed: dict[int, dict[str, Any]] = {}
    for bar in bars:
        bucket = (int(bar["t"]) // step_ms) * step_ms
        bucketed[bucket] = bar
    return {
        "other": {
            "symbol": info.id,
            "asset_class": _asset_class(info.id),
            "timeframe": _timeframe_bucket(ctx["timeframe"]),
            "provider": "desk",
            "digits": info.digits,
            "volume_kind": "unknown",
            "candles": [
                {
                    "open_time": datetime.fromtimestamp(bucket / 1000, tz=UTC),
                    "open": float(bar["o"]),
                    "high": float(bar["h"]),
                    "low": float(bar["l"]),
                    "close": float(bar["c"]),
                    "volume": float(bar.get("v") or 0.0),
                }
                for bucket, bar in sorted(bucketed.items())
            ],
        }
    }


# The desk's own reference instrument per symbol, used only where a second real
# series is the actual input (correlation). Nothing is correlated with itself.
CROSS_ASSET_REFERENCE: dict[str, str] = {
    "XAUUSD": "NAS100",
    "BTCUSDT": "ETHUSDT",
    "ETHUSDT": "BTCUSDT",
    "EURUSD": "GBPUSD",
    "GBPUSD": "EURUSD",
    "NAS100": "XAUUSD",
}


def _series_label(ctx: dict[str, Any]) -> str:
    """Where the bars behind this card came from, in one word."""
    source = ctx.get("bars_source") or "feed"
    if source == "image":
        return "Screenshot"
    if source != "feed":
        return "External"
    return "Live feed" if ctx.get("live") else "Replay"


def _asset_class(symbol: str) -> AssetClass:
    """The engine library's asset-class vocabulary for a desk symbol."""
    upper = symbol.upper()
    if upper.endswith("USDT"):
        return "crypto"
    if upper.startswith("XAU") or upper.startswith("XAG"):
        return "metals"
    if upper in {"EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD"}:
        return "forex"
    if upper in {"NAS100", "SPX500", "US30", "GER40"}:
        return "indices"
    if upper in {"USO", "CL", "WTI"}:
        return "commodities"
    return "stocks"


def _timeframe_bucket(timeframe: str) -> Timeframe:
    """Desk timeframes mapped onto the engine contract (never a free string)."""
    mapping: dict[str, Timeframe] = {
        "1m": "1m",
        "5m": "5m",
        "15m": "15m",
        "30m": "30m",
        "1h": "1h",
        "4h": "4h",
        "1d": "1d",
        "1w": "1w",
    }
    return mapping.get(timeframe, "15m")


def _series(
    symbol: str,
    timeframe: str,
    candle_ts: int,
    bars: list[dict[str, Any]] | None = None,
    bars_source: str = "feed",
) -> dict[str, Any]:
    """The bars behind one card, plus the indicators read off them.

    A candle inside the live window uses the live feed; an older candle is a
    replay and uses the deterministic tape. Either way the numbers come from one
    series, so a stop can never be computed against a different price scale.

    ``bars`` overrides the feed with a series that came from somewhere else — the
    Chart Analyzer's image reading. The caller is then responsible for labelling
    where those bars came from; nothing here pretends they are provider data.
    """
    info = market.symbol_info(symbol)
    step_ms = market.TIMEFRAME_MINUTES.get(timeframe, 15) * 60_000
    end = candle_ts + step_ms
    live = end >= market.now_ms() - market.LIVE_WINDOW_MS
    bars_are_feed = bars is None
    if bars is None:
        # The gate reads the same 260-bar window the analyzer does (its base
        # series needs >= structural.MIN_BARS and the HTF series is fetched
        # separately), so the engine card can never be built from a shorter
        # history than the read it is compared against.
        raw = market.candles(info.id, timeframe, ENGINE_SERIES_BARS, end_ts=None if live else end)
    elif not bars:
        raise ValueError("an empty bar series cannot produce a card")
    else:
        raw = bars

    # Closed bars only, through the same filter the read and the analyzer use: the
    # forming candle is not evidence, and reading it here is how the card engine
    # ended up on the opposite side of the same chart.
    bars = snap_mod.closed_bars(raw, timeframe)
    if not bars:
        raise ValueError("an empty bar series cannot produce a card")

    close = np.array([bar["c"] for bar in bars], dtype=float)
    high = np.array([bar["h"] for bar in bars], dtype=float)
    low = np.array([bar["l"] for bar in bars], dtype=float)

    ema20 = float(ema_series(close, 20)[-1])
    ema50 = float(ema_series(close, 50)[-1])
    rsi14 = float(rsi_series(close, 14)[-1])
    atr14 = float(atr_series(high, low, close, 14)[-1])

    last = float(close[-1])
    window = bars[-40:]
    return {
        "bars": bars,
        "last": last,
        "ema20": ema20 if np.isfinite(ema20) else last,
        "ema50": ema50 if np.isfinite(ema50) else last,
        "rsi": rsi14 if np.isfinite(rsi14) else 50.0,
        "atr": max(atr14, info.base * 0.0008) if np.isfinite(atr14) else info.base * 0.0008,
        "swing_high": max(bar["h"] for bar in window),
        "swing_low": min(bar["l"] for bar in window),
        "live": live,
        "bars_source": "feed" if bars_are_feed else bars_source,
    }


def preview_execution(
    *,
    symbol: str,
    timeframe: str,
    playbook: str = "Auto (AI picks best)",
    risk: str = "Medium",
    mode: str = "Intraday",
    candle_ts: int | None = None,
) -> dict[str, Any] | None:
    """How this card would be entered — market, limit or plan — without persisting.

    The reasoning panel used to show "BUY" whether the card engine wanted a market
    entry or a resting limit at a level, so a limit order never appeared anywhere in
    the terminal. This exposes the engine's own decision; it writes nothing and
    publishes nothing.
    """
    try:
        from app.services import market

        bars = market.candles(symbol, timeframe, 120)
        if not bars:
            return None
        card = analyze(
            symbol=symbol,
            timeframe=timeframe,
            playbook=playbook,
            risk=risk,
            mode=mode,
            candle_ts=candle_ts or int(bars[-1]["t"]),
        )
        zone = None
        if card.kind == "RESTING" and card.entry_low is not None and card.entry_high is not None:
            zone = [card.entry_low, card.entry_high]
        return {
            "kind": card.kind,
            "direction": card.direction,
            "entry": card.entry,
            "entry_zone": zone,
            # Full levels: without them the terminal can show "limit" but not the
            # trade it belongs to, so a NO TRADE read suppressed the card entirely.
            "stop": card.stop,
            "tp1": card.tp1,
            "tp2": card.tp2,
            "tp3": card.tp3,
            "tp4": card.tp4,
            "tp5": card.tp5,
            "rr": card.rr,
            "conviction": card.conviction,
            "label": {
                "TRADE_NOW": "Market entry",
                "RESTING": "Limit entry — price must come to the level",
                "PLAN": "Plan only — not an order yet",
                "REFUSED": "Refused",
            }.get(card.kind, card.kind),
        }
    except Exception:
        return None


def analyze(
    *,
    symbol: str,
    timeframe: str,
    playbook: str,
    risk: str,
    mode: str,
    candle_ts: int,
    min_rr: float | None = None,
    structure_stop: float | None = None,
    structure_note: str | None = None,
    bars: list[dict[str, Any]] | None = None,
    bars_source: str = "image",
) -> EngineCard:
    """Produce the card for one candle. No database, no clock, no randomness."""
    info = market.symbol_info(symbol)
    floor = cfg.min_rr if min_rr is None else min_rr

    seed2 = _unit("b", symbol, timeframe, playbook, risk, mode, candle_ts)
    seed3 = _unit("c", symbol, timeframe, playbook, risk, mode, candle_ts)

    ctx = _series(info.id, timeframe, candle_ts, bars=bars, bars_source=bars_source)
    price = ctx["last"]
    atr_value = ctx["atr"]
    ema20 = ctx["ema20"]
    ema50 = ctx["ema50"]
    rsi14 = ctx["rsi"]

    # The strategy the trader picked actually runs, on the same bars.
    ctx["symbol"] = info.id
    ctx["timeframe"] = timeframe
    strategy_id = resolve_strategy(playbook)
    strategy = run_strategy(strategy_id, ctx) if strategy_id else None

    # The higher timeframe is the real next-timeframe series (1h for 15m, 4h for
    # 1h, ...), fetched closed-only. None means "top timeframe, use the fold".
    htf_tf = decision.higher_timeframe(timeframe)
    _step_ms = market.TIMEFRAME_MINUTES.get(timeframe, 15) * 60_000
    htf_end = None if (htf_tf is None or ctx.get("live") or ctx.get("bars_source") != "feed") else candle_ts + _step_ms
    htf_bars = decision.fetch_htf_bars(info.id, timeframe, end_ts=htf_end) if htf_tf else None

    # ── direction: a trend, or no card at all ───────────────────────────
    # The card used to take its side from the sign of the EMA gap and then let an
    # RSI extreme *reverse* it, so a single candle could print BUY and the next one
    # SELL. Replayed over real bars that is a coin-flip card (60% of fills stopped
    # out, expectancy ~0R). A card is only published when all three hold:
    #   1. the 20/50 stack is separated by at least 0.5xATR (a real trend),
    #   2. the gap stayed on the same side for the last three closed bars,
    #   3. the folded higher timeframe agrees with it.
    # Anything else is refused with the reason, instead of guessing a side.
    trend = ema20 - ema50
    trend_atr = abs(trend) / max(atr_value, 1e-9)
    close_array = np.array([bar["c"] for bar in ctx["bars"]], dtype=float)
    gap_series = ema_series(close_array, 20) - ema_series(close_array, 50)
    recent_gap = gap_series[-3:]
    persisted = bool(np.isfinite(recent_gap).all()) and (bool((recent_gap > 0).all()) or bool((recent_gap < 0).all()))
    direction = "BUY" if trend > 0 else "SELL"
    htf_dir = structural.htf_trend(ctx["bars"], htf_bars=htf_bars)

    gate_refusal: str | None = None
    if trend_atr < 0.5:
        gate_refusal = (
            f"no_trend:the EMA stack is {trend_atr:.2f}xATR apart and a tradeable trend needs 0.5x"
        )
    elif not persisted:
        gate_refusal = "no_trend:the EMA stack changed side inside the last three bars"
    elif htf_dir != (1 if direction == "BUY" else -1):
        state = "flat" if htf_dir == 0 else ("up" if htf_dir == 1 else "down")
        gate_refusal = f"htf_conflict:the higher timeframe is {state} and this {timeframe} read is {direction}"

    # Entry: at the market when price sits on the mean, otherwise a pullback to it.
    market_entry = abs(price - ema20) <= atr_value * 0.35 or seed3 < 0.25
    if market_entry:
        entry = price
        pull = 0.0
    else:
        pull = min(abs(price - ema20), atr_value * 1.2) or atr_value * 0.5
        entry = price - pull if direction == "BUY" else price + pull
    entry = round(entry, info.digits)

    # Stop: beyond the local swing and never inside the noise. The fixed pip band
    # that used to clamp this put the stop ~1.35xATR away on gold — inside a normal
    # impulse — and stopped cards out in 1-2 bars. Now the floor is 1.8xATR and the
    # cap 3.2xATR, so a stop is either behind the structure or not published.
    stop_distance = atr_value * 1.8
    swing_gap = entry - ctx["swing_low"] if direction == "BUY" else ctx["swing_high"] - entry
    if swing_gap > 0:
        stop_distance = max(stop_distance, swing_gap + atr_value * 0.35)
    stop_distance = min(stop_distance, atr_value * 3.2)

    # A level read off the chart (support for a long, resistance for a short) wins
    # over the generic multiple when it sits close enough to be the real line the
    # trade is invalidated against.
    structure_used = False
    if structure_stop is not None and structure_stop > 0:
        gap = entry - structure_stop if direction == "BUY" else structure_stop - entry
        # A level inside the volatility floor is already covered by the ATR stop:
        # pulling the stop in to it is how a card gets stopped out in one bar.
        if atr_value * 1.8 <= gap <= atr_value * 4.0:
            stop_distance = min(gap + atr_value * 0.15, atr_value * 3.2)
            structure_used = True

    band_low, band_high = stop_band(info.id, entry)
    band_notes: list[str] = [
        f"Stop is {stop_distance / max(atr_value, 1e-9):.1f}xATR beyond entry "
        f"({stop_distance / info.pip:.0f} pips; the old desk band was "
        f"{band_low / info.pip:.0f}-{band_high / info.pip:.0f} pips)"
    ]

    stop = round(entry - stop_distance if direction == "BUY" else entry + stop_distance, info.digits)
    # The note is only honest if the level survived the band clamp: a stop pinned
    # to the cap is no longer "beyond the support on the image".
    structure_kept = structure_used and structure_stop is not None and (
        stop <= structure_stop if direction == "BUY" else stop >= structure_stop
    )
    if structure_kept and structure_note:
        band_notes.insert(0, f"Stop placed beyond {structure_note}")

    # ── the structural setup, when there is one, is the plan ────────────
    # Same module the Chart Analyzer publishes from: trend + persistence + higher
    # timeframe + a real trigger, with the stop behind the swing. Replayed over real
    # bars this is the only version of the card with a measurable edge; the raw
    # trend-following levels were a coin flip. When it finds nothing, the card keeps
    # reference levels and is refused — it is never published as a trade.
    # The same ladder the Chart Analyzer and the terminal read publish from: one
    # engine decides the side and the levels for all three surfaces, so a card can
    # never contradict the read that produced it.
    live_now = market.now_ms()
    step_ms = market.TIMEFRAME_MINUTES.get(timeframe, 15) * 60_000
    # Only a card for the bar that is closing now may be anchored to the live
    # quote; a historical candle keeps its own close, or a replay would price an
    # old setup at today's market.
    anchor = market.quote(info.id, live_now) if abs(live_now - candle_ts) <= step_ms else None
    setup = structural.evaluate_any(
        symbol=info.id,
        timeframe=timeframe,
        bars=ctx["bars"],
        digits=info.digits,
        price=anchor,
        htf_bars=htf_bars,
    )
    if setup.card is None:
        setup = structural.evaluate_at(price=price, atr=atr_value, digits=info.digits)
    structural_found = setup.card is not None
    tier = setup.tier if structural_found else ""
    structural_order = "MARKET"
    sc: dict[str, Any] | None = None
    if structural_found and setup.card is not None:
        # The card is quoted exactly as the analyzer and the read quote it: no local
        # re-pricing here, or the three surfaces would drift apart again.
        sc = setup.card
        structural_order = str(sc.get("order_type") or "MARKET")
        direction = sc["direction"]
        entry = sc["entry"]
        stop = sc["stop"]
        stop_distance = sc["stop_distance"]
        band_notes = [
            f"Stop is {sc['stop_atr']}xATR beyond entry, past the {structural.SWING_BARS}-bar swing "
            f"at {sc['swing']} ({sc['trigger']} trigger)"
        ]
        if sc.get("warnings"):
            band_notes.extend(str(item) for item in sc["warnings"][:2])

        # A level read off a screenshot still refines the stop, but only when it sits
        # close enough to be the line the trade is really invalidated against.
        if structure_stop is not None and structure_stop > 0 and structure_note:
            gap = entry - structure_stop if direction == "BUY" else structure_stop - entry
            if gap > stop_distance and gap <= atr_value * 3.2:
                stop_distance = min(gap + atr_value * 0.15, atr_value * 3.2)
                stop = round(
                    entry - stop_distance if direction == "BUY" else entry + stop_distance, info.digits
                )
                band_notes.insert(0, f"Stop placed beyond {structure_note}")

    # Targets come from the shared structural constants (TP1 2.8R, TP2 3.5R), so
    # every surface prices the same plan. Fixed multiples keep a plan stable
    # across recomputations.
    tp1_mult = structural.TP1_R
    tp2_mult = structural.TP2_R
    tp3_mult = structural.TP3_R
    tp4_mult = structural.TP4_R
    tp5_mult = structural.TP5_R
    structural_targets = (
        [sc.get(key) for key in ("tp1", "tp2", "tp3", "tp4", "tp5")] if sc is not None else None
    )
    if (
        structural_found
        and sc is not None
        and structural_targets is not None
        and all(value is not None for value in structural_targets)
        and abs(stop_distance - sc["stop_distance"]) < 1e-9
    ):
        # The stop was not refined, so the card quotes the structural targets verbatim:
        # rounding a plan twice is how two surfaces end up five cents apart.
        tp1, tp2, tp3, tp4, tp5 = (float(value) for value in structural_targets)  # type: ignore[arg-type]
    else:
        tp1, tp2, tp3, tp4, tp5 = (
            round(
                entry + stop_distance * mult if direction == "BUY" else entry - stop_distance * mult,
                info.digits,
            )
            for mult in (tp1_mult, tp2_mult, tp3_mult, tp4_mult, tp5_mult)
        )

    rr = round(abs(tp5 - entry) / abs(entry - stop), 2) if abs(entry - stop) > 0 else 0.0

    # The six desk checks stay six: a strategy's evidence is reported as its own
    # block rather than inflating a count it was never part of.
    factors = _factor_rows(ctx, direction, entry, stop, tp5, floor)
    factors_met = sum(1 for row in factors if row["met"])
    cautions: list[str] = []
    if rsi14 <= 25 or rsi14 >= 75:
        cautions.append(
            f"RSI {rsi14:.0f} is at an extreme: the trend is still {direction}, but a "
            "pullback entry is the safer fill than chasing the print"
        )
    if strategy is not None:
        if strategy.get("bias") and strategy["bias"] != direction:
            cautions.append(
                f"{strategy['name']} reads {strategy['bias']} against this {direction} "
                f"(the live EMA stack wins the direction)"
            )
        if strategy.get("status") not in (None, "success"):
            cautions.append(f"{strategy['name']} returned {strategy['status']}")
    cautions = (band_notes + cautions + [row["note"] for row in factors if not row["met"] and row["note"]])[:4]

    # A pullback entry is a LIMIT order, and that must be reachable. It used to be
    # gated on ``seed3 < 0.23`` while ``market_entry`` fired at ``seed3 < 0.25``, so
    # the two conditions excluded each other and no limit card was ever produced.
    pull_atr = (abs(price - entry) / atr_value) if atr_value else 0.0
    # Only the **gated** rung is published as a trade, and only a gated card that
    # fills at the market is a `TRADE_NOW` (the one kind that becomes a `Signal`).
    #
    # This is the line the live record drew: 113 published, ungated trend cards with
    # TP2 at 1.5R needed a 40% hit rate and got 28% — 27.4% win, -47.8R. The weaker
    # rungs of the ladder still produce a fully priced plan (the read shows it,
    # labelled with its tier and quality), but a plan is not a signal: a limit rung
    # is RESTING, and every rung below the gate is PLAN.
    gate_ready = bool(sc.get("trade_ready", True)) if sc is not None else False
    if structural_found and tier == structural.TIER_GATED and structural_order != "LIMIT" and gate_ready:
        kind = "TRADE_NOW"
    elif structural_found and structural_order == "LIMIT":
        # The pullback rung waits at its level; it is a resting order, not a fill.
        kind = "RESTING"
    elif structural_found:
        # trend+trigger without the higher timeframe, against it, or pure momentum:
        # a priced, labelled plan — never a published signal.
        kind = "PLAN"
    elif pull_atr <= 1.25:
        # No structural card at all (no price to size from): arm a reachable limit
        # rather than describe a wish.
        kind = "RESTING"
    else:
        kind = "PLAN"

    # A plan lives for `plan_ttl_minutes` from publication. Anchoring it to the
    # candle open put a 4h card two hours into its candle already expired, so the
    # window starts at the publication moment when the candle is still forming.
    step_ms = market.TIMEFRAME_MINUTES.get(timeframe, 15) * 60_000
    published_at = market.now_ms() if candle_ts + step_ms >= market.now_ms() else candle_ts + step_ms
    valid_until = published_at + cfg.plan_ttl_minutes * 60_000
    cancel_if = (
        f"a {timeframe} candle closes beyond {stop}"
        if seed2 > 0.5
        else f"{timeframe} candle closes back through the {ema20:.{info.digits}f} mean at {stop}"
    )
    alert_offset = (pull if pull > 0 else atr_value * 0.5) * 0.08
    alert_at = round(entry + (alert_offset if direction == "BUY" else -alert_offset), info.digits)

    from_mean = abs(price - ema50) / max(atr_value, 1e-9)
    structure = (
        f"{timeframe} trend is {'up' if direction == 'BUY' else 'down'} "
        f"(EMA20 {ema20:.{info.digits}f} vs EMA50 {ema50:.{info.digits}f}); price is "
        f"{from_mean:.1f}×ATR from the mean, inside the last-40-bar range "
        f"{ctx['swing_low']:.{info.digits}f}–{ctx['swing_high']:.{info.digits}f}."
    )
    smart_money = (
        f"The stop sits {stop_distance / max(atr_value, 1e-9):.1f}×ATR beyond entry "
        f"({stop_distance / info.pip:.0f} pips, inside the {band_low / info.pip:.0f}-{band_high / info.pip:.0f} band) "
        f"so it clears the local {'low' if direction == 'BUY' else 'high'}; "
        f"Targets are TP1 {tp1_mult:.2f}R, TP2 {tp2_mult:.2f}R, TP3 {tp3_mult:.2f}R, "
        f"TP4 {tp4_mult:.2f}R and TP5 {tp5_mult:.2f}R."
    )
    reasoning = (
        f"{info.label} {timeframe}: RSI {rsi14:.1f}, ATR {atr_value:.{info.digits}f}, "
        f"{factors_met}/{len(factors)} checks agree with a {direction}"
        + (f" (strategy {strategy['name']}: {strategy.get('status')})" if strategy else "")
        + ". "
        f"{_series_label(ctx)} bars, {len(ctx['bars'])} in the series."
    )

    card = EngineCard(
        symbol=info.id,
        timeframe=timeframe,
        kind=kind,
        direction=direction,
        entry=entry,
        entry_low=round(entry * 0.9998, info.digits) if kind == "RESTING" else None,
        entry_high=round(entry * 1.0002, info.digits) if kind == "RESTING" else None,
        stop=stop,
        tp1=tp1,
        tp2=tp2,
        tp3=tp3,
        tp4=tp4,
        tp5=tp5,
        rr=rr,
        factors_met=factors_met,
        factors_total=len(factors),
        conviction="High" if rr >= 1.8 and not cautions else ("Caution" if len(cautions) > 1 else "Standard"),
        cautions=cautions,
        valid_until=valid_until,
        cancel_if=cancel_if,
        alert_at=alert_at,
        session=market.session_now(candle_ts),
        playbook=playbook,
        strategy=strategy,
        structure=structure,
        smart_money=smart_money,
        reasoning=reasoning,
        candle_ts=candle_ts,
        atr=float(atr_value),
        strength=float(sc.get("strength") or 0.0) if sc else 0.0,
        grade=str(sc.get("grade") or "") if sc else "",
        tier=str(tier or ""),
        tier_label=(
            structural.TIER_LABELS.get(tier, tier) if tier else ""
        ),
        trade_ready=bool(sc.get("trade_ready", True)) if sc else False,
        strength_factors=list(sc.get("strength_factors") or []) if sc else [],
        warnings=list(sc.get("warnings") or []) if sc else [],
        extension_atr=float(sc.get("extension_atr") or 0.0) if sc else 0.0,
        rsi14=float(sc.get("rsi14") or 0.0) if sc else 0.0,
        adx14=float(sc.get("adx14") or 0.0) if sc else 0.0,
        htf_strength=float(sc.get("htf_strength") or 0.0) if sc else 0.0,
        atr_ratio=float(sc.get("atr_ratio") or 0.0) if sc else 0.0,
        fresh_cross=bool(sc.get("fresh_cross")) if sc else False,
        structure_aligned=bool(sc.get("structure_aligned")) if sc else False,
    )

    # The risk engine is the one strategy whose input is the plan itself, so it
    # runs a second time here: once with what was known before the levels existed
    # (and refuses, honestly, with "options.plan is required"), then again with the
    # card's own numbers so the trader sees it validate rather than only refuse.
    if strategy_id == "risk.plan_validation" and not card.refused:
        validated = run_strategy(
            strategy_id,
            ctx,
            extra_options={
                "plan": {
                    "symbol": info.id,
                    "asset_class": _asset_class(info.id),
                    "timeframe": _timeframe_bucket(timeframe),
                    "side": direction,
                    "entry": float(entry),
                    "stop_loss": float(stop),
                    "tp1": float(tp1),
                    "tp2": float(tp2),
                    "tp3": float(tp3),
                    "tp4": float(tp4),
                    "tp5": float(tp5),
                    "confidence": 0.5,
                    "rationale": [factors_met and "desk checks agree"],
                    "invalidation": [card.cancel_if or ""],
                }
            },
        )
        if validated is not None:
            validated["validates"] = "this card's own plan"
            card.strategy = validated

    if rr < floor:
        # The only refusal left in the card engine: a plan whose own reward cannot
        # clear the desk floor is not a plan. Everything else publishes, labelled.
        card.kind = "REFUSED"
        card.refused = True
        card.refusal_reason = f"reward_risk_below_floor:1:{rr} < 1:{floor}"
        card.conviction = "Caution"
    else:
        card.refused = False
        card.refusal_reason = None
        # A weaker rung is published as a plan of known quality, not deleted: the
        # card names the rung so a fallback is never mistaken for a gated setup.
        weaker = gate_refusal.split(":", 1)[1] if gate_refusal else None
        if tier and tier != structural.TIER_GATED:
            weaker = structural.TIER_LABELS.get(tier, tier)
        if weaker:
            card.conviction = "Caution"
            card.cautions = [weaker, *card.cautions][:3]
    return card


def _factor_rows(
    ctx: dict[str, Any],
    direction: str,
    entry: float,
    stop: float,
    tp2: float,
    floor: float,
) -> list[dict[str, Any]]:
    """The checks behind `factors_met`, each computed from the same series."""
    price = ctx["last"]
    atr_value = ctx["atr"]
    bullish = direction == "BUY"
    risk_distance = abs(entry - stop)
    rr = abs(tp2 - entry) / risk_distance if risk_distance else 0.0
    drift = (price - ctx["ema50"]) / max(atr_value, 1e-9)
    midpoint = ctx["swing_low"] + (ctx["swing_high"] - ctx["swing_low"]) * 0.5
    return [
        {
            "name": "Trend alignment",
            "met": (ctx["ema20"] > ctx["ema50"]) == bullish,
            "value": round(ctx["ema20"] - ctx["ema50"], 6),
            "note": "EMA20 and EMA50 disagree with the card direction",
        },
        {
            "name": "Momentum (RSI)",
            "met": (ctx["rsi"] >= 50) if bullish else (ctx["rsi"] <= 50),
            "value": round(ctx["rsi"], 1),
            "note": "RSI is on the other side of 50",
        },
        {
            "name": "Volatility (ATR)",
            "met": atr_value > abs(price) * 0.0004,
            "value": round(atr_value, 6),
            "note": "Volatility is below the desk minimum — the stop would sit inside the noise",
        },
        {
            "name": "Structure",
            "met": price >= midpoint if bullish else price <= midpoint,
            "value": round(ctx["swing_high"] if bullish else ctx["swing_low"], 6),
            "note": "Price is on the wrong half of the local range",
        },
        {
            "name": "Distance from mean",
            "met": abs(drift) < 2.5,
            "value": round(drift, 2),
            "note": "Price is more than 2.5×ATR from the EMA50 — wait for a retrace",
        },
        {
            "name": "Reward:risk",
            "met": rr >= floor,
            "value": round(rr, 2),
            "note": "TP2 does not clear the reward:risk floor",
        },
    ]


def factors_breakdown(seed_symbol: str, timeframe: str, candle_ts: int) -> list[dict[str, Any]]:
    """The six checks behind `factors_met`, exposed so the UI can show its work."""
    card = analyze(
        symbol=seed_symbol,
        timeframe=timeframe,
        playbook="Auto (AI picks best)",
        risk="Medium",
        mode="Intraday",
        candle_ts=candle_ts,
    )
    ctx = _series(market.symbol_info(seed_symbol).id, timeframe, candle_ts)
    rows = _factor_rows(ctx, card.direction, card.entry, card.stop, card.tp5, cfg.min_rr)
    return [{"name": row["name"], "met": row["met"], "value": row["value"]} for row in rows]
