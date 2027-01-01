"""All four candidates, one setup, and the arithmetic that picks between them.

The properties that matter: no invented limit level, the opposite board is evaluated
and rejected rather than ignored, a candidate that fails geometry or reachability is
blocked with a reason, and when nothing survives the answer is WAITING FOR VALID
ENTRY — not a forced trade.
"""

from __future__ import annotations

from app.services import candidates

BUY_SETUP = dict(
    direction="BUY",
    price=2400.0,
    atr=8.0,
    digits=2,
    stop=2388.0,
    tp1=2410.0,
    tp2=2416.0,
    tp3=2424.0,
)
SELL_SETUP = dict(
    direction="SELL",
    price=2400.0,
    atr=8.0,
    digits=2,
    stop=2412.0,
    tp1=2390.0,
    tp2=2384.0,
    tp3=2376.0,
)


def test_all_four_candidates_are_always_evaluated():
    report = candidates.evaluate(**BUY_SETUP, zone={"kind": "FVG", "level": 2394.0})
    assert report["evaluated"] == 4
    assert {row["kind"] for row in report["candidates"]} == {"BUY", "SELL", "BUY_LIMIT", "SELL_LIMIT"}


def test_a_pullback_to_a_zone_beats_taking_the_market_when_it_pays_more():
    # Both ladders run to 2R; the pullback wins on location and zone quality.
    report = candidates.evaluate(**BUY_SETUP, zone={"kind": "FVG", "level": 2394.0})
    assert report["status"] == "SIGNAL"
    assert report["signal_type"] == "BUY_LIMIT"
    assert report["entry"] == 2394.0
    assert report["order_type"] == "LIMIT"
    assert report["rr"] >= 1.5


def test_without_a_structure_there_is_no_limit_candidate():
    report = candidates.evaluate(**BUY_SETUP)
    assert report["status"] == "SIGNAL"
    assert report["signal_type"] == "BUY", "the market entry is the only honest answer"
    limits = [row for row in report["candidates"] if row["order_type"] == "LIMIT"]
    assert all(row["entry"] is None for row in limits)
    assert all(row["eligible"] is False for row in limits)
    assert all("no structure supplies a limit level" in row["blockers"][0] for row in limits)


def test_the_opposite_board_is_rejected_with_a_reason_not_silently_dropped():
    report = candidates.evaluate(**SELL_SETUP, zone={"kind": "OB", "level": 2408.0})
    assert report["signal_type"] == "SELL_LIMIT"
    buys = [row for row in report["candidates"] if row["side"] == "BUY"]
    assert len(buys) == 2
    assert all(row["eligible"] is False for row in buys)
    assert all("against a sell read" in row["blockers"][-1] for row in buys)


def test_a_sell_limit_must_sit_above_the_price():
    # A bearish zone below the market cannot be a sell limit.
    report = candidates.evaluate(**SELL_SETUP, zone={"kind": "FVG", "level": 2390.0})
    limits = next(row for row in report["candidates"] if row["kind"] == "SELL_LIMIT")
    assert limits["eligible"] is False
    assert "must sit above the price" in limits["blockers"][0]
    assert report["signal_type"] == "SELL"


def test_a_level_beyond_the_reach_limit_is_a_wish():
    report = candidates.evaluate(**BUY_SETUP, zone={"kind": "FVG", "level": 2388.0})
    limit = next(row for row in report["candidates"] if row["kind"] == "BUY_LIMIT")
    assert limit["distance_atr"] == 1.5
    assert any("ATR away" in blocker for blocker in limit["blockers"])
    assert report["signal_type"] == "BUY"


def test_a_setup_whose_geometry_is_broken_produces_waiting_not_a_trade():
    broken = {**BUY_SETUP, "stop": 2405.0}  # stop above the entry on a long
    report = candidates.evaluate(**broken, zone={"kind": "FVG", "level": 2394.0})
    assert report["status"] == candidates.WAITING
    assert report["best"] is None
    assert "level audit" in report["note"]


def test_a_thin_reward_is_blocked_by_the_floor():
    thin = {**BUY_SETUP, "tp1": 2401.0, "tp2": 2402.0, "tp3": 2403.0}
    report = candidates.evaluate(**thin, min_rr=1.5)
    assert report["status"] == candidates.WAITING
    assert "three-target R-band ladder" in report["note"]


def test_no_direction_means_waiting():
    report = candidates.evaluate(**{**BUY_SETUP, "direction": "NO TRADE"})
    assert report["status"] == candidates.WAITING
    assert "no direction" in report["note"]


def test_no_atr_means_no_level_can_be_sized():
    report = candidates.evaluate(**{**BUY_SETUP, "atr": 0.0}, zone={"kind": "FVG", "level": 2394.0})
    assert report["status"] == candidates.WAITING
    assert "ATR" in report["note"]


def test_discount_beats_premium_for_the_same_geometry():
    low = candidates.evaluate(**BUY_SETUP, zone={"kind": "FVG", "level": 2394.0}, range_position=0.15)
    high = candidates.evaluate(**BUY_SETUP, zone={"kind": "FVG", "level": 2394.0}, range_position=0.9)
    assert low["best"]["score"] > high["best"]["score"]


def test_the_winner_carries_everything_a_signal_needs():
    report = candidates.evaluate(**BUY_SETUP, zone={"kind": "FVG", "level": 2394.0})
    for key in ("signal_type", "order_type", "entry", "stop", "tp1", "tp2", "tp3", "rr", "zone"):
        assert key in report
    assert report["stop"] < report["entry"] < report["tp1"] < report["tp2"] < report["tp3"]
    assert report["zone"] == {"kind": "FVG", "level": 2394.0}
