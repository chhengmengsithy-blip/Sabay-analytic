"""Real market news — public RSS feeds, parsed and tagged for the desk.

Why RSS: every source here is a real newsroom feed that needs no account and no
key, returns its own publication timestamp, and links to the original article.
Nothing on this page is written by us.

Sources
-------
* **Yahoo Finance headline feeds** — one per instrument (`GC=F`, `BTC-USD`,
  `EURUSD=X`, `^NDX`, `SI=F`, `CL=F`). Symbol-specific, so a gold story stays a
  gold story.
* **MarketWatch** — top stories and market pulse (Dow Jones public feeds).
* **Google News search** — topic queries with a `when:` window, for coverage the
  instrument feeds miss, including war / military / Middle East / Ukraine queries.
  The item's publisher is taken from the feed's `<source>`.

Rules
-----
1. **No invention.** A headline without a parseable publication time is dropped —
   an undated story cannot honestly claim to be "now".
2. **Relevance.** Every item must mention a term from its desk topic (gold, BTC,
   Fed, Nasdaq …) in the title or summary; Google News results in particular are
   full of unrelated matches.
3. **Dedupe** by link and by normalised title, keeping the earliest publication.
4. **Honest failure.** If every feed fails the endpoint reports `available: false`
   (or serves a marked-stale snapshot from disk) — never a remembered headline
   dressed up as new.
5. **Tagged, not translated.** Khmer text is only present when a feed provides it,
   so `headline_kh` is `null` for real items rather than machine-translated.
"""

from __future__ import annotations

import contextlib
import hashlib
import html
import json
import re
import threading
import time
import xml.etree.ElementTree as StdET
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

import httpx
from defusedxml import DefusedXmlException
from defusedxml import ElementTree as ET

from app.core.config import DATA_DIR

UA = "SabayAnalytics/1.0 (market news reader; +https://sabay.example)"
SNAPSHOT = Path(DATA_DIR) / "news.json"
TTL = 45.0  # seconds between live refreshes; a headline is never the slow part
MAX_ITEMS = 160
MAX_PER_TAG = 45
REQUEST_TIMEOUT = 12.0

YAHOO = "https://feeds.finance.yahoo.com/rss/2.0/headline?s={symbol}&region=US&lang=en-US"
GOOGLE = "https://news.google.com/rss/search?q={query}&hl=en-US&gl=US&ceid=US:en"
MW_TOP = "https://feeds.content.dowjones.io/public/rss/mw_topstories"
MW_PULSE = "https://feeds.content.dowjones.io/public/rss/mw_marketpulse"


@dataclass(frozen=True)
class Feed:
    source: str
    url: str
    tag: str
    #: A term from this list must appear in the title or summary, otherwise the
    #: item is off-topic for the desk and is discarded.
    keywords: tuple[str, ...]


COMMODITY = (
    "gold",
    "xau",
    "silver",
    "bullion",
    "copper",
    "oil",
    "crude",
    "opec",
    "commodit",
    "metal",
)
CRYPTO = ("bitcoin", "btc", "ether", "eth ", "crypto", "solana", "xrp", "stablecoin", "binance")
FX = ("dollar", "euro", "eur", "sterling", "pound", "yen", "currency", "forex", "ecb", "boj")
MACRO = (
    "fed",
    "federal reserve",
    "rate",
    "inflation",
    "cpi",
    "payroll",
    "nfp",
    "gdp",
    "treasury",
    "yield",
    "recession",
    "tariff",
)
EQUITY = ("nasdaq", "s&p", "stocks", "equit", "wall street", "dow", "shares", "earnings", "index")
WAR = (
    "war",
    "wars",
    "warfare",
    "wartime",
    "war-torn",
    "military",
    "troops",
    "missile",
    "missiles",
    "airstrike",
    "airstrikes",
    "air strike",
    "shelling",
    "artillery",
    "ceasefire",
    "invasion",
    "armed conflict",
    "geopolitical",
    "combat",
    "battlefield",
    "frontline",
    "front line",
    "drone attack",
    "offensive",
    "nato",
    "gaza",
    "ukraine",
    "russia",
    "israel",
    "hamas",
    "hezbollah",
    "sanctions",
)

FEEDS: tuple[Feed, ...] = (
    # war + geopolitics
    Feed("Google News", GOOGLE.format(query="war+when:1d"), "War", WAR),
    Feed("Google News", GOOGLE.format(query="military+conflict+when:1d"), "War", WAR),
    Feed("Google News", GOOGLE.format(query="ukraine+war+when:1d"), "War", WAR),
    Feed("Google News", GOOGLE.format(query="middle+east+war+when:2d"), "War", WAR),
    # commodity + metals
    Feed("Yahoo Finance", YAHOO.format(symbol="GC=F"), "Commodities", COMMODITY),
    Feed("Yahoo Finance", YAHOO.format(symbol="SI=F"), "Commodities", COMMODITY),
    Feed("Yahoo Finance", YAHOO.format(symbol="CL=F"), "Commodities", (*COMMODITY, "energy")),
    Feed("Google News", GOOGLE.format(query="gold+price+when:1d"), "Commodities", COMMODITY),
    Feed("Google News", GOOGLE.format(query="oil+prices+when:1d"), "Commodities", COMMODITY),
    # crypto
    Feed("Yahoo Finance", YAHOO.format(symbol="BTC-USD"), "Crypto", CRYPTO),
    Feed("Yahoo Finance", YAHOO.format(symbol="ETH-USD"), "Crypto", CRYPTO),
    Feed("Google News", GOOGLE.format(query="bitcoin+price+when:1d"), "Crypto", CRYPTO),
    # fx
    Feed("Yahoo Finance", YAHOO.format(symbol="EURUSD=X"), "FX", FX),
    Feed("Yahoo Finance", YAHOO.format(symbol="GBPUSD=X"), "FX", FX),
    Feed("Google News", GOOGLE.format(query="dollar+fed+when:1d"), "FX", FX + MACRO),
    Feed("Google News", GOOGLE.format(query="forex+euro+dollar+when:1d"), "FX", FX),
    Feed("Google News", GOOGLE.format(query="yen+sterling+currency+when:2d"), "FX", FX),
    # equities + macro
    Feed("Yahoo Finance", YAHOO.format(symbol="^NDX"), "Equities", EQUITY),
    Feed("MarketWatch", MW_TOP, "Equities", EQUITY + MACRO + FX),
    Feed("MarketWatch", MW_PULSE, "Macro", MACRO + EQUITY + FX),
    Feed("Google News", GOOGLE.format(query="federal+reserve+when:2d"), "Macro", MACRO),
    Feed("Google News", GOOGLE.format(query="US+inflation+data+when:2d"), "Macro", MACRO),
    Feed("Google News", GOOGLE.format(query="nasdaq+stocks+when:1d"), "Equities", EQUITY),
    Feed("Google News", GOOGLE.format(query="wall+street+markets+when:1d"), "Equities", EQUITY + MACRO),
)

TAG_ORDER = ("War", "Macro", "Commodities", "Crypto", "FX", "Equities")

_cache: tuple[float, list[dict[str, Any]], list[str]] | None = None
_last_error: str | None = None
_lock = threading.Lock()
_stop = threading.Event()
_thread: threading.Thread | None = None

_TAGS = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"\s+")
_PUNCT = re.compile(r"[^a-z0-9 ]+")


# ------------------------------------------------------------------ parsing
def _clean(value: str | None, limit: int = 320) -> str:
    """RSS descriptions arrive as HTML fragments; keep the words, drop the markup."""
    if not value:
        return ""
    text = _TAGS.sub(" ", value)
    text = html.unescape(text)
    text = _SPACE.sub(" ", text).strip()
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0]
    return cut + "…"


def _published_ms(value: str | None) -> int | None:
    """RFC-822 (RSS) or ISO-8601 (Atom) → epoch ms. Unparseable means dropped."""
    if not value:
        return None
    text = value.strip()
    try:
        parsed = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        parsed = None
    if parsed is None:
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    stamp = int(parsed.timestamp() * 1000)
    # A publication time in the future is a broken clock, not news.
    if stamp > int(time.time() * 1000) + 6 * 3_600_000:
        return None
    return stamp


def _text(node: ET.Element, *names: str) -> str:
    for name in names:
        child = node.find(name)
        if child is not None and child.text:
            return child.text.strip()
    return ""


def _matches(text: str, keywords: Iterable[str]) -> bool:
    lowered = text.lower()
    for word in keywords:
        # Three-letter and shorter plain words (war, fed, oil, cpi) must stand as
        # words: substring matching would let "software" satisfy "war" or
        # "warning" satisfy "war". Longer stems such as "commodit" stay substring.
        if word.isalpha() and len(word) <= 3:
            if re.search(rf"(?<![a-z]){re.escape(word)}(?![a-z])", lowered):
                return True
        elif word in lowered:
            return True
    return False


TAG_WORDS: dict[str, tuple[str, ...]] = {
    "War": WAR,
    "Commodities": COMMODITY,
    "Crypto": CRYPTO,
    "FX": FX,
    "Macro": MACRO,
    "Equities": EQUITY,
}


def _tag_for(text: str, fallback: str) -> str:
    """Keep the feed's topic when the text supports it, else tag by content."""
    lowered = text.lower()
    if any(word in lowered for word in TAG_WORDS.get(fallback, ())):
        return fallback
    for tag in TAG_ORDER:
        if any(word in lowered for word in TAG_WORDS[tag]):
            return tag
    return fallback


def parse_feed(xml_text: str, feed: Feed) -> list[dict[str, Any]]:
    """Parse one RSS/Atom document into desk items. Bad items are skipped."""
    try:
        # N-03: the feed is untrusted XML — defusedxml rejects entity-expansion
        # ("billion laughs"), external entities and DTD abuse before parsing.
        root = ET.fromstring(xml_text)
    except (StdET.ParseError, DefusedXmlException):
        return []
    # RSS 2.0 → channel/item; Atom → entry
    nodes = root.findall("./channel/item") or [
        node for node in root.iter() if node.tag.rsplit("}", 1)[-1] == "entry"
    ]
    out: list[dict[str, Any]] = []
    for node in nodes:
        title = _clean(_text(node, "title"), 200)
        link = _text(node, "link", "{http://www.w3.org/2005/Atom}link")
        if not link:
            link_node = node.find("{http://www.w3.org/2005/Atom}link")
            link = (link_node.get("href") if link_node is not None else "") or ""
        summary = _clean(_text(node, "description", "summary", "content"), 320)
        published = _published_ms(_text(node, "pubDate", "published", "updated"))
        publisher = _clean(_text(node, "source"), 40) or ""
        if not title or not link or published is None:
            continue
        haystack = f"{title} {summary}"
        if not _matches(haystack, feed.keywords):
            continue
        digest = hashlib.sha1(f"{link}|{title}".encode()).hexdigest()[:16]
        out.append(
            {
                "id": digest,
                "tag": _tag_for(haystack, feed.tag),
                "headline_en": title,
                "headline_kh": None,
                "summary": summary,
                # Google News republishes other newsrooms; credit the original
                # publisher and keep our feed name for provenance.
                "source": publisher or feed.source,
                "feed": feed.source,
                "url": link,
                "published_at": published,
                "lang": "en",
            }
        )
    return out


# ------------------------------------------------------------------ fetching
def _fetch_feed(feed: Feed) -> list[dict[str, Any]]:
    try:
        with httpx.Client(
            timeout=httpx.Timeout(REQUEST_TIMEOUT, connect=6.0),
            headers={"User-Agent": UA, "Accept": "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.5"},
            follow_redirects=True,
        ) as client:
            response = client.get(feed.url)
            response.raise_for_status()
            return parse_feed(response.text, feed)
    except Exception:
        return []


def _merge(*groups: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Dedupe by link and by normalised title, keep the earliest publication."""
    by_key: dict[str, dict[str, Any]] = {}
    for item in (entry for group in groups for entry in group):
        link_key = str(item["url"]).split("?")[0].rstrip("/")
        title_key = _PUNCT.sub("", str(item["headline_en"]).lower()).replace(" ", "")[:90]
        keys = (f"u:{link_key}", f"t:{title_key}")
        existing = next((by_key[key] for key in keys if key in by_key), None)
        if existing is not None:
            if int(item["published_at"]) < int(existing["published_at"]):
                existing["published_at"] = item["published_at"]
            continue
        for key in keys:
            by_key[key] = item
    items = list({item["id"]: item for item in by_key.values()}.values())
    items.sort(key=lambda row: int(row["published_at"]), reverse=True)
    # Balance the topics: a busy feed must not bury every other desk tag.
    per_tag: dict[str, int] = {}
    balanced: list[dict[str, Any]] = []
    for item in items:
        tag = str(item["tag"])
        if per_tag.get(tag, 0) >= MAX_PER_TAG:
            continue
        per_tag[tag] = per_tag.get(tag, 0) + 1
        balanced.append(item)
    return balanced[:MAX_ITEMS]


def refresh(force: bool = True) -> tuple[list[dict[str, Any]], list[str]]:
    """Fetch every feed, merge, and cache. Returns (items, failed_source_names)."""
    global _cache, _last_error
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_fetch_feed, FEEDS))
    failed = [feed.source for feed, rows in zip(FEEDS, results, strict=True) if not rows]
    items = _merge(*results)
    now = time.time()
    if items:
        # `hot` is recency, not drama: a headline printed in the last hour.
        for item in items:
            item["hot"] = (now - int(item["published_at"]) / 1000) <= 3600
        with _lock:
            _cache = (now, items, sorted(set(failed)))
        _last_error = None
        _save_snapshot(items, now)
    else:
        _last_error = "every news feed refused or returned nothing"
    return items, sorted(set(failed))


def _save_snapshot(items: list[dict[str, Any]], fetched_at: float) -> None:
    with contextlib.suppress(Exception):
        SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
        SNAPSHOT.write_text(json.dumps({"fetched_at": fetched_at, "items": items}), encoding="utf-8")


def _load_snapshot() -> tuple[float, list[dict[str, Any]]] | None:
    try:
        payload = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
        items = payload.get("items") or []
        if not items:
            return None
        return float(payload["fetched_at"]), items
    except Exception:
        return None


def snapshot(limit: int = 40, tag: str | None = None) -> dict[str, Any]:
    """Latest headlines with an honest availability / freshness report."""
    global _cache
    now = time.time()
    cached = _cache
    if cached is None or (now - cached[0]) >= TTL:
        with _lock:
            cached = _cache
        if cached is None or (now - cached[0]) >= TTL:
            items, _failed = refresh()
            with _lock:
                cached = _cache
            if cached is None:  # refresh failed: fall back to the on-disk copy
                snap = _load_snapshot()
                if snap:
                    fetched, items = snap
                    cached = (fetched, items, [])
                    with _lock:
                        _cache = cached
    if cached is None:
        return {
            "available": False,
            "stale": True,
            "fetched_at": None,
            "age_ms": None,
            "source": "public RSS",
            "items": [],
            "error": _last_error or "news feeds unavailable",
            "refreshes_every_seconds": int(TTL),
        }
    fetched, items, failed = cached
    age_ms = max(0, int((now - fetched) * 1000))
    selected = items if not tag or tag.lower() == "all" else [i for i in items if i["tag"].lower() == tag.lower()]
    return {
        "available": bool(selected),
        "stale": age_ms > TTL * 1000 * 2,
        "fetched_at": int(fetched * 1000),
        "age_ms": age_ms,
        "source": "public RSS",
        "feeds_failed": failed,
        "items": selected[:limit],
        "counts": {row: sum(1 for i in items if i["tag"] == row) for row in TAG_ORDER},
        "error": _last_error,
        "refreshes_every_seconds": int(TTL),
    }


def _loop() -> None:
    while not _stop.is_set():
        with contextlib.suppress(Exception):
            refresh()
        _stop.wait(TTL)


def start() -> bool:
    """Idempotent background refresher, so the first page view is already warm."""
    global _thread
    if _thread is not None and _thread.is_alive():
        return False
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="news-refresher", daemon=True)
    _thread.start()
    return True


def stop() -> None:
    _stop.set()
    if _thread is not None:
        _thread.join(timeout=3)
