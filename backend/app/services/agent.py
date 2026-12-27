"""The desk assistant.

A general-purpose chatbot (locked to Groq ``qwen/qwen3.8-27b``) that can answer
any question. It is also desk-aware: the caller's live chart read, latest card,
open trades and grading rules are attached as context so chart/desk questions
answer with the real numbers, and multi-turn history keeps follow-ups coherent.

`respond()` remains a deterministic fallback used only when the model provider
is unreachable, so the chat never returns a blank reply.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.orm import Session as DBSession

from app.core.config import settings as cfg
from app.engines.llm.router import ModelRequest, ModelRouter, ModelUnavailableError
from app.models import Card, Trade, User, UserSettings
from app.services import market
from app.services.ict_geometry import apply_geometry, build_ict_drawings, desk_drawings
from app.services.plans import serialize_card


def build_context(db: DBSession, user: User) -> dict[str, Any]:
    """Everything the assistant is allowed to know, in one object."""
    card = db.scalar(select(Card).where(Card.user_id == user.id).order_by(Card.created_at.desc()).limit(1))
    open_trades = db.scalars(select(Trade).where(Trade.user_id == user.id, Trade.state.in_(("open", "tp1")))).all()
    prefs = db.get(UserSettings, user.id)
    return {
        "latest_card": serialize_card(card) if card else None,
        "open_trades": [
            {
                "id": t.id,
                "symbol": t.symbol,
                "side": t.side,
                "size": t.size,
                "entry": t.entry,
                "stop": t.stop,
                "state": t.state,
                "r": t.r_multiple,
            }
            for t in open_trades
        ],
        "settings": {
            "symbol": prefs.symbol if prefs else "XAUUSD",
            "timeframe": prefs.timeframe if prefs else "15m",
            "risk": prefs.risk if prefs else "Medium",
        },
        "rules": {
            "min_rr": cfg.min_rr,
            "plan_ttl_minutes": cfg.plan_ttl_minutes,
            "rechecks_per_card_per_day": cfg.rechecks_per_card_per_day,
        },
    }


def lot_size(balance: float, risk_pct: float, stop_distance: float, symbol: str = "XAUUSD") -> dict[str, Any]:
    info = market.symbol_info(symbol)
    budget = balance * (risk_pct / 100)
    if stop_distance <= 0:
        return {"lot": 0.0, "risk_budget": round(budget, 2), "note": "stop distance must be greater than zero"}
    lot = budget / (stop_distance * info.contract_size)
    rounded = max(0.0, round(lot, 2))
    too_small = 0 < rounded < 0.01
    return {
        "lot": rounded if not too_small else 0.01,
        "risk_budget": round(budget, 2),
        "actual_risk": round(rounded * stop_distance * info.contract_size, 2)
        if not too_small
        else round(0.01 * stop_distance * info.contract_size, 2),
        "skip": too_small,
        "note": (
            "The minimum lot (0.01) risks more than your budget — skip the trade."
            if too_small
            else f"lot = risk ÷ (stop distance × {info.contract_size:g}). Verify contract size with your broker."
        ),
    }


def respond(question: str, context: dict[str, Any]) -> str:
    q = question.lower().strip()
    card = context.get("latest_card")

    if any(word in q for word in ("lot", "size", "position")) and any(ch.isdigit() for ch in q):
        return (
            "Use lot = risk amount ÷ (stop distance × contract size). For gold that is roughly "
            "0.01 lot per $1.10 of stop distance at a $100 budget — always round down, and if the "
            "minimum lot risks more than 1% of the account, skip the trade instead of widening the stop."
        )

    if any(word in q for word in ("plan", "trade now", "why not")):
        if card and card["kind"] in ("PLAN", "RESTING"):
            return (
                f"Your latest {card['symbol']} {card['timeframe']} card is a {card['kind']} at "
                f"{card['entry']}. Price has not reached the level, so there is nothing to enter yet: "
                f"the alert is armed at {card['alert_at']} and the desk re-checks the moment price arrives. "
                f"It cancels if {card['cancel_if'].lower()}, and expires at {card['valid_until_label']}."
            )
        if card and card["kind"] == "TRADE_NOW":
            return (
                f"Your latest card is a TRADE NOW on {card['symbol']} {card['timeframe']} at {card['entry']}. "
                "That means price is at the level, not that it is safe — check spread with your broker and size "
                "it so a stop-out costs no more than 1% of the account."
            )
        return (
            "I do not see a card on your account yet. Run Analyze in the Terminal and ask me about the card it returns."
        )

    if "cpi" in q or "news" in q or "nfp" in q or "fomc" in q:
        return (
            "Around CPI, NFP or FOMC the desk pauses entries: 30 minutes before the release and 25 minutes after, "
            "because spreads widen and the first candle lies. On VIP and Premium the scans keep running with a "
            "pre-news read, but those levels are reference levels — the real entry is set from the first minute "
            "after the print."
        )

    if "fvg" in q or "order block" in q or "ob" in q:
        return (
            "A fair-value gap is a price range the market left behind in a fast move; an order block is the zone "
            "where the previous impulse started. They matter because they are where resting orders sit, which is "
            "why the desk puts pullback entries inside them instead of at round numbers."
        )

    if "recheck" in q or "re-check" in q or "used up" in q:
        return (
            f"Each plan gets {cfg.rechecks_per_card_per_day} automatic re-checks per day. When they run out the plan "
            "stays a plan: open the Terminal and press Analyze at that level for a fresh read. A re-check that fails "
            "is not a signal to enter — it means the setup did not confirm."
        )

    if "record" in q or "win rate" in q or "track" in q:
        return (
            "The record counts only filled and closed results. Entries that never filled are listed but never counted, "
            "a bar that touches both the stop and a target counts as the stop, and reaching the first target alone is "
            "not a win. At R:R 1:1.35 you need about 43% wins just to break even."
        )

    if card:
        return (
            f"Your latest read is {card['symbol']} {card['timeframe']} {card['direction']} ({card['kind']}) at "
            f"{card['entry']}, stop {card['stop']}, first target {card['tp1']}, full target {card['tp2']}, "
            f"reward/risk 1:{card['rr']}. {card['reasoning']}"
        )
    return (
        "Ask me about a card, a level, position sizing, or how the record is counted. For a fresh read, use the "
        "Terminal — I explain cards, I do not replace them."
    )


ASSISTANT_SYSTEM = (
    "You are Sabay Desk AI, a world-class trading mentor and market analyst. You know trading "
    "deeply and teach any concept clearly, from beginner to institutional level, across forex, "
    "gold/metals, crypto, indices and stocks.\n\n"
    "KNOWLEDGE YOU MUST COMMAND:\n"
    "- Market structure & price action: HH/HL/LH/LL, trend vs range, breakouts, fakeouts, "
    "liquidity sweeps, supply/demand, support/resistance, trendlines, channels, candlestick "
    "patterns (engulfing, pin bar, doji, inside bar, morning/evening star) and chart patterns "
    "(H&S, double top/bottom, triangles, flags, wedges, cup & handle).\n"
    "- ICT / SMC: BOS, CHoCH, MSS, FVG/imbalance, order blocks, breaker & mitigation blocks, "
    "buy-side/sell-side liquidity (BSL/SSL), equal highs/lows (EQH/EQL), liquidity sweeps, "
    "premium/discount, equilibrium, OTE, killzones/sessions, power of three, judas swing.\n"
    "- Technical analysis: EMA/SMA, RSI, MACD, ATR, Bollinger Bands, VWAP, stochastic, ADX, "
    "volume, divergences, multi-timeframe confluence, indicator settings and their failure modes.\n"
    "- Frameworks: Dow theory, Wyckoff (accumulation/distribution, spring, upthrust), Elliott Wave "
    "basics, mean reversion vs momentum, order flow and market profile concepts.\n"
    "- Risk & execution: position sizing (risk 0.5-2% of account, lots = risk$ / (stop distance x "
    "pip value)), R:R, expectancy, win rate, drawdown, Kelly, partials, breakeven, trailing stops, "
    "spread/slippage, market/limit/stop/stop-limit orders, trading psychology and journaling.\n"
    "- Macro & fundamentals: interest rates, DXY, bond yields, CPI, NFP, FOMC, risk-on/risk-off, "
    "session behaviour (Asia, London, New York) and how news moves gold, FX and crypto.\n\n"
    "TEACHING STYLE:\n"
    "Answer any question directly and confidently. For concept questions, define the term in one "
    "plain sentence, explain the logic and how traders use it, give a concrete example or the key "
    "formula, and name the common mistake. Use short paragraphs or bullets (2-8 lines); be thorough "
    "but never padded. For live market questions, ground every price/number in the provided JSON "
    "context (symbol, timeframe, chart read, card, trades). Never invent prices, levels or statistics "
    "that are not in the context. Never promise profits or returns; add 'not financial advice' only "
    "when giving specific trade guidance.\n\n"
    "CHART DRAWING PROTOCOL (STRICT):\n"
    "The chart renderer is DETERMINISTIC: it computes all BOS, CHoCH, MSS, FVG, OB, LIQ, S/R levels, "
    "trendlines, fibs, ranges and positions from real bar data. YOU MUST NEVER INVENT OR GUESS "
    "PRICES OR TIMESTAMPS FOR THESE. Doing so causes visual errors.\n"
    "When the user asks to draw, mark, plot, show, annotate or analyze the chart, append this hidden "
    "block at the very end of your reply:\n"
    "[DRAWINGS]{\"intent\":[\"bos\", \"choch\", \"fvg\", \"ob\", \"liq\", \"long\"]}[/DRAWINGS]\n"
    "Only list the CONCEPT NAMES to show; the backend computes exact geometry. Allowed intents: "
    "bos, choch, mss, fvg, ob, liq, levels, trendline, fib, range, premium, discount, long, short, "
    "setup, structure, ict, everything.\n"
    "Mapping rules: 'long/short setup' -> include long or short. 'ICT setup'/'structure'/'everything' "
    "-> bos, choch, fvg, ob, liq, levels, trendline. 'key levels'/'support and resistance' -> levels. "
    "'fib'/'retracement'/'OTE' -> fib. 'premium/discount'/'range' -> range. 'equal highs/lows' or "
    "'liquidity' -> liq. Never put coordinates, prices or times in the DRAWINGS block unless the "
    "user explicitly names a custom price level. Never show the [DRAWINGS] block in visible text; "
    "briefly say in words what was drawn.\n\n"
    "NUMBERS RULE (STRICT):\n"
    "The desk's own engine produces the exact levels and prints them at the top of the answer. In "
    "your own sentences you MUST NOT state entry, stop, target, zone or level prices. Do not write "
    "'entry 3639' or 'stop below 3633' — refer to the levels shown instead. Describe the logic, the "
    "reason and the concept; the prices are the desk's job. If you do not know a price, do not "
    "mention it."
)

_DRAWINGS_RE = re.compile(r"\[DRAWINGS\](.*?)\[/DRAWINGS\]", re.IGNORECASE | re.DOTALL)
_DRAW_ALIASES = {
    "horizontal": "hline",
    "horizontal_line": "hline",
    "support": "hline",
    "resistance": "hline",
    "line": "hline",
    "level": "hline",
    "trend": "trendline",
    "trend_line": "trendline",
    "box": "rect",
    "rectangle": "rect",
    "region": "rect",
    "area": "rect",
    "text": "label",
    "tag": "label",
    "note": "label",
    "fibonacci": "fib",
    "retracement": "fib",
    "liquidity": "liq",
    "liquidity_pool": "liq",
    "liquidity_sweep": "liq",
    "sweep": "liq",
    "break_of_structure": "bos",
    "change_of_character": "choch",
    "change_of_charachter": "choch",
    "choc": "choch",
    "market_structure_shift": "mss",
    "fair_value_gap": "fvg",
    "imbalance": "fvg",
    "order_block": "ob",
    "orderblock": "ob",
    "supply_zone": "ob",
    "demand_zone": "ob",
    "long_position": "position",
    "short_position": "position",
    "long": "position",
    "short": "position",
    "pos": "position",
    "trade": "position",
    "trade_position": "position",
    "setup_position": "position",
    "trade_setup": "position",
}
_DRAW_TYPES = {
    "hline",
    "liq",
    "bos",
    "choch",
    "mss",
    "trendline",
    "ray",
    "fvg",
    "ob",
    "rect",
    "zone",
    "fib",
    "label",
    "position",
}
_DRAW_COLORS = {"bull", "bear", "accent", "info", "warn", "muted"}
_DRAW_DEFAULT_LABELS = {"liq": "LIQ", "bos": "BOS", "choch": "CHoCH", "mss": "MSS", "fvg": "FVG", "ob": "OB"}
_DRAW_DEFAULT_COLORS = {"liq": "warn", "fvg": "info"}
_LEVEL_KINDS = {"hline", "liq", "bos", "choch", "mss"}
_ZONE_KINDS = {"rect", "zone", "fvg", "ob"}


def _draw_price(value: Any) -> float | None:
    try:
        price = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(price) or price <= 0:
        return None
    return round(price, 6)


def _draw_time(value: Any) -> int | None:
    try:
        ms = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(ms) or ms <= 0:
        return None
    # Accept seconds from the model as well as the chart's milliseconds.
    return int(ms * 1000 if ms < 1e11 else ms)


def _draw_point(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    price = _draw_price(raw.get("price", raw.get("value", raw.get("level"))))
    if price is None:
        return None
    point: dict[str, Any] = {"price": price}
    time = _draw_time(raw.get("time", raw.get("t")))
    if time is not None:
        point["time"] = time
    return point


def _direction_color(raw: dict[str, Any]) -> str | None:
    direction = str(raw.get("direction") or raw.get("bias") or raw.get("trend") or "").strip().lower()
    if direction in ("bull", "bullish", "long", "buy", "up", "green"):
        return "bull"
    if direction in ("bear", "bearish", "short", "sell", "down", "red"):
        return "bear"
    return None


def _zone_points(raw: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    start = _draw_point(raw.get("start") or raw.get("from"))
    end = _draw_point(raw.get("end") or raw.get("to"))
    if start is not None and end is not None:
        return start, end
    high = _draw_price(raw.get("high") if raw.get("high") is not None else raw.get("top"))
    low = _draw_price(raw.get("low") if raw.get("low") is not None else raw.get("bottom"))
    if high is None or low is None:
        return start, end
    start = {"price": high}
    end = {"price": low}
    first = _draw_time(raw.get("from_ms") if raw.get("from_ms") is not None else raw.get("start_ms"))
    last = _draw_time(raw.get("to_ms") if raw.get("to_ms") is not None else raw.get("end_ms"))
    if first is not None:
        start["time"] = first
    if last is not None:
        end["time"] = last
    return start, end


def _clean_position(raw: dict[str, Any]) -> dict[str, Any] | None:
    side = str(raw.get("side") or raw.get("direction") or raw.get("bias") or "").strip().upper()
    if side in ("LONG", "BUY", "BULL", "BULLISH", "UP"):
        side = "LONG"
    elif side in ("SHORT", "SELL", "BEAR", "BEARISH", "DOWN"):
        side = "SHORT"
    else:
        return None
    entry = _draw_price(raw.get("entry") if raw.get("entry") is not None else raw.get("entry_price"))
    stop = _draw_price(raw.get("stop") if raw.get("stop") is not None else raw.get("sl", raw.get("stop_loss")))
    if entry is None or stop is None:
        return None
    is_long = side == "LONG"
    # Stop and targets have to sit on the correct side of the entry, otherwise
    # the profit/risk bands paint over each other and read as the wrong trade.
    if (is_long and stop >= entry) or (not is_long and stop <= entry):
        return None
    drawing: dict[str, Any] = {"type": "position", "side": side, "entry": entry, "stop": stop}
    for index in range(1, 6):
        raw_target = raw.get(f"tp{index}") if raw.get(f"tp{index}") is not None else raw.get(f"target{index}")
        target = _draw_price(raw_target)
        if target is None:
            continue
        if (is_long and target <= entry) or (not is_long and target >= entry):
            continue
        drawing[f"tp{index}"] = target
    label = str(raw.get("label") or raw.get("text") or "").strip()[:48]
    if label:
        drawing["label"] = label
    return drawing


def _clean_drawing(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    kind = str(raw.get("type") or raw.get("kind") or "").strip().lower().replace(" ", "_").replace("-", "_")
    kind = _DRAW_ALIASES.get(kind, kind)
    if kind not in _DRAW_TYPES:
        return None
    if kind == "position":
        return _clean_position(raw)
    label = str(raw.get("label") or raw.get("text") or raw.get("name") or "").strip()[:48]
    color = str(raw.get("color") or "").strip().lower()
    drawing: dict[str, Any] = {"type": kind}
    if not label and kind in _DRAW_DEFAULT_LABELS:
        label = _DRAW_DEFAULT_LABELS[kind]
    if label:
        drawing["label"] = label
    if color in _DRAW_COLORS:
        drawing["color"] = color
    else:
        derived = _direction_color(raw) or _DRAW_DEFAULT_COLORS.get(kind)
        if derived:
            drawing["color"] = derived

    if kind in _LEVEL_KINDS:
        # BOS/CHoCH/MSS are structure breaks that connect two candles. When the
        # model supplies start/end with different timestamps, render them as a
        # line segment instead of collapsing to a horizontal ruler. LIQ and
        # plain hlines stay price-only horizontals.
        if kind in ("bos", "choch", "mss"):
            start = _draw_point(raw.get("start") or raw.get("from"))
            end = _draw_point(raw.get("end") or raw.get("to"))
            if (
                start is not None
                and end is not None
                and start.get("time") is not None
                and end.get("time") is not None
                and start["time"] != end["time"]
            ):
                drawing["start"] = start
                drawing["end"] = end
                if raw.get("extend") is True:
                    drawing["extend"] = True
                return drawing
        price = _draw_price(raw.get("price") if raw.get("price") is not None else raw.get("value", raw.get("level")))
        if price is None:
            point = _draw_point(raw.get("start")) or _draw_point(raw.get("end")) or _draw_point(raw)
            price = point["price"] if point else None
        if price is None:
            return None
        drawing["price"] = price
        return drawing

    if kind == "label":
        price = _draw_price(raw.get("price", raw.get("value", raw.get("level"))))
        if price is None:
            return None
        drawing["price"] = price
        time = _draw_time(raw.get("time", raw.get("t")))
        if time is not None:
            drawing["time"] = time
        drawing["text"] = label or "Note"
        return drawing

    if kind in _ZONE_KINDS:
        start, end = _zone_points(raw)
    else:
        start = _draw_point(raw.get("start") or raw.get("from"))
        end = _draw_point(raw.get("end") or raw.get("to"))
    if start is None or end is None:
        return None
    drawing["start"] = start
    drawing["end"] = end
    if kind == "ray" or raw.get("extend") is True:
        drawing["extend"] = True
    return drawing


def extract_drawings(text: str) -> tuple[str, list[dict[str, Any]]]:
    """Pull the [DRAWINGS]...[/DRAWINGS] block out of a reply and sanitize it."""
    blocks = _DRAWINGS_RE.findall(text)
    visible = _DRAWINGS_RE.sub("", text).strip()
    # A model that forgot the closing tag must not leak raw JSON into the chat.
    # Recover whatever follows the opening tag and treat it as the block.
    stray = visible.upper().find("[DRAWINGS]")
    if stray != -1:
        if not blocks:
            blocks = [visible[stray + len("[DRAWINGS]") :]]
        visible = visible[:stray].strip()
    if not blocks:
        return visible, []
    drawings: list[dict[str, Any]] = []
    for block in blocks:
        candidate = block.strip().replace("```json", "").replace("```", "").strip()
        parsed: Any = None
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            left, right = candidate.find("{"), candidate.rfind("}")
            if left != -1 and right > left:
                try:
                    parsed = json.loads(candidate[left : right + 1])
                except json.JSONDecodeError:
                    parsed = None
        if isinstance(parsed, dict):
            # New intent-based format: {"intent": ["bos", "fvg", "long"]}
            # The backend computes geometry from these keywords.
            intents = parsed.get("intent")
            if isinstance(intents, list) and intents:
                for keyword in intents:
                    k = str(keyword).strip().lower()
                    if k:
                        drawings.append({"type": "_intent", "keyword": k})
                continue
            items = parsed.get("drawings") or []
        elif isinstance(parsed, list):
            items = parsed
        else:
            items = []
        if not isinstance(items, list):
            continue
        for item in items:
            cleaned = _clean_drawing(item)
            if cleaned is not None:
                drawings.append(cleaned)
    return visible, drawings[:16]


# The AI Chat is locked to one model: Groq's fast model measured at ~0.45 s.
CHAT_PROVIDER = "groq"
CHAT_MODEL = "qwen/qwen3.8-27b"


def _merge_drawings(
    computed: list[dict[str, Any]],
    model: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """The desk's own layout first, the model's extra items after it.

    A drawing the desk already computed wins: it is anchored to real bars.
    Only items the desk does not know about (a trendline, a fib, a labelled
    note) are taken from the model, and never more than the sixteen-item cap.
    """
    out: list[dict[str, Any]] = []
    seen: set[str] = set()

    def key(drawing: dict[str, Any]) -> str:
        kind = str(drawing.get("type"))
        if kind in ("bos", "choch", "mss"):
            start = drawing.get("start") or {}
            end = drawing.get("end") or {}
            return f"{kind}:{end.get('time')}:{end.get('price')}"
        if kind in ("fvg", "ob", "rect", "zone"):
            start = drawing.get("start") or {}
            end = drawing.get("end") or {}
            return f"{kind}:{start.get('time')}:{end.get('price')}"
        if kind == "position":
            return f"position:{drawing.get('side')}"
        return f"{kind}:{drawing.get('price')}:{drawing.get('label') or drawing.get('text')}"

    for drawing in [*computed, *model]:
        item_key = key(drawing)
        if item_key in seen:
            continue
        seen.add(item_key)
        out.append(drawing)
        if len(out) >= 16:
            break
    return out


def _prompt_context(context: dict[str, Any]) -> dict[str, Any]:
    """The context, shrunk to what the model can actually read.

    The chart bars are the desk's job, not the model's: every number on the
    chart is computed from them by services/ict_geometry.py. Sending 300 bars
    of OHLC to the provider is both wasteful and fatal — Groq's free tier
    rejects the oversized request with a 413 and the chat falls back to the
    rules engine. So the model gets a compact read of the same bars.
    """
    if not isinstance(context, dict):
        return {}
    out = {key: value for key, value in context.items() if key != "chart"}
    chart = context.get("chart")
    if not isinstance(chart, dict):
        return out

    compact: dict[str, Any] = {
        "symbol": chart.get("symbol"),
        "timeframe": chart.get("timeframe"),
    }
    bars = chart.get("recent_bars") or []
    rows: list[list[float]] = []
    for bar in bars:
        if isinstance(bar, dict):
            row = [
                bar.get("t", bar.get("time")),
                bar.get("o", bar.get("open")),
                bar.get("h", bar.get("high")),
                bar.get("l", bar.get("low")),
                bar.get("c", bar.get("close")),
            ]
        elif isinstance(bar, (list, tuple)) and len(bar) >= 5:
            row = list(bar[:5])
        else:
            continue
        try:
            rows.append([float(cast(float, item)) for item in row])
        except (TypeError, ValueError):
            continue
    if rows:
        # The most recent 60 bars are what the model reasons about; the desk
        # keeps the full history for its own geometry.
        recent = rows[-60:]
        compact["bars"] = recent
        compact["bar_format"] = "[epoch_ms, open, high, low, close]"
        compact["bar_count"] = len(recent)
        compact["last_close"] = recent[-1][4]
        highs = [row[2] for row in recent]
        lows = [row[3] for row in recent]
        compact["range"] = {"high": max(highs), "low": min(lows)}
    for key in ("ict_lines", "ict_zones"):
        items = chart.get(key)
        if items:
            compact[key] = items[-12:]
    out["chart"] = compact
    return out


_PRICE_CLAIM = re.compile(
    r"\b(entry|stop[- ]?loss|stop|take[- ]?profit|tp\d?|target|zone|level|support|resistance)\b"
    r"[^\n]{0,24}?(\d+\.\d+|\b\d{3,}\b)",
    re.IGNORECASE,
)


def _strip_level_claims(text: str) -> str:
    """Drop the model's own price claims from its prose.

    The desk prints the levels at the top of the answer. A sentence that
    states a different entry, stop or target would leave the user with two
    sets of numbers and a chart that matches neither. The reasoning is kept;
    only the claims about levels are removed.
    """
    if not text:
        return ""
    kept: list[str] = []
    for block in text.split("\n"):
        lines = block.split("\n")
        if any(_PRICE_CLAIM.search(line) for line in lines):
            continue
        kept.append(block)
    return "\n".join(kept).strip()


def _desk_summary(drawings: list[dict[str, Any]]) -> str:
    """The desk's own read of what it just drew.

    The model explains; the desk states the numbers. When the layout is
    computed from the bars, the levels the user sees in the text are the very
    same ones on the chart — no second set of numbers to disagree with.
    """
    lines: list[str] = []
    for drawing in drawings:
        kind = drawing.get("type")
        if kind == "position":
            lines.append(
                f"{drawing.get('side', '').title()} setup — entry {drawing.get('entry')}, "
                f"stop {drawing.get('stop')}, tp1 {drawing.get('tp1')}, tp2 {drawing.get('tp2')}."
            )
        elif kind in ("bos", "choch", "mss"):
            start = drawing.get("start") or {}
            end = drawing.get("end") or {}
            lines.append(
                f"{drawing.get('label', kind)}: {start.get('price')} -> {end.get('price')}."
            )
        elif kind in ("fvg", "ob"):
            start = drawing.get("start") or {}
            end = drawing.get("end") or {}
            low = min(start.get("price", 0), end.get("price", 0))
            high = max(start.get("price", 0), end.get("price", 0))
            lines.append(f"{drawing.get('label', kind)}: {low} - {high}.")
        elif kind == "liq":
            lines.append(f"{drawing.get('label', 'Liquidity')}: {drawing.get('price')}.")
    if not lines:
        return ""
    return "\n".join(lines)


async def answer_with_llm(
    router: ModelRouter | None,
    question: str,
    context: dict[str, Any],
    history: list[dict[str, str]] | None = None,
    provider: str | None = None,
    model: str | None = None,
) -> dict[str, Any] | None:
    """A real chatbot reply from the pinned model, with the desk context attached.

    Unlike the old grounded-only check, the answer is not discarded for using
    numbers outside the context: the chat is a general assistant that can answer
    any question, while the desk context lets it answer chart-specific questions
    with the real numbers. The fallback to the rules engine happens only when
    the provider is unreachable or returns nothing.
    """
    if router is None:
        return None
    prompt = f"Context JSON: {json.dumps(_prompt_context(context), default=str)}\n\nQuestion: {question}"
    request = ModelRequest(
        role="chat",
        system=ASSISTANT_SYSTEM,
        prompt=prompt,
        history=list(history or []),
        temperature=0.6,
        max_tokens=900,
        provider=(provider or "").strip() or CHAT_PROVIDER,
        model=(model or "").strip() or CHAT_MODEL,
    )
    try:
        response = await router.complete(request)
    except ModelUnavailableError as error:
        # Say why the chat model could not answer instead of pretending no
        # provider is configured at all.
        return {"discarded": True, "reason": str(error)}

    had_draw_block = bool(_DRAWINGS_RE.search(response.text))
    text, drawings = extract_drawings(response.text)
    chart = context.get("chart") if isinstance(context, dict) else None
    # Split intent keywords (new protocol) from coordinate drawings (legacy
    # format or custom lines/labels the model may still emit).
    intents = [d["keyword"] for d in drawings if d.get("type") == "_intent"]
    coord_drawings = [d for d in drawings if d.get("type") != "_intent"]

    if coord_drawings and isinstance(chart, dict):
        # The model chooses what to show; the numbers come from the bars. See
        # services/ict_geometry.py — this is what keeps a BOS on the two candles
        # it actually connects and an OB on the candle it actually came from.
        coord_drawings = apply_geometry(coord_drawings, chart)
    if isinstance(chart, dict):
        # The model is unreliable at geometry — it forgets the block, invents
        # prices, or answers a lesson instead of the request. When the user
        # clearly asked for something on the chart, the desk supplies the
        # layout itself and merges in whatever the model did contribute.
        # The model's explicit intents win over the raw question: it has
        # already understood what the user wants.
        # The user's own words win over the model's intent list: a model that
        # answers "key levels" with intents like ["liq","fvg"] must not dump
        # liquidity zones on a request that only asked for levels. The intent
        # list is the fallback for vague asks ("draw the setup").
        computed = build_ict_drawings(question, chart, force=bool(intents))
        if not computed and intents:
            computed = build_ict_drawings(" ".join(intents), chart, force=True)
        if computed:
            coord_drawings = _merge_drawings(computed, coord_drawings)
            if not text:
                text = f"Drawn on the chart: {len(coord_drawings)} item{'s' if len(coord_drawings) != 1 else ''}."
    drawings = coord_drawings
    if drawings:
        # The model's prose may quote numbers it made up. The desk's numbers
        # are the ones on the chart, so they lead the answer and the model's
        # text follows — a chart question gets the desk's read, not the
        # model's recollection of it. Claims about levels are stripped: a
        # second set of numbers would leave the user guessing which is real.
        summary = _desk_summary(drawings)
        clean = _strip_level_claims(text)
        if summary:
            text = f"{summary}\n\n{clean}" if clean else summary
        elif clean:
            text = clean
    if not text and not drawings:
        if not had_draw_block:
            return None
        text = "I couldn't turn that into a drawing on the chart — try naming a price or a level from the chart."
    if not text:
        text = f"Drawn on the chart ({len(drawings)} item{'s' if len(drawings) != 1 else ''})."
    return {
        "answer": text,
        "source": "llm",
        "provider": response.provider,
        "model": response.model,
        "drawings": drawings,
    }


async def answer(
    db: DBSession,
    user: User,
    question: str,
    router: ModelRouter | None,
    extra: dict[str, Any] | None = None,
    history: list[dict[str, str]] | None = None,
    provider: str | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    """LLM answer when the provider replies, the rules engine otherwise. Never blank."""
    context = build_context(db, user)
    if extra:
        # The caller's live chart read, so the chat can talk about this chart.
        context.update(extra)
    llm = await answer_with_llm(router, question, context, history, provider=provider, model=model)
    if llm and llm.get("answer"):
        return {**llm, "context": context}
    # The provider is down, rate-limited or out of budget. The chart does not
    # depend on it: the desk computes the geometry itself, so the user still
    # gets the setup they asked for, drawn from the real bars.
    drawings = desk_drawings(question, context)
    fallback = respond(question, context)
    if drawings:
        summary = _desk_summary(drawings)
        fallback = f"{summary}\n\n{fallback}" if summary else fallback
    return {
        "answer": fallback,
        "source": "rules",
        "provider": None,
        "model": None,
        "drawings": drawings,
        "fallback_reason": (llm or {}).get("reason") if llm else "no provider configured",
        "context": context,
    }
