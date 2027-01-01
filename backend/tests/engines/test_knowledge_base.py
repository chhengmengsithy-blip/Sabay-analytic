"""Curated trading knowledge base: coherence, retrieval and grounding audits."""

from __future__ import annotations

from app.engines.llm import knowledge
from app.engines.llm.skills import VERSION, all_skills, check_decision, get_skill, skill_prompt


def test_knowledge_registry_is_coherent_and_substantial():
    entries = knowledge.all_entries()
    assert len(entries) >= 24
    assert len(entries) == len({entry.id for entry in entries})
    valid_categories = set(knowledge.CATEGORIES)
    for entry in entries:
        assert entry.category in valid_categories
        assert entry.title and entry.core
        assert entry.apply and entry.failure
        assert entry.tags
        assert knowledge.get_entry(entry.id) is entry


def test_retrieval_matches_the_market_context():
    gold_range = [e.id for e in knowledge.retrieve(symbol="XAUUSD", timeframe="15m", regime="RANGE")]
    assert gold_range
    assert {"mean_reversion", "support_resistance", "liquidity_sweep"} & set(gold_range)
    # Context-matched entries must outrank unrelated swing/macro entries.
    btc_trend = [e.id for e in knowledge.retrieve(symbol="BTCUSDT", timeframe="4h", regime="TRENDING_UP")]
    assert btc_trend[0] in {"trend_pullback", "volatility_regimes", "market_structure"}
    assert {"trend_pullback", "volatility_regimes"} & set(btc_trend)
    assert knowledge.score_entry(
        knowledge.get_entry("support_resistance"), symbol="XAUUSD", timeframe="15m", regime="RANGE"
    ) > knowledge.score_entry(knowledge.get_entry("macro_cross_asset"), symbol="XAUUSD", timeframe="15m", regime="RANGE")


def test_prompt_block_is_budgeted_and_labelled_as_reference_only():
    block = knowledge.prompt_block(symbol="EURUSD", timeframe="1h", regime="TRENDING_DOWN")
    assert block is not None
    assert block.startswith("TRADING KNOWLEDGE")
    assert "never a signal" in block
    assert len(block) <= 2200
    assert len(block) > 100
    assert "knowledge_refs" in block
    tiny = knowledge.prompt_block(symbol="XAUUSD", timeframe="15m", limit=8, budget_chars=300)
    assert tiny is not None and len(tiny) <= 300


def test_a_fabricated_knowledge_citation_is_flagged_and_a_real_one_passes():
    base = {
        "side": "BUY",
        "entry": 100.0,
        "stop_loss": 98.0,
        "tp1": 101.5,
        "tp2": 102.5,
        "tp3": 104.0,
        "confidence": 0.7,
        "evidence_refs": ["technical.trend", "structure.market_structure"],
        "invalidation": ["close below 98.0"],
    }
    assert check_decision({**base, "knowledge_refs": ["market_structure", "liquidity_sweep"]}) == []
    bad = check_decision({**base, "knowledge_refs": ["made_up_theory"]})
    assert any(item.startswith("ungrounded_knowledge") for item in bad)
    # An allow-list supplied by the caller narrows it further.
    narrowed = check_decision(
        {**base, "knowledge_refs": ["market_structure"]},
        allowed_knowledge={"liquidity_sweep"},
    )
    assert any(item.startswith("ungrounded_knowledge") for item in narrowed)


def test_v11_skills_are_attached_and_visible_in_the_rubric():
    ids = {skill.id for skill in all_skills()}
    expected = {
        "trading_knowledge_retrieval",
        "orderflow_absorption_and_traps",
        "drawdown_recovery_and_ruin",
        "multi_factor_signal_combination",
        "trade_journal_attribution",
        "gold_macro_transmission",
        "news_shock_repricing",
        "premortem_failure_modes",
        "timeframe_dominance_and_level_clusters",
        "evidence_weighting_and_freshness",
        "decision_quality_scorecard",
        "post_entry_management_and_partials",
        "thesis_decay_and_time_stop",
        "cross_asset_confirmation_and_divergence",
        "range_mean_reversion_discipline",
        "volatility_squeeze_and_expansion_state",
    }
    assert expected <= ids
    assert VERSION.startswith("15.")
    prompt = skill_prompt("decision_maker")
    for needle in (
        "Trading knowledge retrieval",
        "Order-flow absorption and traps",
        "Drawdown recovery and ruin math",
        "Multi-factor signal combination",
        "Trade journal attribution",
        "Gold macro transmission",
        "News shock and repricing",
        "Premortem failure modes",
        "Timeframe dominance and level clusters",
        "Evidence weighting and freshness",
        "Decision quality scorecard",
        "Post-entry management and partials",
        "Thesis decay and time stop",
        "Cross-asset confirmation and divergence",
        "Range mean-reversion discipline",
        "Volatility squeeze and expansion state",
    ):
        assert needle in prompt
    assert get_skill("trading_knowledge_retrieval").check == "knowledge"
    assert get_skill("evidence_weighting_and_freshness").check == "evidence_refs"
    for entry_id in (
        "gold_macro_drivers",
        "news_shock_lifecycle",
        "premortem_checklist",
        "decision_quality_scorecard",
        "scale_out_and_stop_migration",
        "thesis_decay",
        "cross_asset_divergence",
        "range_mean_reversion",
        "volatility_squeeze",
    ):
        assert knowledge.get_entry(entry_id) is not None
