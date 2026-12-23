"""Global intelligence: news, fundamentals and sentiment, told apart honestly.

Three rules govern this module, and they exist because the desk publishes claims a
trader may act on:

1. **Never invent.** A headline without a source and a time is not a headline. A
   metric that the selected asset class does not use (on-chain flows for gold,
   bond yields for a memecoin) is reported as *not applicable*, not guessed.
2. **Separate the kinds of evidence.** A published headline is ``observed``; a
   relevance/impact judgement is ``inferred``; a positioning number read off an
   exchange is ``observed`` while "the crowd is crowded" is ``inferred``; anything
   older than its freshness window is ``uncertain`` and never counts toward a read.
3. **Say what is missing.** When a provider is silent the block says so, because an
   empty list looks identical to "no news in the market".

The output of each builder is a block with ``items``, ``missing`` and ``sources``, so
the analyzer can render it and the LLM can cite it without re-deriving anything.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

# How long a headline stays usable, by category. A CPI print is readable for hours;
# a "breaking" line about a wick is stale in minutes.
FRESHNESS_MINUTES: dict[str, int] = {
    "breaking": 60,
    "central_bank": 720,
    "economic": 720,
    "geopolitical": 1440,
    "commodity": 720,
    "forex": 480,
    "equities": 480,
    "crypto": 240,
    "regulatory": 1440,
}
DEFAULT_FRESHNESS = 480

# Source reliability tiers. This is a *stated* judgement about the publication, never
# a claim about whether the story is true.
SOURCE_TIERS: dict[str, str] = {
    "reuters": "primary",
    "bloomberg": "primary",
    "associated press": "primary",
    "ap": "primary",
    "financial times": "primary",
    "wall street journal": "primary",
    "wsj": "primary",
    "federal reserve": "official",
    "ecb": "official",
    "bank of england": "official",
    "us bureau of labor statistics": "official",
    "bls": "official",
    "coindesk": "secondary",
    "cointelegraph": "secondary",
    "cnbc": "secondary",
    "marketwatch": "secondary",
    "investing.com": "secondary",
    "forexlive": "secondary",
    "fxstreet": "secondary",
}

# What each asset class actually reads. Anything else is "not applicable".
ASSET_FUNDAMENTALS: dict[str, tuple[str, ...]] = {
    "forex": ("policy_rate_differential", "inflation", "employment", "growth", "current_account"),
    "metals": ("real_yields", "dollar_index", "central_bank_demand", "geopolitical_risk"),
    "indices": ("growth", "policy_rate", "earnings", "risk_appetite"),
    "commodities": ("supply", "inventories", "demand", "geopolitical_risk"),
    "crypto": ("network_activity", "funding", "liquidity", "regulation"),
    "stocks": ("earnings", "valuation", "margins", "sector"),
}

FUNDAMENTAL_LABELS: dict[str, str] = {
    "policy_rate_differential": "Policy-rate differential",
    "inflation": "Inflation (CPI/PCE)",
    "employment": "Employment (NFP/unemployment)",
    "growth": "Growth (GDP/PMI)",
    "current_account": "Current account",
    "real_yields": "Real yields",
    "dollar_index": "Dollar strength",
    "central_bank_demand": "Central-bank demand",
    "geopolitical_risk": "Geopolitical risk",
    "policy_rate": "Policy rate",
    "earnings": "Earnings",
    "risk_appetite": "Risk appetite",
    "supply": "Supply",
    "inventories": "Inventories",
    "demand": "Demand",
    "network_activity": "Network activity",
    "funding": "Funding rates",
    "liquidity": "Liquidity",
    "regulation": "Regulation",
    "valuation": "Valuation",
    "margins": "Margins",
    "sector": "Sector conditions",
}

NORMALISE = re.compile(r"[^a-z0-9 ]+")


# ----------------------------------------------------------------------- news


def _clean(text: str) -> str:
    return NORMALISE.sub(" ", (text or "").lower()).strip()


def dedupe_key(title: str) -> str:
    """A stable id for a headline, used for bookkeeping."""
    return hashlib.sha1(" ".join(_clean(title).split()[:12]).encode()).hexdigest()[:12]


STOPWORDS = {"the", "a", "an", "as", "of", "to", "in", "on", "and", "for", "with", "at", "by", "is", "are"}


def _tokens(title: str) -> set[str]:
    return {word for word in _clean(title).split() if word not in STOPWORDS and len(word) > 2}


def _same_story(left: set[str], right: set[str]) -> bool:
    """Wording differs between outlets; the story usually does not.

    Containment catches the "one outlet adds a clause" case; Jaccard catches the
    reworded case. Both are cheap and neither needs an embedding model.
    """
    if not left or not right:
        return False
    if left <= right or right <= left:
        return True
    overlap = len(left & right)
    return overlap / len(left | right) >= 0.6


def _tier(source: str) -> str:
    name = _clean(source)
    for key, tier in SOURCE_TIERS.items():
        if key in name:
            return tier
    return "unrated"


def news_intel(items: Iterable[dict[str, Any]], *, now: int, asset: str = "") -> dict[str, Any]:
    """Normalise, deduplicate and age-stamp a headline feed.

    Each accepted item keeps the three things a trader needs to judge it: *when it
    was published*, *when the event happened* (they are not the same), and *who
    published it*.
    """
    accepted: list[dict[str, Any]] = []
    seen: dict[str, str] = {}
    kept_tokens: list[tuple[set[str], str]] = []
    dropped: list[dict[str, Any]] = []
    undated = 0

    for item in items:
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        category = str(item.get("category") or "economic").lower()
        window = FRESHNESS_MINUTES.get(category, DEFAULT_FRESHNESS)
        published = item.get("published_at") or item.get("published") or item.get("ts")
        if isinstance(published, str):
            published = None  # a string date we cannot parse is not a timestamp
        age = None
        if isinstance(published, (int, float)) and published > 0:
            age = max(0.0, (now - float(published)) / 60_000)

        key = dedupe_key(title)
        tokens = _tokens(title)
        if key in seen:
            dropped.append({"title": title, "reason": f"duplicate of {seen[key]}"})
            continue
        same = next((title_of for tokens_of, title_of in kept_tokens if _same_story(tokens, tokens_of)), None)
        if same is not None:
            # The same story, reworded. Keeping both would double its weight.
            dropped.append({"title": title, "reason": f"duplicate of {same}"})
            continue
        seen[key] = title
        kept_tokens.append((tokens, title))

        source = str(item.get("source") or "unattributed")
        freshness_note: str | None
        if age is None:
            undated += 1
            stale = True
            freshness_note = "no publication time: cannot be aged, so it is not counted"
        else:
            stale = age > window
            freshness_note = None if not stale else f"{age / 60:.1f}h old, the window is {window / 60:.1f}h"

        accepted.append(
            {
                "title": title,
                "source": source,
                "reliability": _tier(source),
                "category": category,
                "published_at": int(published) if isinstance(published, (int, float)) else None,
                "event_at": item.get("event_at") or None,
                "age_minutes": round(age, 1) if age is not None else None,
                "fresh": not stale,
                "freshness_note": freshness_note,
                "url": item.get("url") or None,
                "assets": list(item.get("assets") or ([asset] if asset else [])),
                "impact": item.get("impact") or None,
                "kind": "observed" if not stale else "uncertain",
            }
        )

    fresh = [row for row in accepted if row["fresh"]]
    return {
        "items": accepted[:24],
        "fresh": len(fresh),
        "stale": len(accepted) - len(fresh),
        "undated": undated,
        "dropped_duplicates": len([row for row in dropped if row["reason"].startswith("duplicate")]),
        "freshness_windows": FRESHNESS_MINUTES,
        "sources": sorted({row["source"] for row in accepted}),
        "missing": [] if accepted else ["no headline source returned anything for this instrument"],
    }


# --------------------------------------------------------------- fundamentals


def fundamentals(
    asset_class: str, macro: dict[str, Any] | None, *, news: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Only the metrics this asset class actually reads, and what is missing."""
    keys = ASSET_FUNDAMENTALS.get(asset_class.lower(), ())
    source = macro or {}
    rows: list[dict[str, Any]] = []
    missing: list[str] = []
    for key in keys:
        value = source.get(key)
        applicable = True
        if value is None:
            missing.append(FUNDAMENTAL_LABELS.get(key, key))
            rows.append(
                {
                    "key": key,
                    "label": FUNDAMENTAL_LABELS.get(key, key),
                    "value": None,
                    "available": False,
                    "kind": "uncertain",
                }
            )
            continue
        rows.append(
            {
                "key": key,
                "label": FUNDAMENTAL_LABELS.get(key, key),
                "value": value,
                "available": True,
                "kind": "observed" if isinstance(value, (int, float)) else "inferred",
                "applicable": applicable,
            }
        )

    inapplicable = [
        key
        for key in FUNDAMENTAL_LABELS
        if key not in keys and (macro or {}).get(key) is not None
    ]
    return {
        "asset_class": asset_class.lower(),
        "rows": rows,
        "missing": missing,
        "not_applicable": sorted(inapplicable),
        "coverage": f"{len([row for row in rows if row['available']])}/{len(rows)}" if rows else "0/0",
        "news_context": (news or {}).get("fresh", 0),
        "missing_note": (
            None
            if not missing
            else "the macro provider returned nothing for: " + ", ".join(missing)
        ),
    }


# ------------------------------------------------------------------ sentiment


@dataclass
class SentimentView:
    state: str
    score: float
    direct: list[dict[str, Any]] = field(default_factory=list)
    proxies: list[dict[str, Any]] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)

    def as_payload(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "score": round(self.score, 2),
            "direct": self.direct,
            "proxies": self.proxies,
            "conflicts": self.conflicts,
            "missing": self.missing,
        }


def sentiment_view(
    *,
    fear_greed: float | None = None,
    funding: float | None = None,
    open_interest_change: float | None = None,
    retail_long_pct: float | None = None,
    put_call: float | None = None,
    social: float | None = None,
) -> SentimentView:
    """Direct market data and sentiment proxies are never mixed into one number.

    ``direct`` is positioning that is actually published (funding, OI, put/call,
    retail long %). ``proxies`` is survey/aggregate sentiment (Fear & Greed, social).
    A crowded-trade call is only made from direct data — claiming to know where
    institutions sit without a real positioning source would be a lie.
    """
    view = SentimentView(state="neutral", score=0.0)
    score = 0.0
    weight = 0.0

    if funding is not None:
        view.direct.append({"name": "funding rate", "value": funding, "unit": "per 8h"})
        score += 1.0 if funding > 0.01 else -1.0 if funding < -0.01 else 0.0
        weight += 1.0
    else:
        view.missing.append("funding rate")

    if open_interest_change is not None:
        view.direct.append({"name": "open interest change", "value": open_interest_change, "unit": "%"})
        score += 0.5 if open_interest_change > 0 else -0.5
        weight += 0.5

    if retail_long_pct is not None:
        view.direct.append({"name": "retail long share", "value": retail_long_pct, "unit": "%"})
        # Retail extremes are contrarian: a crowd this lopsided is the other side.
        if retail_long_pct >= 70:
            view.conflicts.append(
                f"{retail_long_pct:.0f}% of retail is long: that is a crowded trade, not confirmation"
            )
            score -= 0.5
        elif retail_long_pct <= 30:
            view.conflicts.append(f"only {retail_long_pct:.0f}% of retail is long: crowded the other way")
            score += 0.5
        weight += 0.75

    if put_call is not None:
        view.direct.append({"name": "put/call ratio", "value": put_call, "unit": "ratio"})
        score += -0.5 if put_call > 1.2 else 0.5 if put_call < 0.8 else 0.0
        weight += 0.5

    if fear_greed is not None:
        view.proxies.append({"name": "fear & greed", "value": fear_greed, "unit": "0-100"})
        score += (fear_greed - 50) / 100.0
        weight += 0.5
        if fear_greed >= 80:
            view.conflicts.append("Fear & Greed is in extreme optimism: continuation risk is crowded")
        if fear_greed <= 20:
            view.conflicts.append("Fear & Greed is in extreme fear: stops are being run, not trended")
    else:
        view.missing.append("fear & greed")

    if social is not None:
        view.proxies.append({"name": "social sentiment", "value": social, "unit": "-1..1"})
        score += social * 0.5
        weight += 0.25

    view.score = score / weight if weight else 0.0
    view.state = "bullish" if view.score > 0.25 else "bearish" if view.score < -0.25 else "neutral"
    if not view.direct and not view.proxies:
        view.state = "unavailable"
        view.missing.append("every sentiment source")
    return view


# -------------------------------------------------------------- evidence glue


def record_on(
    registry: Any,
    *,
    news: dict[str, Any],
    fundamentals_block: dict[str, Any],
    sentiment: SentimentView,
) -> None:
    """Put the three blocks into the read's evidence registry, with their warrant."""
    if news.get("fresh"):
        registry.add(
            "observed",
            "news",
            f"{news['fresh']} fresh headline(s) inside their freshness window",
            value=news["fresh"],
            detail=(
                f"{news['stale']} stale, {news['dropped_duplicates']} duplicate(s) removed"
                if news.get("stale") or news.get("dropped_duplicates")
                else None
            ),
        )
    if news.get("missing"):
        registry.add("uncertain", "news", "no headline source answered", detail=news["missing"][0])
    if fundamentals_block.get("missing"):
        registry.add(
            "uncertain",
            "fundamentals",
            f"fundamentals incomplete ({fundamentals_block['coverage']} metrics)",
            detail=fundamentals_block["missing_note"],
        )
    else:
        registry.add(
            "observed",
            "fundamentals",
            f"fundamentals complete for {fundamentals_block['asset_class']} ({fundamentals_block['coverage']})",
        )
    if sentiment.direct:
        registry.add(
            "observed",
            "sentiment",
            f"positioning data published: {', '.join(row['name'] for row in sentiment.direct)}",
            value=len(sentiment.direct),
        )
    if sentiment.proxies:
        registry.add(
            "inferred",
            "sentiment",
            f"sentiment proxies read as {sentiment.state}",
            value=sentiment.state,
            detail="proxies, not positioning: they colour the read, they do not size it",
        )
