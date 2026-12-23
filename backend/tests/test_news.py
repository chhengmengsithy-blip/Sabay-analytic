"""News pipeline tests — real RSS parsing, relevance, dedupe and honest failure.

The XML fixtures below are trimmed copies of the real feeds the desk reads
(Yahoo Finance headline RSS, MarketWatch, Google News RSS), so the parser is
pinned to the documents it will actually see. No network here.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import pytest

from app.services import news

RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <title>Yahoo Finance</title>
  <item>
    <title>Gold climbs as dollar slips</title>
    <link>https://example.com/gold-climbs</link>
    <description>&lt;p&gt;Bullion rose &lt;b&gt;1.2%&lt;/b&gt; on Tuesday.&lt;/p&gt;</description>
    <pubDate>{fresh}</pubDate>
    <source>Reuters</source>
  </item>
  <item>
    <title>Bitcoin ETF inflows return</title>
    <link>https://example.com/btc-etf</link>
    <description>Crypto funds saw $340m of net creation.</description>
    <pubDate>{fresh}</pubDate>
  </item>
  <item>
    <title>Ceasefire talks resume in the region</title>
    <link>https://example.com/unrelated</link>
    <description>Diplomats met for a third day.</description>
    <pubDate>{fresh}</pubDate>
  </item>
  <item>
    <title>Gold story with no date</title>
    <link>https://example.com/undated</link>
    <description>Gold moved.</description>
  </item>
</channel></rss>"""

GOOGLE = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/"><channel>
  <item>
    <title>Gold price hits record as Fed signals cuts - Market Watch</title>
    <link>https://news.example.com/a</link>
    <description>Gold price hits record as Fed signals cuts</description>
    <pubDate>{fresh}</pubDate>
    <source url="https://marketwatch.com">Market Watch</source>
  </item>
  <item>
    <title>Gold price hits record as Fed signals cuts - Market Watch</title>
    <link>https://news.example.com/b</link>
    <description>Same story, syndicated elsewhere.</description>
    <pubDate>{fresh}</pubDate>
  </item>
</channel></rss>"""


WAR_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <item>
    <title>Missile strikes port as war widens</title>
    <link>https://example.com/war-port</link>
    <description>Military officials said shelling continued overnight.</description>
    <pubDate>{fresh}</pubDate>
    <source>Reuters</source>
  </item>
  <item>
    <title>Software stocks rise on earnings</title>
    <link>https://example.com/software</link>
    <description>A software company beat estimates.</description>
    <pubDate>{fresh}</pubDate>
    <source>Market Watch</source>
  </item>
</channel></rss>"""


def _fresh(minutes_ago: int = 5) -> str:
    return format_datetime(datetime.now(tz=UTC) - timedelta(minutes=minutes_ago))


COMMODITY_FEED = news.Feed("Yahoo Finance", "https://example.com/rss", "Commodities", news.COMMODITY)
CRYPTO_FEED = news.Feed("Yahoo Finance", "https://example.com/rss", "Crypto", news.CRYPTO)
WAR_FEED = news.Feed("Google News", "https://example.com/rss", "War", news.WAR)


@pytest.fixture(autouse=True)
def _reset_state() -> None:
    news._cache = None
    news._last_error = None
    yield
    news._cache = None
    news._last_error = None


class TestParsing:
    def test_parses_real_rss_items(self) -> None:
        items = news.parse_feed(RSS.format(fresh=_fresh()), COMMODITY_FEED)
        titles = [item["headline_en"] for item in items]
        assert "Gold climbs as dollar slips" in titles

    def test_drops_items_without_a_publication_time(self) -> None:
        items = news.parse_feed(RSS.format(fresh=_fresh()), COMMODITY_FEED)
        assert all(item["headline_en"] != "Gold story with no date" for item in items)

    def test_drops_off_topic_items(self) -> None:
        items = news.parse_feed(RSS.format(fresh=_fresh()), COMMODITY_FEED)
        assert all("Ceasefire" not in item["headline_en"] for item in items)

    def test_strips_html_from_the_summary(self) -> None:
        items = news.parse_feed(RSS.format(fresh=_fresh()), COMMODITY_FEED)
        gold = next(item for item in items if "Gold climbs" in item["headline_en"])
        assert "<" not in gold["summary"] and "&lt;" not in gold["summary"]
        assert "1.2%" in gold["summary"]

    def test_publication_time_is_epoch_ms(self) -> None:
        items = news.parse_feed(RSS.format(fresh=_fresh(10)), COMMODITY_FEED)
        gold = next(item for item in items if "Gold climbs" in item["headline_en"])
        assert abs(gold["published_at"] - int(time.time() * 1000)) < 15 * 60 * 1000

    def test_credits_the_publisher(self) -> None:
        items = news.parse_feed(RSS.format(fresh=_fresh()), COMMODITY_FEED)
        gold = next(item for item in items if "Gold climbs" in item["headline_en"])
        assert gold["source"] == "Reuters"
        assert gold["url"] == "https://example.com/gold-climbs"

    def test_khmer_is_never_invented(self) -> None:
        items = news.parse_feed(RSS.format(fresh=_fresh()), COMMODITY_FEED)
        assert all(item["headline_kh"] is None for item in items)

    def test_google_news_publisher_is_used(self) -> None:
        items = news.parse_feed(GOOGLE.format(fresh=_fresh()), COMMODITY_FEED)
        assert items and items[0]["source"] == "Market Watch"

    def test_broken_xml_returns_nothing(self) -> None:
        assert news.parse_feed("<rss><channel><item>", COMMODITY_FEED) == []

    def test_nowhere_near_relevant_feed_still_filters(self) -> None:
        # A crypto feed must not adopt a gold-only headline.
        items = news.parse_feed(RSS.format(fresh=_fresh()), CRYPTO_FEED)
        assert [item["headline_en"] for item in items] == ["Bitcoin ETF inflows return"]

    def test_tag_follows_content_not_only_the_feed(self) -> None:
        items = news.parse_feed(RSS.format(fresh=_fresh()), CRYPTO_FEED)
        assert items[0]["tag"] == "Crypto"

    def test_war_feed_accepts_war_stories_and_tags_them_war(self) -> None:
        items = news.parse_feed(WAR_RSS.format(fresh=_fresh()), WAR_FEED)
        assert [item["headline_en"] for item in items] == ["Missile strikes port as war widens"]
        assert items[0]["tag"] == "War"

    def test_short_keyword_war_does_not_match_software(self) -> None:
        items = news.parse_feed(WAR_RSS.format(fresh=_fresh()), WAR_FEED)
        assert all("Software" not in item["headline_en"] for item in items)


class TestMerge:
    def test_dedupes_the_same_story_across_feeds(self) -> None:
        first = news.parse_feed(GOOGLE.format(fresh=_fresh()), COMMODITY_FEED)
        second = news.parse_feed(GOOGLE.format(fresh=_fresh(20)), COMMODITY_FEED)
        merged = news._merge(first, second)
        assert len(merged) == 1
        # the earliest publication wins
        assert merged[0]["published_at"] <= first[0]["published_at"]

    def test_sorted_newest_first(self) -> None:
        older = news.parse_feed(RSS.format(fresh=_fresh(120)), COMMODITY_FEED)
        newer = news.parse_feed(GOOGLE.format(fresh=_fresh(1)), COMMODITY_FEED)
        merged = news._merge(older, newer)
        stamps = [item["published_at"] for item in merged]
        assert stamps == sorted(stamps, reverse=True)

    def test_per_tag_cap_keeps_topics_balanced(self) -> None:
        items = [
            {
                "id": f"id{index}",
                "tag": "Commodities",
                "headline_en": f"gold story {index}",
                "headline_kh": None,
                "summary": "",
                "source": "x",
                "feed": "x",
                "url": f"https://example.com/{index}",
                "published_at": int(time.time() * 1000) - index * 1000,
                "lang": "en",
            }
            for index in range(news.MAX_PER_TAG + 20)
        ]
        merged = news._merge(items)
        assert len(merged) == news.MAX_PER_TAG

    def test_hot_is_recency_not_drama(self, monkeypatch: pytest.MonkeyPatch) -> None:
        now = time.time()
        fresh_item = {
            "id": "a",
            "tag": "Commodities",
            "headline_en": "gold at 2400",
            "headline_kh": None,
            "summary": "",
            "source": "x",
            "feed": "x",
            "url": "https://example.com/a",
            "published_at": int((now - 600) * 1000),
            "lang": "en",
        }
        old_item = {**fresh_item, "id": "b", "url": "https://example.com/b", "headline_en": "gold selloff deepens",
                    "published_at": int((now - 6 * 3600) * 1000)}

        def fake_fetch(feed: news.Feed) -> list[dict[str, object]]:
            return [fresh_item, old_item] if feed is news.FEEDS[0] else []

        monkeypatch.setattr(news, "_fetch_feed", fake_fetch)
        items, _failed = news.refresh()
        by_title = {item["headline_en"]: item for item in items}
        assert by_title["gold at 2400"]["hot"] is True
        assert by_title["gold selloff deepens"]["hot"] is False


class TestSnapshot:
    def test_reports_unavailable_without_inventing_items(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(news, "_fetch_feed", lambda feed: [])
        monkeypatch.setattr(news, "_load_snapshot", lambda: None)
        snap = news.snapshot()
        assert snap["available"] is False
        assert snap["items"] == []
        assert snap["error"]

    def test_serves_live_items_with_freshness(self, monkeypatch: pytest.MonkeyPatch) -> None:
        item = {
            "id": "a",
            "tag": "Commodities",
            "headline_en": "gold up",
            "headline_kh": None,
            "summary": "",
            "source": "Reuters",
            "feed": "Yahoo Finance",
            "url": "https://example.com/a",
            "published_at": int(time.time() * 1000) - 60_000,
            "lang": "en",
        }
        monkeypatch.setattr(news, "_fetch_feed", lambda feed: [item] if feed is news.FEEDS[0] else [])
        news._cache = (time.time(), [item], [])
        snap = news.snapshot(limit=5)
        assert snap["available"] is True
        assert snap["stale"] is False
        assert snap["items"][0]["headline_en"] == "gold up"
        assert snap["age_ms"] is not None and snap["age_ms"] < 5000

    def test_tag_filter(self, monkeypatch: pytest.MonkeyPatch) -> None:
        rows = [
            {"id": "a", "tag": "Crypto", "headline_en": "btc", "headline_kh": None, "summary": "", "source": "x",
             "feed": "x", "url": "https://e/a", "published_at": 1, "lang": "en"},
            {"id": "b", "tag": "Commodities", "headline_en": "gold", "headline_kh": None, "summary": "", "source": "x",
             "feed": "x", "url": "https://e/b", "published_at": 2, "lang": "en"},
        ]
        news._cache = (time.time(), rows, [])
        assert [i["id"] for i in news.snapshot(tag="Crypto")["items"]] == ["a"]
        assert len(news.snapshot(tag="All")["items"]) == 2

    def test_stale_snapshot_is_flagged(self, monkeypatch: pytest.MonkeyPatch) -> None:
        item = {"id": "a", "tag": "Macro", "headline_en": "fed", "headline_kh": None, "summary": "", "source": "x",
                "feed": "x", "url": "https://e/a", "published_at": 1, "lang": "en"}
        # The feeds are down, so the last good copy is served — and marked stale.
        monkeypatch.setattr(news, "_fetch_feed", lambda feed: [])
        news._cache = (time.time() - news.TTL * 3 - 10, [item], [])
        snap = news.snapshot()
        assert snap["stale"] is True
        assert snap["items"][0]["headline_en"] == "fed"
