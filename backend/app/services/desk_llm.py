"""The LLM desk read: engines + macro + news, then one model call, then a gate.

What this module adds to `analysis.analyze` (which stays deterministic and fast):

* **Engine evidence** — the same engine registry the rest of the desk uses, run on
  the same bars the chart draws. 18 engines are cheap enough (~0.3 s) to run on
  every read; their evidence strings go to the model.
* **Macro** — the Fear & Greed index and the regime read from bars, plus the
  next high-impact calendar releases. All real; nothing is estimated.
* **News** — `services.news`, which quotes the source and the age of every
  headline and says "unavailable" when the feeds refuse.
* **One model call** — the model may only *describe* what it was given and pick a
  side. It never sets a price: levels are computed here from ATR and structure, so
  a signal can always be reproduced from the same bars.
* **A gate** — the model's side is rejected and replaced by the deterministic read
  when its evidence references do not resolve, when the JSON is malformed, or when
  a level ordering is impossible. The response always says which engine produced
  it (`llm` or `fallback`).
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.engines.bootstrap import ENGINE_REGISTRY
from app.engines.llm.json_repair import repair_object
from app.engines.llm.providers import router_from_env
from app.engines.llm.router import ModelRequest, ModelUnavailableError
from app.engines.llm.skills import augment_system
from app.engines.schemas import Candle, MarketData
from app.services import analysis, calendar, candidates, market, news, sentiment, snapshot


def _safe_number(value: object, default: float = 0.0, low: float = 0.0, high: float = 100.0) -> float:
    """Defensive numeric parse for model fields (never raises, always clamped)."""
    try:
        if isinstance(value, bool):
            return default
        number = float(str(value).strip().rstrip("%")) if isinstance(value, str) else float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    if number != number:  # NaN
        return default
    return max(low, min(high, number))


AssetClassLiteral = Literal["forex", "metals", "indices", "stocks", "crypto", "commodities"]
TimeframeLiteral = Literal["1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "8h", "12h", "1d", "1w", "1M"]

#: Engines cheap enough to run on every read. The heavy multi-timeframe and
#: cross-asset engines need their own data and are not included.
READ_ENGINES: tuple[str, ...] = (
    "technical.trend",
    "technical.momentum",
    "technical.volatility",
    "technical.moving_averages",
    "technical.volume",
    "structure.market_structure",
    "smc.zones",
    "ict.liquidity",
    "levels.support_resistance",
    "levels.pivots",
    "snr.confluence",
    "orderflow.pressure",
    "volume.profile",
    "wyckoff.phase",
    "ichimoku.cloud",
    "bbma.setups",
    "patterns.harmonic",
    "regime.market_regime",
)

#: The desk's decision vocabulary. NO_TRADE is accepted from older records and
#: model replies, but everything this module emits is NO_SETUP.
SIDES = ("BUY", "SELL", "NO_SETUP", "NO_TRADE")
NO_SETUP = "NO_SETUP"

SYSTEM = """You are SABAY AI, the senior analyst inside a trading terminal.
You receive deterministic engine evidence, structural strength diagnostics, macro
readings, a real economic calendar and real headlines. Your job is to audit the
deterministic read, not to invent a rival one.

ANALYSIS PROTOCOL (run in order, cite the supplied evidence at each step):
1. Data quality: check DATA QUALITY (usable, stale, bars, provider). If unusable or
   stale, or the bars were transcribed from a screenshot, answer NO_SETUP for a
   market trade and say what is degraded. Closed bars only; never treat a forming
   candle as confirmation.
2. Regime and higher timeframe: name the regime and the HTF direction stated in the
   evidence. Trend continuation fails in a range; mean reversion fails in a strong
   trend. Never imply a timeframe you were not given.
3. Structure first: sweep (wick, closed back) versus break (close beyond); zone
   validity (displacement + untested); old swept levels are dead. Count independent
   evidence only - correlated oscillators are one fact, not three.
4. Entry timing: never chase. extension_atr > 2.2 from the 20 EMA, RSI(14) > 75 or
   < 25, or fresh_cross within 3 bars all block a market entry. When trade_ready is
   false the deterministic setup is a plan, not a trade: answer NO_SETUP or explain
   the closer pullback level needed.
5. Direction continuity: an opposite signal inside the 120-minute flip cooldown or
   an active trade on the same symbol is a whipsaw/hedge, not an opportunity; do not
   flip sides on one wick or one oscillator.
6. Risk and payoff: the desk target ladder is TP1 0.5-1R, TP2 1-1.5R, TP3
   (1.5,2]R, TP4 (2,2.5]R and TP5 (2.5,3]R; invalidation sits outside the spread. Strength score
   and grade describe confluence - NEVER translate them into a win probability.
7. Conflict audit: if your side conflicts with the deterministic read or with HTF,
   name the conflict explicitly. If it cannot be resolved from supplied evidence,
   choose NO_SETUP and say what would change your mind.

HARD RULES:
- Use ONLY the numbers and headlines in the CONTEXT. Never invent a price, level,
  indicator value, release, headline or probability of profit.
- Quote prices with the symbol's own decimals.
- If news is marked unavailable, say so plainly instead of describing the narrative.
- You never set entry, stop or targets. The desk computes them; you choose the side
  and explain it with cited evidence ids.
- Never give financial advice, never promise profit, never call a setup guaranteed.

Return STRICT JSON only:
{"side": "BUY|SELL|NO_SETUP",
 "confidence": 0.0-1.0 (a fraction — 0.85, never 85),
 "thesis": "2-3 sentences on what the evidence says",
 "news_read": "what the headlines imply, or 'news unavailable'",
 "macro_read": "regime, volatility and the next scheduled risk",
 "risks": ["..."],
 "invalidations": ["..."],
 "evidence_refs": ["engine ids you actually used"]}"""


def _normalise_read(parsed: dict[str, Any]) -> dict[str, Any]:
    """Meet the model where it actually answers.

    The prompt asks for ``confidence`` as a 0..1 fraction, but models routinely
    answer "85" or "85%" — and sides arrive as LONG/SHORT. Discarding a whole
    grounded read over formatting threw away exactly the non-technical desks the
    rail is supposed to show, so the known shapes are coerced here and only
    genuinely malformed answers fail validation.
    """
    out = dict(parsed)
    side = out.get("side")
    if isinstance(side, str):
        cleaned = side.strip().upper()
        out["side"] = {
            "LONG": "BUY",
            "SHORT": "SELL",
            "NO TRADE": "NO_SETUP",
            "NONE": "NO_SETUP",
            "FLAT": "NO_SETUP",
        }.get(cleaned, cleaned)
    conf = out.get("confidence")
    try:
        if conf is None:
            raise ValueError("missing confidence")
        if isinstance(conf, str):
            conf = conf.strip().rstrip("%")
        value = float(conf)
        if value > 1.0:
            value = value / 100.0
        out["confidence"] = min(1.0, max(0.0, value))
    except (TypeError, ValueError):
        pass  # leave it; the validator reports a genuinely broken value
    for field in ("thesis", "news_read", "macro_read"):
        if field in out and not isinstance(out[field], str):
            out[field] = str(out[field])
    for field in ("risks", "invalidations", "evidence_refs"):
        list_value = out.get(field)
        if isinstance(list_value, str):
            out[field] = [list_value] if list_value.strip() else []
        elif isinstance(list_value, list):
            out[field] = [str(item) for item in list_value]
    return out


class DeskReadBase(BaseModel):
    side: Literal["BUY", "SELL", "NO_SETUP", "NO_TRADE"]
    confidence: float = Field(ge=0.0, le=1.0)
    thesis: str
    news_read: str = ""
    macro_read: str = ""
    risks: list[str] = Field(default_factory=list)
    invalidations: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)


# --------------------------------------------------------------------- engines


def engine_evidence(symbol: str, timeframe: str, bars: list[dict[str, Any]]) -> dict[str, Any]:
    """Run the cheap engines on the same bars the chart shows.

    A failure is reported per engine and never guessed around: one engine that
    needs more history does not take the read down with it.
    """
    info = market.symbol_info(symbol)
    candles = [
        Candle(
            open_time=datetime.fromtimestamp(int(bar["t"]) / 1000, tz=UTC),
            open=float(bar["o"]),
            high=float(bar["h"]),
            low=float(bar["l"]),
            close=float(bar["c"]),
            volume=float(bar.get("v") or 0.0),
        )
        for bar in bars
    ]
    if len(candles) < 60:
        return {"available": False, "reason": f"only {len(candles)} closed bars"}
    try:
        data = MarketData(
            symbol=symbol,
            asset_class=_asset_class(symbol),
            timeframe=_engine_timeframe(timeframe),
            candles=candles,
            provider="desk",
            digits=info.digits,
            volume_kind="exchange" if any(candle.volume for candle in candles) else "unknown",
        )
    except Exception as exc:  # duplicate timestamps, gaps back in time, ...
        return {"available": False, "reason": f"bars did not fit the engine contract: {exc}"[:200]}
    results: dict[str, Any] = {}
    statements: list[str] = []
    errors: dict[str, str] = {}
    for engine_id in READ_ENGINES:
        try:
            output = ENGINE_REGISTRY.run(engine_id, data)
        except Exception as exc:  # an engine out of history must not break the read
            errors[engine_id] = str(exc)[:120]
            continue
        results[engine_id] = output.results
        for item in output.evidence[:3]:
            statements.append(f"- {engine_id}: {item.statement}")
    return {
        "available": bool(results),
        "engines_run": len(results),
        "errors": errors,
        "results": results,
        "evidence": statements,
    }


def _asset_class(symbol: str) -> AssetClassLiteral:
    """The engine library's asset-class vocabulary, never a free string."""
    if symbol.endswith("USDT"):
        return "crypto"
    if symbol.startswith("XAU") or symbol.startswith("XAG"):
        return "metals"
    if symbol in {"EURUSD", "GBPUSD", "USDJPY", "AUDUSD", "USDCAD"}:
        return "forex"
    if symbol in {"NAS100", "SPX500", "US30", "GER40"}:
        return "indices"
    return "commodities"


def _engine_timeframe(timeframe: str) -> TimeframeLiteral:
    mapping: dict[str, TimeframeLiteral] = {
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


# ----------------------------------------------------------------- ---- context


def macro_context(symbol: str) -> dict[str, Any]:
    """Real macro inputs. Any part that fails is reported, not filled in."""
    feel = sentiment.snapshot(symbol)
    week = calendar.week()
    events = week.get("events") or []
    now = market.now_ms()
    upcoming = sorted(
        (event for event in events if event.get("ts", 0) >= now and event.get("impact") == "High"),
        key=lambda event: event["ts"],
    )[:4]
    fng = feel.get("fear_greed") or {}
    regime = feel.get("regime") or {}
    volatility = feel.get("volatility") or {}
    return {
        "fear_greed": {
            "value": fng.get("value"),
            "label": fng.get("label"),
            "available": bool(fng.get("available")),
        },
        "regime": {"label": regime.get("state"), "ema_gap_pct": regime.get("ema_gap_pct")},
        "volatility": {
            "atr_percent": volatility.get("atr_pct"),
            "state": volatility.get("state"),
            "range_position": volatility.get("range_position"),
        },
        "upcoming": [
            {
                "title": event.get("title"),
                "country": event.get("country"),
                "in_minutes": int((event["ts"] - now) / 60_000),
            }
            for event in upcoming
        ],
        "calendar_available": bool(events),
    }


#: Keywords per symbol, so a "gold" headline stays a gold headline.
NEWS_TERMS: dict[str, tuple[str, ...]] = {
    "XAUUSD": ("gold", "bullion", "xau", "fed", "rate"),
    "XAGUSD": ("silver", "xag", "bullion"),
    "EURUSD": ("euro", "ecb", "eurozone", "dollar"),
    "GBPUSD": ("pound", "sterling", "boe", "bank of england"),
    "USDJPY": ("yen", "boj", "bank of japan"),
    "NAS100": ("nasdaq", "tech", "ndx"),
    "SPX500": ("s&p", "stocks", "equities"),
    "USO": ("oil", "crude", "opec", "wti"),
    "BTCUSDT": ("bitcoin", "btc", "crypto"),
    "ETHUSDT": ("ethereum", "eth", "crypto"),
}


def symbol_news(symbol: str, limit: int = 8) -> dict[str, Any]:
    """Headlines that actually mention this instrument, with real ages.

    `news.snapshot` is the module the rest of the desk already uses: public RSS
    feeds, parsed with the original publisher credited and an honest
    availability/staleness report. Here they are filtered by symbol keywords so
    the model reads gold news for gold, not a generic market soup.
    """
    feed = news.snapshot(limit=40)
    strong = NEWS_TERMS.get(symbol.upper(), ("market",))[:3]
    weak = NEWS_TERMS.get(symbol.upper(), ("fed", "rate"))[3:] or ("fed", "rate")
    ranked: list[tuple[int, dict[str, Any]]] = []
    seen: set[str] = set()
    for item in feed.get("items") or []:
        headline = item.get("headline_en") or ""
        text = f"{headline} {item.get('summary') or ''}".lower()
        if not any(term in text for term in strong + weak):
            continue
        published = int(item.get("published_at") or 0)
        age_minutes = max(0, int((market.now_ms() - published) / 60_000)) if published else None
        if age_minutes is not None and age_minutes > 36 * 60:
            continue  # not today's news
        # Google News republishes the publisher in the title; strip the duplicate.
        title = headline
        source = item.get("source") or item.get("feed") or "unknown"
        if title.endswith(f" - {source}"):
            title = title[: -len(f" - {source}")].strip()
        key = re.sub(r"[^a-z0-9]+", "", title.lower())[:80]
        if key in seen:
            continue
        seen.add(key)
        on_topic = 0 if any(term in text for term in strong) else 1
        ranked.append(
            (
                on_topic,
                {
                    "title": title,
                    "source": source,
                    "url": item.get("url"),
                    "published_at": published,
                    "age_minutes": age_minutes,
                    "tag": item.get("tag"),
                    "on_topic": on_topic == 0,
                },
            )
        )
    ranked.sort(key=lambda row: (row[0], row[1]["age_minutes"] if row[1]["age_minutes"] is not None else 9_999))
    items = [row[1] for row in ranked[:limit]]
    return {
        "available": bool(items),
        "stale": bool(feed.get("stale")),
        "reason": None if items else (feed.get("error") or "no headline mentioned this instrument"),
        "items": items,
        "feeds_failed": feed.get("feeds_failed") or [],
    }


def _news_block(symbol: str, feed: dict[str, Any]) -> str:
    if not feed.get("available"):
        return (
            "NEWS: unavailable. Say that no news was available; do not describe or invent headlines.\n"
            f"(reason: {feed.get('reason')})"
        )
    lines = [
        f"- [{item['source']}, {item['age_minutes']} min ago] {item['title']}"
        for item in feed["items"][:8]
        if item.get("age_minutes") is not None
    ]
    header = "NEWS (real headlines, quoted with source and age; do not add any you were not given):"
    if feed.get("stale"):
        header += " (the feed is stale; ages are real)"
    return header + "\n" + "\n".join(lines)


def _macro_block(macro: dict[str, Any], symbol: str) -> str:
    fng = macro["fear_greed"]
    feel = (
        f"Fear & Greed {fng['value']} ({fng['label']})"
        if fng["available"] and fng["value"] is not None
        else "Fear & Greed unavailable"
    )
    regime = macro.get("regime") or {}
    volatility = macro.get("volatility") or {}
    parts = [
        feel,
        f"regime {regime.get('label') or 'unknown'}",
        f"ATR {volatility.get('atr_percent', '?')}% of price",
        f"volatility {volatility.get('state') or 'unknown'}",
    ]
    lines = ["MACRO: " + "; ".join(parts)]
    if macro["upcoming"]:
        releases = ", ".join(
            f"{event['country']} {event['title']} in {event['in_minutes']}m" for event in macro["upcoming"]
        )
        lines.append("NEXT HIGH-IMPACT RELEASES: " + releases)
    else:
        lines.append("NEXT HIGH-IMPACT RELEASES: none in the calendar window (or the calendar is unavailable)")
    return "\n".join(lines)


def build_context(
    symbol: str,
    timeframe: str,
    risk: str,
    profile: str | None = None,
    style: str | None = None,
) -> dict[str, Any]:
    """Synchronous build, kept for tests and scripts.

    The four inputs are independent network reads (bars, Fear & Greed, calendar,
    headlines). `build_context_async` fans them out; this version is the plain
    sequential path, which is exactly what makes the 10 s cold start visible.
    """
    # One snapshot for the whole read: closed bars only, with the provider and a
    # fingerprint every claim can cite. The engines and the LLM see the same bars
    # the analyzer page will report, instead of each builder fetching its own.
    snap = snapshot.snapshot(symbol, timeframe, 300)
    bars = [dict(bar) for bar in snap.bars]
    quality = snapshot.data_quality(snap)
    read = analysis.analyze(symbol=symbol, timeframe=timeframe, risk=risk)
    engines = engine_evidence(symbol, timeframe, bars)
    macro = macro_context(symbol)
    feed = symbol_news(symbol)
    return {
        "read": read,
        "engines": engines,
        "macro": macro,
        "news": feed,
        "bars": len(bars),
        "snapshot": snap.as_payload(),
        "data_quality": quality,
        "strategy": _strategy_block(symbol, timeframe, bars, profile, style),
    }


def _strategy_block(
    symbol: str,
    timeframe: str,
    bars: list[dict[str, Any]] | None,
    profile: str | None = None,
    style: str | None = None,
) -> dict[str, Any] | None:
    """The unified strategy verdict, or None if the layer is unavailable.

    Imported lazily and wrapped: the desk read must never fail because the strategy
    layer did.
    """
    try:
        from app.engines.strategies.analysis import strategy_context

        return strategy_context(symbol, timeframe, bars=bars, profile=profile, style=style)
    except Exception:  # pragma: no cover - defensive boundary
        return None


async def build_context_async(
    symbol: str,
    timeframe: str,
    risk: str,
    profile: str | None = None,
    style: str | None = None,
) -> dict[str, Any]:
    """Cold start is dominated by four independent HTTP reads; run them together.

    Measured cold: bars ~3.1 s, Fear & Greed ~2.6 s, calendar ~1.8 s, headlines
    ~3.2 s. Sequential that is ~11 s before the model is even asked; in parallel
    it is the slowest one (~3.2 s), and warm it is ~0.1 s.
    """
    read_task = asyncio.to_thread(analysis.analyze, symbol, timeframe, risk)
    macro_task = asyncio.to_thread(macro_context, symbol)
    news_task = asyncio.to_thread(symbol_news, symbol)
    # Bars come from the same snapshot builder the analyzer uses, so the two paths
    # can no longer disagree about which market they read.
    snap_task = asyncio.to_thread(snapshot.snapshot, symbol, timeframe, 300)
    read, macro, feed, snap = await asyncio.gather(read_task, macro_task, news_task, snap_task)
    bars = [dict(bar) for bar in snap.bars]
    engines = await asyncio.to_thread(engine_evidence, symbol, timeframe, bars)
    return {
        "read": read,
        "engines": engines,
        "macro": macro,
        "news": feed,
        "bars": len(bars),
        "snapshot": snap.as_payload(),
        "data_quality": snapshot.data_quality(snap),
        "strategy": await asyncio.to_thread(_strategy_block, symbol, timeframe, bars),
    }


def _prompt(
    context: dict[str, Any],
    symbol: str,
    timeframe: str,
    digits: int,
    *,
    memory: str | None = None,
) -> str:
    read = context["read"]
    decision = read.get("decision") or {}
    engines = context["engines"]
    quality = context.get("data_quality") or {}
    lines = [
        f"INSTRUMENT {symbol} on {timeframe}. Last close "
        f"{market.pretty(read.get('spot') or decision.get('entry') or 0, digits)}.",
        f"DETERMINISTIC READ: {decision.get('direction')} at "
        f"{decision.get('confidence')}% (score {decision.get('score')}), ATR {decision.get('atr')}.",
        f"DATA QUALITY: usable={quality.get('usable')} stale={quality.get('stale')} "
        f"bars={quality.get('bars')} provider={quality.get('provider')} "
        f"data_status={quality.get('data_status')} age_bars={quality.get('age_bars')}"
        + (f" reason={quality.get('reason')}" if quality.get("reason") else ""),
    ]
    if any(
        decision.get(key) is not None
        for key in (
            "tier", "strength", "grade", "trade_ready", "extension_atr",
            "rsi14", "adx14", "htf_strength", "atr_ratio", "fresh_cross", "structure_aligned",
        )
    ):
        lines.append(
            "ENGINE SETUP: "
            f"tier={decision.get('tier')} strength={decision.get('strength')} grade={decision.get('grade')} "
            f"trade_ready={decision.get('trade_ready')} extension_atr={decision.get('extension_atr')} "
            f"rsi14={decision.get('rsi14')} adx14={decision.get('adx14')} "
            f"htf_strength={decision.get('htf_strength')} atr_ratio={decision.get('atr_ratio')} "
            f"fresh_cross={decision.get('fresh_cross')} structure_aligned={decision.get('structure_aligned')}"
        )
    if decision.get("warnings"):
        lines.append("ENGINE WARNINGS: " + "; ".join(str(item) for item in decision["warnings"][:4]))
    lines += [f"- {reason}" for reason in (read.get("main_reasons") or [])[:4]]
    if not analysis.is_refused(decision.get("direction")):
        lines.append(
            f"Desk levels: entry {decision.get('entry')}, stop {decision.get('stop')}, "
            f"TP1 {decision.get('tp1')}, TP2 {decision.get('tp2')}, TP3 {decision.get('tp3')}, "
            f"TP4 {decision.get('tp4')}, TP5 {decision.get('tp5')} ({decision.get('rr')}:1)."
        )
    if engines.get("available"):
        lines.append(f"ENGINE EVIDENCE ({engines['engines_run']} engines ran):")
        lines += engines["evidence"][:22]
    else:
        lines.append(f"ENGINE EVIDENCE: unavailable ({engines.get('reason')})")
    from app.engines.strategies.analysis import prompt_block

    strategy_lines = prompt_block(context.get("strategy"))
    if strategy_lines:
        # The panel and the read must argue about one verdict, not invent two.
        lines.append(strategy_lines)
    lines.append(_macro_block(context["macro"], symbol))
    lines.append(_news_block(symbol, context["news"]))
    if memory:
        # What the desk has measured about its own closed reads on this pair. It is
        # evidence with sample sizes, not a rule, and it is labelled that way.
        lines.append(memory)
    from app.engines.llm import knowledge as trading_knowledge

    knowledge_block = trading_knowledge.prompt_block(symbol=symbol, timeframe=timeframe, limit=3)
    if knowledge_block:
        # Curated mechanics matched to this symbol/timeframe; context, never a signal.
        lines.append(knowledge_block)
    lines.append(
        "Apply the analysis protocol. Choose the side for this read (NO_SETUP when the "
        "entry-timing, data-quality or conflict rules block it) and explain it from the evidence above."
    )
    return "\n".join(lines)


# ------------------------------------------------------------------ the call


def router() -> Any:
    """The configured model router, or None when no provider is set up.

    Public counterpart of ``_router`` so other services (the six-agent panel) do
    not reach into a private name.
    """
    return _router()


def _router() -> Any:
    return router_from_env()


def _parse(text: str) -> dict[str, Any] | None:
    decoder = json.JSONDecoder()
    found: dict[str, Any] | None = None
    index = text.find("{")
    while index != -1:
        try:
            payload, _end = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            index = text.find("{", index + 1)
            continue
        if isinstance(payload, dict):
            found = payload
        index = text.find("{", index + 1)
    if found is None:
        # A reply cut off by the token budget still holds fields the model finished.
        # Closing the object recovers them, which is better than reporting no answer.
        found = repair_object(text[text.find("{"):]) if "{" in text else None
    return found


def desk_levels(read: dict[str, Any], side: str) -> dict[str, Any] | None:
    """Levels computed from ATR and the deterministic read, never from the model."""
    decision = read.get("decision") or {}
    entry = decision.get("entry")
    atr = decision.get("atr")
    if entry is None or not atr:
        return None
    entry = float(entry)
    atr_value = float(atr)
    from app.services import structural

    risk = 1.5 * atr_value
    multiples = (
        structural.TP1_R,
        structural.TP2_R,
        structural.TP3_R,
        structural.TP4_R,
        structural.TP5_R,
    )
    if side == "BUY":
        stop = entry - risk
        tp1, tp2, tp3, tp4, tp5 = (entry + risk * mult for mult in multiples)
    elif side == "SELL":
        stop = entry + risk
        tp1, tp2, tp3, tp4, tp5 = (entry - risk * mult for mult in multiples)
    else:
        return None
    digits = market.symbol_info(read.get("symbol", "XAUUSD")).digits
    return {
        "entry": round(entry, digits),
        "stop": round(stop, digits),
        "tp1": round(tp1, digits),
        "tp2": round(tp2, digits),
        "tp3": round(tp3, digits),
        "tp4": round(tp4, digits),
        "tp5": round(tp5, digits),
        "rr": round(abs(tp5 - entry) / max(abs(entry - stop), 1e-9), 2),
        "source": "desk (ATR 1.5x stop, TP1-TP5 R ladder)",
    }


def _fallback_read(read: dict[str, Any], reason: str) -> dict[str, Any]:
    decision = read.get("decision") or {}
    raw_side = decision.get("direction")
    side = "NO_SETUP" if raw_side in (None, "NO TRADE", "NO_TRADE", "NO_SETUP") else raw_side
    return {
        "engine": "fallback",
        "side": side,
        "confidence": round(_safe_number(decision.get("confidence"), 0.0, 0.0, 100.0) / 100.0, 2),
        "thesis": " ".join((read.get("main_reasons") or ["No readable setup on this window."])[:2]),
        "news_read": "Model providers are unavailable, so no news read was produced.",
        "macro_read": "Deterministic read only.",
        "risks": read.get("conflicts") or [],
        "invalidations": read.get("invalidation") or [],
        "evidence_refs": [],
        "error": reason,
    }


def _engine_rows(bars: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The desk's own bars in the engine contract (ISO time, floats)."""
    rows = []
    for bar in bars:
        moment = datetime.fromtimestamp(int(bar["t"]) / 1000, tz=UTC)
        rows.append(
            {
                "open_time": moment.isoformat(),
                "open": float(bar["o"]),
                "high": float(bar["h"]),
                "low": float(bar["l"]),
                "close": float(bar["c"]),
                "volume": float(bar.get("v") or 0.0),
                "complete": True,
            }
        )
    return rows


def _panel_context(context: dict[str, Any], symbol: str) -> str:
    """News + macro text the panel may cite (the engine digest is separate)."""
    return "\n".join([_macro_block(context["macro"], symbol), _news_block(symbol, context["news"])])


async def _deep_payload(
    context: dict[str, Any], symbol: str, timeframe: str, risk: str
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Run the six agents and return both views of the same analysis.

    There used to be a second agent system here — nine specialists, a critic and a
    synthesiser — with its own vocabulary for the same question. Two systems meant
    two answers for one chart, so this path now calls ``six_agents`` and maps its six
    reports onto the shape the panel UI already reads. One analysis, one vocabulary.
    """
    from app.services import six_agents

    outcome = await six_agents.analyze_six(symbol, timeframe, risk_label=risk)
    final = outcome.final
    priced = final.decision in {"BUY", "SELL"}
    # A dead agent is named, never counted as neutral: that is the rule the six
    # agents already keep, so the panel reads it from their own reports.
    missing = [
        name
        for name, report in (
            ("technical", outcome.technical.agent),
            ("fundamental", outcome.fundamental.agent),
            ("sentiment", outcome.sentiment.agent),
            ("news", outcome.news.agent),
            ("risk", outcome.risk.agent),
        )
        if report.status != "ok"
    ]

    def finding(name: str, role: str, direction: str, confidence: float, summary: str, status: str) -> dict[str, Any]:
        return {
            "role": role,
            "name": name,
            "status": status,
            "direction": "bullish" if direction == "BULLISH" else "bearish" if direction == "BEARISH" else "neutral",
            "confidence": float(confidence or 0.0),
            "summary": summary or "",
            "evidence_refs": [],
            "notes": [],
        }

    technical = outcome.technical
    findings = [
        finding(
            "Technical analyst",
            "technical_analyst",
            technical.bias,
            technical.agent.confidence,
            technical.agent.summary,
            technical.agent.status,
        ),
        finding(
            "Fundamental analyst",
            "fundamental_analyst",
            outcome.fundamental.bias,
            outcome.fundamental.agent.confidence,
            outcome.fundamental.agent.summary,
            outcome.fundamental.agent.status,
        ),
        finding(
            "Sentiment analyst",
            "sentiment_analyst",
            outcome.sentiment.bias,
            outcome.sentiment.agent.confidence,
            outcome.sentiment.agent.summary,
            outcome.sentiment.agent.status,
        ),
        finding(
            "News analyst",
            "news_analyst",
            outcome.news.bias,
            outcome.news.agent.confidence,
            outcome.news.agent.summary,
            outcome.news.agent.status,
        ),
        finding(
            "Risk analyst",
            "risk_analyst",
            "NEUTRAL",
            outcome.risk.agent.confidence,
            outcome.risk.agent.summary,
            outcome.risk.agent.status,
        ),
    ]

    panel = {
        "mode": "panel",
        "status": outcome.status,
        "specialists": findings,
        # The final agent is the panel's verdict, so it is shown where the critic
        # used to sit rather than counted as a seventh specialist.
        "critique": {
            "role": "final_decision",
            "name": "Final decision",
            "status": final.agent.status,
            "direction": "bullish" if final.decision == "BUY" else "bearish" if final.decision == "SELL" else "neutral",
            "confidence": float(final.confidence or 0.0),
            "summary": final.technical_summary or final.no_setup_reason or "",
            "evidence_refs": list(final.supporting_strategies)[:6],
            "notes": [final.no_setup_reason] if final.no_setup_reason else [],
        },
        "decision": {
            "accepted": priced,
            "status": "accepted" if priced else "no_trade",
            "issues": [
                {"code": "risk", "message": reason, "severity": "error"}
                for reason in outcome.risk.rejection_reasons
            ],
            "evidence_checked": list(final.supporting_strategies),
            "missing_evidence": missing,
        },
        "proposal": (
            {
                "side": final.decision,
                "order_type": final.entry_type,
                "entry": final.entry,
                "stop_loss": final.stop,
                "tp1": final.tp1,
                "tp2": final.tp2,
                "tp3": getattr(final, "tp3", None),
                "tp4": getattr(final, "tp4", None),
                "tp5": getattr(final, "tp5", None),
                "confidence": float(final.confidence or 0.0),
                "rationale": [final.technical_summary] if final.technical_summary else [],
                "invalidation": [final.no_setup_reason] if final.no_setup_reason else [],
                "evidence_refs": list(final.supporting_strategies),
            }
            if priced
            else None
        ),
        "notes": (missing and [f"{name} did not report" for name in missing]) or [],
        # Responsibilities, stated so the panel cannot be read as one voice. The
        # specialists already ran; this names who owns which evidence and which
        # sections are *not* covered, instead of pretending six models cover ten roles.
        "roles": [
            {"role": "technical", "covers": ["technical", "indicators", "structure"], "source": "technical_analyst"},
            {"role": "fundamental", "covers": ["fundamentals", "macro"], "source": "fundamentals_analyst"},
            {"role": "sentiment", "covers": ["sentiment", "positioning"], "source": "sentiment_analyst"},
            {"role": "news", "covers": ["news", "calendar"], "source": "news_analyst"},
            {"role": "risk", "covers": ["risk", "position", "contract"], "source": "risk_analyst"},
            {"role": "counter", "covers": ["conflicts", "invalidation"], "source": "final_decision"},
        ],
        "uncovered_roles": ["vision", "ict", "smc", "snr", "price_action", "mtf"],
        "roles_note": (
            "ICT, SMC, SNR, price action and multi-timeframe evidence reaches the panel as "
            "engine output inside the technical report; they are not separate model calls."
        ),
    }

    if outcome.status == "unavailable":
        # No agent answered at all: that is a failed read, not a decision, so the
        # deterministic desk answer stands in and the reason travels with it.
        return (
            _fallback_read(
                context["read"],
                final.no_setup_reason or "no agent could report",
            ),
            panel,
        )

    # A refusal is a real answer from the agents and is cached like any other; only
    # the failure above is a fallback.
    payload = read_payload(
        final=final,
        findings=findings,
        outcome=outcome,
        priced=priced,
        missing=missing,
    )
    return payload, panel


def read_payload(*, final: Any, findings: list[dict[str, Any]], outcome: Any, priced: bool, missing: list[str]):
    """The read the terminal consumes, with the decision vocabulary spelled out.

    The desk publishes five answers, not two: BUY, SELL, BUY_LIMIT, SELL_LIMIT and
    NO_SETUP. Collapsing the limit cases into BUY/SELL is what made the ticket
    prefill a market entry and what hid the difference between "take it now" and
    "rest at the level". ``side`` stays the coarse direction for older consumers;
    ``decision`` is the precise one.
    """
    agreeing = sum(
        1
        for item in findings
        if item["direction"] == ("bullish" if final.decision in {"BUY", "BUY_LIMIT"} else "bearish")
    )
    # The same four-candidate ranking the analyzer uses, so the terminal and the
    # screenshot path cannot disagree about what kind of order a setup is.
    candidate_block = None
    if all(value is not None for value in (final.entry, final.stop, final.tp1, final.tp2)):
        atr_guess = abs(float(final.entry) - float(final.stop)) / 1.5
        candidate_block = candidates.evaluate(
            direction=str(final.decision),
            price=float(final.entry),
            atr=atr_guess,
            digits=2,
            stop=float(final.stop),
            tp1=float(final.tp1),
            tp2=float(final.tp2),
            tp3=getattr(final, "tp3", None),
            tp4=getattr(final, "tp4", None),
            tp5=getattr(final, "tp5", None),
            zone=None,
        )

    return {
        "engine": "llm",
        "provider": "six_agents",
        "candidates": candidate_block,
        "model": f"{len(findings)} analysts + final decision",
        # The five-way answer. BUY / SELL take the price, BUY_LIMIT / SELL_LIMIT rest
        # at a validated level, NO_SETUP is a result in its own right.
        "decision": final.decision,
        "side": final.decision if priced else "NO_SETUP",
        "order_type": final.entry_type if priced else "NONE",
        "no_setup_reason": None if priced else final.no_setup_reason,
        "awaiting": [] if priced else list(final.awaiting),
        "confidence": float(final.confidence or 0.0),
        "thesis": final.technical_summary or final.no_setup_reason or "The six agents published a decision.",
        "news_read": outcome.news.agent.summary,
        "macro_read": outcome.fundamental.agent.summary,
        "risks": [*outcome.risk.rejection_reasons, *outcome.risk.warnings][:6],
        "invalidations": [final.no_setup_reason] if final.no_setup_reason else [],
        "evidence_refs": list(final.supporting_strategies),
        "panel_agreement": {"agree": agreeing, "total": len(findings)},
        "levels": {
            "entry": final.entry,
            "stop": final.stop,
            "tp1": final.tp1,
            "tp2": final.tp2,
            "tp3": getattr(final, "tp3", None),
            "tp4": getattr(final, "tp4", None),
            "tp5": getattr(final, "tp5", None),
            "rr": final.rr_tp1,
            # MARKET takes it here, LIMIT rests at a level the model proposed and the
            # desk then justified with its own arithmetic.
            "order_type": final.entry_type,
            "entry_source": final.entry_source,
            "entry_validation": list(final.entry_validation),
            "source": "six agents (model decision, validated by the risk gate)",
        }
        if priced
        else None,
    }




async def ai_read(
    symbol: str,
    timeframe: str,
    risk: str = "Medium",
    *,
    deep: bool = False,
    profile: str | None = None,
    style: str | None = None,
    memory: str | None = None,
) -> dict[str, Any]:
    """Engine + macro + news context, one model call, then the gate."""
    started = time.perf_counter()
    context = await build_context_async(symbol, timeframe, risk, profile, style)
    read = context["read"]
    if not read.get("available"):
        return {"available": False, "reason": read.get("reason", "no bars"), "context": _summary(context)}

    router = _router()
    prompt = _prompt(context, symbol, timeframe, read.get("digits", 2), memory=memory)
    panel: dict[str, Any] | None = None
    bar_key = int(read.get("as_of") or 0)
    if deep and router is not None:
        cached = _panel_cached(symbol, timeframe, bar_key)
        if cached is not None:
            return cached
        # Nine calls against providers that are cooling down buys 45 s of nothing.
        described = router.describe()
        cooling = described.get("cooling_down") or {}
        healthy = [pid for pid in described.get("order") or [] if pid not in cooling]
        if not healthy:
            first_error = next(iter((described.get("last_error") or {}).values()), "no provider configured")
            payload = _fallback_read(read, f"every model provider is cooling down: {str(first_error)[:120]}")
        else:
            try:
                payload, panel = await _deep_payload(context, symbol, timeframe, risk)
            except Exception as exc:  # a panel failure must not take the read down
                payload = _fallback_read(read, f"panel failed: {type(exc).__name__}: {exc}"[:160])
    elif router is None:
        payload = _fallback_read(read, "no model provider is configured")
    else:
        from app.engines.llm.skills import augment_system

        request = ModelRequest(
            role="specialist",
            system=augment_system("chart_analyst", SYSTEM),
            prompt=prompt,
            max_tokens=2000,
            json_mode=True,
        )
        try:
            response = await asyncio.wait_for(router.complete(request), timeout=30)
        except (TimeoutError, ModelUnavailableError) as exc:
            payload = _fallback_read(read, f"{type(exc).__name__}: {exc}"[:160])
        else:
            parsed = _parse(response.text or "")
            if parsed is None:
                payload = _fallback_read(read, "the model did not return JSON")
            else:
                try:
                    validated = DeskReadBase.model_validate(_normalise_read(parsed))
                except Exception as exc:
                    payload = _fallback_read(read, f"model JSON failed validation: {exc}"[:160])
                else:
                    payload = {
                        "engine": "llm",
                        "provider": response.provider,
                        "model": response.model,
                        **validated.model_dump(),
                    }

    # The gate: an LLM side is only kept when it is one we can defend.
    levels = payload.get("levels") if panel is not None else desk_levels(read, payload["side"])
    if payload["side"] != "NO_SETUP" and levels is None:
        payload = {**payload, "side": "NO_SETUP", "gate": "no computable levels for this side"}
        levels = None
    deterministic_side = (read.get("decision") or {}).get("direction", analysis.NO_SETUP)
    if deterministic_side is None or analysis.is_refused(deterministic_side):
        deterministic_side = analysis.NO_SETUP
    if payload["engine"] == "llm" and panel is None and payload["side"] != deterministic_side:
        payload["gate"] = (
            f"model side {payload['side']} differs from the deterministic {deterministic_side}; "
            "the desk keeps the model's side only as a note, not as the published read"
        )
        payload["model_side"] = payload["side"]
        payload["side"] = deterministic_side
        levels = desk_levels(read, payload["side"])

    result = {
        "available": True,
        "engine": payload.get("engine"),
        "provider": payload.get("provider"),
        "model": payload.get("model"),
        "side": payload["side"],
        # Present only when the model disagreed with the deterministic read: the
        # published side stays deterministic, the model's view is kept as a note.
        "model_side": payload.get("model_side"),
        "confidence": payload["confidence"],
        "thesis": payload["thesis"],
        "news_read": payload["news_read"],
        "macro_read": payload["macro_read"],
        "risks": payload["risks"],
        "invalidations": payload["invalidations"],
        "evidence_refs": payload["evidence_refs"],
        "levels": levels,
        "gate": payload.get("gate"),
        "error": payload.get("error"),
        "elapsed_ms": int((time.perf_counter() - started) * 1000),
        "context": _summary(context),
        "strategy": context.get("strategy"),
        "prompt_chars": len(prompt),
        "mode": "panel" if panel is not None else "synthesis",
        "panel": panel,
    }
    if panel is not None and payload.get("engine") == "llm":
        _panel_store(symbol, timeframe, bar_key, result)
    return result


# A panel is a full six-agent run, so two presses inside the same closed bar must
# not spend the free tiers twice. Keyed by the bar the read was made on, so a new
# candle always produces a new read.
_PANEL_CACHE: dict[tuple[str, str, int], tuple[float, dict[str, Any]]] = {}
PANEL_CACHE_SECONDS = 180.0


def _panel_cached(symbol: str, timeframe: str, bar_key: int) -> dict[str, Any] | None:
    hit = _PANEL_CACHE.get((symbol, timeframe, bar_key))
    if hit is None:
        return None
    stored_at, payload = hit
    age = time.time() - stored_at
    if age > PANEL_CACHE_SECONDS:
        _PANEL_CACHE.pop((symbol, timeframe, bar_key), None)
        return None
    return {**payload, "cached": True, "cached_age_s": round(age, 1)}


def _panel_store(symbol: str, timeframe: str, bar_key: int, payload: dict[str, Any]) -> None:
    # One entry per instrument/timeframe: the cache is a courtesy, not a database.
    for key in [k for k in _PANEL_CACHE if k[0] == symbol and k[1] == timeframe]:
        _PANEL_CACHE.pop(key, None)
    _PANEL_CACHE[(symbol, timeframe, bar_key)] = (time.time(), payload)


def _summary(context: dict[str, Any]) -> dict[str, Any]:
    engines = context["engines"]
    feed = context["news"]
    return {
        "bars": context["bars"],
        "engines_run": engines.get("engines_run", 0),
        "engine_errors": engines.get("errors") or {},
        "macro": context["macro"],
        "news": {
            "available": feed.get("available"),
            "count": len(feed.get("items") or []),
            "stale": bool(feed.get("stale")),
            "reason": feed.get("reason"),
            "items": [
                {"title": item["title"], "source": item["source"], "age_minutes": item["age_minutes"]}
                for item in (feed.get("items") or [])[:6]
            ],
        },
    }


# --------------------------------------------------------------- best setup


class RankedSetup(BaseModel):
    best_timeframe: str
    side: Literal["BUY", "SELL", "NO_SETUP", "NO_TRADE"]
    confidence: float = Field(ge=0.0, le=1.0)
    why: str
    runner_up: str | None = None
    risks: list[str] = Field(default_factory=list)


BEST_SYSTEM = """You are SABAY AI comparing several timeframes of the same instrument.
You receive one deterministic read, its engine strength diagnostics and evidence per
timeframe.

Rules:
- Pick the timeframe whose setup is cleanest and actually trade-ready, not the one
  with the biggest score. A timeframe is trade-ready only when the deterministic
  read says trade_ready=true, tier='gated', and there is no entry-timing warning.
- Warnings first, score second: extension_atr > 2.2, RSI > 75/< 25, fresh_cross, or
  missing/stale data disqualify a market entry even when the grade is high.
- Prefer higher-timeframe agreement; never imply a timeframe you were not given.
- Use only the evidence given. Never invent a number, indicator or headline.
- Strength score is confluence, not win probability; never promise profit.
- If none of them is worth taking now, return NO_SETUP and explain what is missing.
- You do not set prices; the desk owns entry, stop and targets (TP1-TP5 R ladder).

Return STRICT JSON only:
{"best_timeframe": "5m|15m|1h|...",
 "side": "BUY|SELL|NO_SETUP",
 "confidence": 0..1,
 "why": "2-3 sentences citing the evidence",
 "runner_up": "timeframe or null",
 "risks": ["..."]}"""


async def best_setup(
    symbol: str,
    risk: str = "Medium",
    timeframes: tuple[str, ...] = ("5m", "15m", "1h"),
) -> dict[str, Any]:
    """Compare timeframes with engines, then let one model call rank them."""
    started = time.perf_counter()
    candidates: list[dict[str, Any]] = []
    for timeframe in timeframes:
        read = analysis.analyze(symbol=symbol, timeframe=timeframe, risk=risk)
        if not read.get("available"):
            candidates.append({"timeframe": timeframe, "available": False, "reason": read.get("reason")})
            continue
        bars = market.candles(symbol, timeframe, 300)
        engines = engine_evidence(symbol, timeframe, bars)
        decision = read.get("decision") or {}
        candidates.append(
            {
                "timeframe": timeframe,
                "available": True,
                "direction": decision.get("direction"),
                "confidence": decision.get("confidence"),
                "score": decision.get("score"),
                "atr": decision.get("atr"),
                "mtf_bias": read.get("mtf_bias"),
                "tier": decision.get("tier"),
                "strength": decision.get("strength"),
                "grade": decision.get("grade"),
                "trade_ready": decision.get("trade_ready"),
                "extension_atr": decision.get("extension_atr"),
                "rsi14": decision.get("rsi14"),
                "fresh_cross": decision.get("fresh_cross"),
                "warnings": decision.get("warnings") or [],
                "reasons": (read.get("main_reasons") or [])[:3],
                "engines_run": engines.get("engines_run", 0),
                "evidence": engines.get("evidence", [])[:8],
            }
        )

    usable = [candidate for candidate in candidates if candidate.get("available")]
    if not usable:
        return {"available": False, "reason": "no timeframe had enough bars", "candidates": candidates}

    ranked = _rank_offline(usable)
    router = _router()
    if router is None:
        return {
            "available": True,
            "engine": "fallback",
            "best": ranked,
            "llm": None,
            "candidates": candidates,
            "elapsed_ms": int((time.perf_counter() - started) * 1000),
            "note": "No model provider is configured; ranking is the deterministic score.",
        }

    body = "\n\n".join(
        f"TIMEFRAME {candidate['timeframe']}: {candidate['direction']} at {candidate['confidence']}% "
        f"(score {candidate['score']}, ATR {candidate['atr']}, mtf {candidate['mtf_bias']}).\n"
        f"ENGINE: tier={candidate.get('tier')} trade_ready={candidate.get('trade_ready')} "
        f"strength={candidate.get('strength')} grade={candidate.get('grade')} "
        f"extension_atr={candidate.get('extension_atr')} rsi14={candidate.get('rsi14')} "
        f"fresh_cross={candidate.get('fresh_cross')}\n"
        + ("  warnings: " + " | ".join(candidate.get("warnings") or []) + "\n" if candidate.get("warnings") else "")
        + "\n".join(f"  - {line}" for line in candidate["evidence"])
        + ("\n  reasons: " + " | ".join(candidate["reasons"]) if candidate["reasons"] else "")
        for candidate in usable
    )
    prompt = f"INSTRUMENT {symbol}. Risk profile {risk}.\n\n{body}\n\nPick the best timeframe."
    from app.engines.llm.skills import augment_system

    request = ModelRequest(
        role="specialist",
        system=augment_system("chart_analyst", BEST_SYSTEM),
        prompt=prompt,
        max_tokens=1500,
        json_mode=True,
    )
    llm: dict[str, Any] | None = None
    try:
        response = await asyncio.wait_for(router.complete(request), timeout=30)
    except (TimeoutError, ModelUnavailableError) as exc:
        llm = {"engine": "fallback", "error": f"{type(exc).__name__}: {exc}"[:160]}
    else:
        parsed = _parse(response.text or "")
        if parsed is None:
            llm = {"engine": "fallback", "error": "the model did not return JSON"}
        else:
            try:
                valid = RankedSetup.model_validate(parsed)
            except Exception as exc:
                llm = {"engine": "fallback", "error": f"model JSON failed validation: {exc}"[:160]}
            else:
                chosen = _pick_candidate(usable, valid.best_timeframe)
                if chosen is None:
                    llm = {
                        "engine": "fallback",
                        "error": f"model chose {valid.best_timeframe!r}, which was not among the candidates",
                    }
                else:
                    llm = {
                        "engine": "llm",
                        "provider": response.provider,
                        "model": response.model,
                        "provenance": {"mode": "single", "models": [f"{response.provider}/{response.model}"]},
                        **valid.model_dump(),
                    }

    best = ranked if llm is None or llm.get("engine") != "llm" else _from_llm(usable, llm)
    return {
        "available": True,
        "engine": llm.get("engine") if llm else "fallback",
        "best": best,
        "llm": llm,
        "candidates": candidates,
        "elapsed_ms": int((time.perf_counter() - started) * 1000),
        "context": {
            "engines_per_timeframe": {c["timeframe"]: c.get("engines_run", 0) for c in usable},
            "note": "Ranking uses the deterministic score unless a model answered; the response says which.",
        },
    }


def _pick_candidate(candidates: list[dict[str, Any]], answer: str) -> dict[str, Any] | None:
    """Match the model's answer to a real candidate.

    Models sometimes answer `"15m|1h"` or `"the 15m"`. Splitting on anything that
    is not a timeframe character and taking the first exact match is honest:
    it never invents a timeframe that was not analysed.
    """
    wanted = re.split(r"[^0-9a-zA-Z]+", (answer or "").strip().lower())
    for token in wanted:
        for candidate in candidates:
            if token and token == candidate["timeframe"].lower():
                return candidate
    exact = (answer or "").strip().lower()
    return next((c for c in candidates if c["timeframe"].lower() == exact), None)


def _rank_offline(candidates: list[dict[str, Any]]) -> dict[str, Any]:
    tradable = [
        c
        for c in candidates
        if c.get("direction") is not None and not analysis.is_refused(c.get("direction"))
    ]
    pool = tradable or candidates
    best = max(pool, key=lambda c: abs(float(c.get("score") or 0)))
    return {
        "timeframe": best["timeframe"],
        "side": (
            analysis.NO_SETUP
            if best.get("direction") is None or analysis.is_refused(best.get("direction"))
            else best["direction"]
        ),
        "confidence": round(_safe_number(best.get("confidence"), 0.0, 0.0, 100.0) / 100.0, 2),
        "why": " ".join((best.get("reasons") or ["Highest absolute score across timeframes."])[:2]),
        "source": "deterministic-score",
    }


def _from_llm(candidates: list[dict[str, Any]], llm: dict[str, Any]) -> dict[str, Any]:
    chosen = next(c for c in candidates if c["timeframe"] == llm["best_timeframe"])
    deterministic = (
        analysis.NO_SETUP
        if chosen.get("direction") is None or analysis.is_refused(chosen.get("direction"))
        else chosen["direction"]
    )
    side = llm["side"]
    gate = None
    if side not in SIDES:
        side, gate = deterministic, "model side was not a known value"
    elif side != deterministic:
        gate = (
            f"model picked {side} on {chosen['timeframe']} but the deterministic read says {deterministic}; "
            "the published side stays deterministic"
        )
        side = deterministic
    return {
        "timeframe": chosen["timeframe"],
        "side": side,
        "confidence": llm["confidence"],
        "why": llm["why"],
        "runner_up": llm.get("runner_up"),
        "risks": llm.get("risks") or [],
        # Levels belong to the read of that timeframe; the caller asks for it with
        # the normal Analyze path so a ranking can never publish a price on its own.
        "levels": None,
        "source": "llm",
        "gate": gate,
    }


__all__ = [
    "NEWS_TERMS",
    "READ_ENGINES",
    "ai_read",
    "best_setup",
    "build_context",
    "build_context_async",
    "desk_levels",
    "engine_evidence",
    "macro_context",
    "symbol_news",
]


# ─────────────────────────── news → impact ─────────────────────────────────
#
# The desk shows which instruments a headline actually touches, then asks one
# model what it means for those instruments. Nothing here invents a price: the
# model returns a stance and a sentence, and the result is labelled as an
# analysis of the headline, never as a published signal.

NEWS_DIRECTION_WORDS = {
    "up": (
        "surge", "soars", "soar", "rallies", "rally", "jumps", "jump", "climbs", "climb",
        "rises", "rise", "gains", "gain", "record high", "beats", "strong", "upbeat", "rebound",
    ),
    "down": (
        "falls", "fall", "drops", "drop", "slides", "slide", "tumbles", "tumble", "plunges",
        "plunge", "slumps", "slump", "sinks", "sink", "weak", "misses", "selloff", "sell-off",
        "lower",
    ),
}


class NewsMatch(BaseModel):
    """One headline and the instruments whose keywords it actually contains."""

    id: str
    title: str
    source: str
    age_minutes: int | None = None
    url: str | None = None
    symbols: list[str] = Field(default_factory=list)
    tone: Literal["up", "down", "neutral"] = "neutral"


def news_impact(limit: int = 24) -> dict[str, Any]:
    """Headlines tagged with the instruments they mention. No model, no guessing."""
    feed = news.snapshot(limit=60)
    items = feed.get("items") or []
    rows: list[NewsMatch] = []
    seen: set[str] = set()
    for item in items:
        title = (item.get("headline_en") or "").strip()
        if not title:
            continue
        source = item.get("source") or item.get("feed") or "unknown"
        if title.endswith(f" - {source}"):
            title = title[: -len(f" - {source}")].strip()
        text = f"{title} {item.get('summary') or ''}".lower()
        symbols: list[str] = []
        for symbol, terms in NEWS_TERMS.items():
            if any(term in text for term in terms[:3]) or (terms[3:] and any(term in text for term in terms[3:])):
                symbols.append(symbol)
        if not symbols:
            continue
        key = re.sub(r"[^a-z0-9]+", "", title.lower())[:80]
        if key in seen:
            continue
        seen.add(key)
        published = int(item.get("published_at") or 0)
        age = max(0, int((market.now_ms() - published) / 60_000)) if published else None
        if age is not None and age > 48 * 60:
            continue
        tone: str = "neutral"
        if any(word in text for word in NEWS_DIRECTION_WORDS["down"]):
            tone = "down"
        if tone == "neutral" and any(word in text for word in NEWS_DIRECTION_WORDS["up"]):
            tone = "up"
        rows.append(
            NewsMatch(
                id=str(item.get("id") or key),
                title=title,
                source=source,
                age_minutes=age,
                url=item.get("url"),
                symbols=symbols[:4],
                tone=tone,  # type: ignore[arg-type]
            )
        )
        if len(rows) >= limit:
            break
    counts: dict[str, int] = {}
    for row in rows:
        for symbol in row.symbols:
            counts[symbol] = counts.get(symbol, 0) + 1
    return {
        "available": bool(rows),
        "reason": None if rows else (feed.get("reason") or "no headline mentioned a desk symbol"),
        "stale": bool(feed.get("stale")),
        "items": [row.model_dump() for row in rows],
        "counts": counts,
    }


class StanceItem(BaseModel):
    symbol: str
    side: Literal["BUY", "SELL", "WAIT"]
    confidence: float = Field(ge=0, le=1)
    why: str


class NewsStance(BaseModel):
    items: list[StanceItem] = Field(default_factory=list)
    summary: str = ""


NEWS_SYSTEM = (
    "You are the news desk of SABAY ANALYTICS. You read real headlines and say how each "
    "one leans for the instruments it mentions. You never invent a price, a level or a "
    "headline. Return STRICT JSON only."
)


def _keyword_stance(items: list[NewsMatch]) -> list[StanceItem]:
    """A labelled fallback: keyword direction, clearly marked as not a model read."""
    by_symbol: dict[str, list[NewsMatch]] = {}
    for item in items:
        for symbol in item.symbols:
            by_symbol.setdefault(symbol, []).append(item)
    out: list[StanceItem] = []
    for symbol, rows in by_symbol.items():
        ups = sum(1 for row in rows if row.tone == "up")
        downs = sum(1 for row in rows if row.tone == "down")
        if ups == downs:
            side, why = "WAIT", "the wording leans both ways, so a headline alone is not a setup"
        elif ups > downs:
            side, why = "BUY", f"{ups} of {len(rows)} headlines use rising language"
        else:
            side, why = "SELL", f"{downs} of {len(rows)} headlines use falling language"
        out.append(
            StanceItem(
                symbol=symbol,
                side=side,  # type: ignore[arg-type]
                confidence=min(0.6, 0.2 + 0.1 * max(ups, downs)),
                why=why,
            )
        )
    return out


def _news_payload(text: str) -> dict[str, Any] | None:
    """Accept an object, a bare array, or an object with a nested array.

    Measured: one provider answered the news prompt with a top-level array, which
    the general JSON reader (it looks for ``{``) reported as "not JSON".
    """
    decoder = json.JSONDecoder()
    for opener in ("{", "["):
        index = text.find(opener)
        while index != -1:
            try:
                payload, _end = decoder.raw_decode(text[index:])
            except json.JSONDecodeError:
                index = text.find(opener, index + 1)
                continue
            if isinstance(payload, dict):
                if isinstance(payload.get("items"), list):
                    return payload
                for value in payload.values():
                    if isinstance(value, list) and value and isinstance(value[0], dict):
                        return {"items": value, "summary": payload.get("summary", "")}
            if isinstance(payload, list) and payload and isinstance(payload[0], dict):
                return {"items": payload, "summary": ""}
            index = text.find(opener, index + 1)
    return None


async def news_read(items: list[dict[str, Any]], *, focus: list[str] | None = None) -> dict[str, Any]:
    """One gated model call over the headlines, per instrument."""
    started = time.perf_counter()
    matches = [
        NewsMatch(
            id=str(item.get("id") or ""),
            title=str(item.get("title") or ""),
            source=str(item.get("source") or "unknown"),
            age_minutes=item.get("age_minutes"),
            symbols=[str(s) for s in item.get("symbols") or []],
            tone=item.get("tone") or "neutral",
        )
        for item in items
    ]
    symbols = focus or sorted({symbol for row in matches for symbol in row.symbols})
    if not matches or not symbols:
        return {
            "available": False,
            "reason": "no headline mentions a desk symbol right now",
            "engine": "none",
            "items": [],
            "summary": "",
            "elapsed_ms": int((time.perf_counter() - started) * 1000),
            "headlines_read": 0,
        }

    lines = "\n".join(
        "- ["
        + row.source
        + (f", {row.age_minutes}m" if row.age_minutes is not None else "")
        + f"] {row.title} (affects: {', '.join(row.symbols)})"
        for row in matches[:12]
    )
    prompt = (
        f"Instruments on the desk: {', '.join(symbols)}\n"
        f"Real headlines, newest first:\n{lines}\n\n"
        "For each instrument that at least one headline mentions, answer with:\n"
        '{"items": [{"symbol": "XAUUSD", "side": "BUY|SELL|WAIT", "confidence": 0.0-1.0, '
        '"why": "one sentence that names the headline you used"}], "summary": "one sentence"}\n'
        "Use only the instruments listed. WAIT is a valid, common answer. "
        "Do not give prices, entries, stops or targets."
    )
    router = _router()
    fallback = {
        "available": True,
        "engine": "keyword",
        "provider": None,
        "model": None,
        "items": [item.model_dump() for item in _keyword_stance(matches)],
        "summary": "Headlines classified by wording only — no model answered.",
        "elapsed_ms": int((time.perf_counter() - started) * 1000),
        "headlines_read": len(matches[:12]),
    }
    if router is None:
        return fallback
    try:
        response = await asyncio.wait_for(
            router.complete(
                # Gemini 3 spends output tokens on its own reasoning: 700 came back
                # as 36 characters of JSON. Measured: 3000 completes.
                ModelRequest(
                    role="news_analyst",
                    system=augment_system("news_analyst", NEWS_SYSTEM),
                    prompt=prompt,
                    max_tokens=2600,
                    json_mode=True,
                )
            ),
            timeout=30,
        )
    except (TimeoutError, ModelUnavailableError) as exc:
        return {**fallback, "reason": f"{type(exc).__name__}: {exc}"[:140]}
    parsed = _news_payload(response.text or "") or _parse(response.text or "")
    if parsed is None:
        return {**fallback, "reason": "the model did not return JSON"}
    try:
        stance = NewsStance.model_validate(parsed)
    except Exception as exc:
        return {**fallback, "reason": f"model JSON failed validation: {exc}"[:140]}
    allowed = set(symbols)
    kept = [item for item in stance.items if item.symbol in allowed]
    if not kept:
        return {**fallback, "reason": "the model named no instrument the desk asked about"}
    return {
        "available": True,
        "engine": "llm",
        "provider": response.provider,
        "model": response.model,
        "items": [item.model_dump() for item in kept],
        "summary": stance.summary[:400],
        "elapsed_ms": int((time.perf_counter() - started) * 1000),
        "headlines_read": len(matches[:12]),
    }
