"""Vision quality audit: arithmetic checks a confident model cannot fake."""

from __future__ import annotations

from types import SimpleNamespace

from app.engines.llm.vision import READING_SYSTEM
from app.engines.llm.vision_audit import (
    CONFIDENCE_FLOOR,
    ReadingAudit,
    audit_reading,
    consensus,
)


def reading(**overrides):
    base = {
        "symbol": "XAUUSD",
        "timeframe": "15m",
        "last_price": 3700.0,
        "support": 3650.0,
        "resistance": 3750.0,
        "trend": "up",
        "bias": "bullish",
        "confidence": 0.8,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def ids(audit: ReadingAudit) -> set[str]:
    return {check.id for check in audit.failures}


def test_a_clean_reading_passes():
    audit = audit_reading(
        reading(),
        candles=[{"c": 3701.0}],
        live_price=3705.0,
        price_min=3600.0,
        price_max=3800.0,
    )
    assert audit.usable_levels is True
    assert audit.usable_series is True
    assert audit.failures == []
    assert audit.score > 0.8


def test_support_above_resistance_is_a_misread_not_a_setup():
    audit = audit_reading(
        reading(support=3800.0, resistance=3750.0),
        candles=[{"c": 3701.0}],
        live_price=3700.0,
        price_min=3600.0,
        price_max=3900.0,
    )
    assert "support_above_resistance" in ids(audit)
    assert audit.usable_levels is False


def test_a_price_outside_its_own_axis_is_flagged():
    audit = audit_reading(
        reading(last_price=4200.0, support=None, resistance=None),
        candles=[],
        live_price=3700.0,
        price_min=3600.0,
        price_max=3800.0,
    )
    assert "price_beyond_price_axis" in ids(audit)


def test_levels_outside_the_readable_axis_are_flagged():
    audit = audit_reading(
        reading(support=3000.0, resistance=3100.0, last_price=3050.0),
        live_price=3050.0,
        price_min=3600.0,
        price_max=3800.0,
    )
    assert "levels_beyond_price_axis" in ids(audit)
    assert audit.usable_levels is False


def test_candles_disagreeing_with_the_quoted_price_disable_the_series():
    audit = audit_reading(
        reading(),
        candles=[{"c": 3000.0}],  # 19% away from the quoted 3700
        live_price=3700.0,
    )
    assert "candles_disagree_with_price" in ids(audit)
    assert audit.usable_series is False


def test_missing_price_blocks_level_use():
    audit = audit_reading(reading(last_price=None), live_price=3700.0)
    assert "price_missing" in ids(audit)
    assert audit.usable_levels is False


def test_low_confidence_only_warns():
    audit = audit_reading(
        reading(confidence=0.05), candles=[{"c": 3701.0}], live_price=3700.0
    )
    assert "confidence_floor" in {check.id for check in audit.warnings}
    assert audit.usable_levels is True
    assert CONFIDENCE_FLOOR > 0.05


def test_a_stale_screenshot_only_warns_but_is_reported():
    audit = audit_reading(
        reading(),
        candles=[{"c": 3700.0}],
        live_price=3900.0,  # 5% away
        stale_tolerance_pct=0.75,
    )
    warning = next(check for check in audit.warnings if check.id == "live_price_distance")
    assert "stale" in warning.detail


def test_symbol_disagreeing_with_the_hint_is_reported():
    audit = audit_reading(reading(symbol="EURUSD"), symbol_hint="XAUUSD")
    assert "symbol_matches_hint" in {check.id for check in audit.warnings}


def test_audit_never_raises_on_junk():
    junk = SimpleNamespace(
        symbol=None,
        timeframe=None,
        last_price="not-a-number",
        support="x",
        resistance=None,
        confidence=None,
    )
    audit = audit_reading(junk, candles=[{"c": None}, {}], live_price=None)
    assert isinstance(audit, ReadingAudit)
    assert audit.checks


def test_consensus_agrees_when_two_providers_see_the_same_chart():
    a = SimpleNamespace(
        reading=reading(), provider="google"
    )
    b = SimpleNamespace(
        reading=reading(last_price=3701.0), provider="nvidia"
    )
    verdict = consensus(a, b)
    assert verdict["agrees"] is True
    assert "symbol" in verdict["agreed_fields"]
    assert verdict["providers"] == ["google", "nvidia"]


def test_consensus_disputes_a_different_symbol():
    a = SimpleNamespace(reading=reading(symbol="XAUUSD"), provider="google")
    b = SimpleNamespace(reading=reading(symbol="BTCUSDT"), provider="nvidia")
    verdict = consensus(a, b)
    assert verdict["agrees"] is False
    assert "symbol" in verdict["disputed_fields"]


def test_the_reading_prompt_carries_the_skills_rubric():
    for phrase in ("RIGHT AXIS", "BELOW resistance", "confidence below 0.35"):
        assert phrase in READING_SYSTEM
    # and it must not reintroduce backslash escapes that break formatting
    assert "\\n" not in READING_SYSTEM


def test_consensus_flags_a_bias_disagreement_and_scores_agreement():
    a = SimpleNamespace(reading=reading(), provider="google", candles=[])
    b = SimpleNamespace(reading=reading(bias="bearish"), provider="nvidia", candles=[])
    verdict = consensus(a, b)
    assert verdict["agrees"] is False
    assert "bias" in verdict["disputed_fields"]
    assert 0.0 <= verdict["score"] <= 1.0
    assert verdict["providers"] == ["google", "nvidia"]
