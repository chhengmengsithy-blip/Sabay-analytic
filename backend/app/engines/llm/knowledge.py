"""Curated trading knowledge base with deterministic just-in-time retrieval.

The analyst panel already carries *rubrics* (``skills.py``): how to check an answer.
This module carries the other half — the **domain knowledge** a strong trader uses
to form the answer, stored as small, auditable entries instead of one giant prompt.

Design rules:

* Every entry is curated text, not model output. No prices, no probabilities, no
  performance claims — only durable market mechanics, playbooks and failure modes.
* Retrieval is deterministic and context-aware (regime, timeframe, asset class),
  so a gold 15m range read receives range/mean-reversion/liquidity knowledge and
  a 4h crypto trend read receives trend/volatility/positioning knowledge.
* The prompt block is budgeted: the model receives a handful of entries with their
  ids, and is told to cite ids only when it actually used them. Nothing here is a
  signal, a level or an instruction to trade.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

VERSION = "1.4.0"

CATEGORIES: tuple[str, ...] = (
    "market_structure",
    "price_action",
    "orderflow",
    "smart_money",
    "regime",
    "volatility",
    "quant",
    "risk",
    "trade_management",
    "intermarket",
    "positioning",
    "psychology",
    "research",
)


@dataclass(frozen=True, slots=True)
class KnowledgeEntry:
    id: str
    category: str
    title: str
    #: Context tags the retriever matches: regimes, timeframes, assets, themes.
    tags: tuple[str, ...]
    #: One-paragraph core idea.
    core: str
    #: How a trader applies it in practice.
    apply: tuple[str, ...]
    #: How the idea fails; the honest boundary of the concept.
    failure: tuple[str, ...]
    #: Questions a model should be able to answer when using this entry.
    questions: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "category": self.category,
            "title": self.title,
            "tags": list(self.tags),
            "core": self.core,
            "apply": list(self.apply),
            "failure": list(self.failure),
            "questions": list(self.questions),
            "version": VERSION,
        }


def _e(
    id: str,
    category: str,
    title: str,
    tags: str,
    core: str,
    apply: tuple[str, ...],
    failure: tuple[str, ...],
    questions: tuple[str, ...] = (),
) -> KnowledgeEntry:
    return KnowledgeEntry(
        id=id,
        category=category,
        title=title,
        tags=tuple(tag.strip().lower() for tag in tags.split(",") if tag.strip()),
        core=core,
        apply=apply,
        failure=failure,
        questions=questions,
    )


KNOWLEDGE: tuple[KnowledgeEntry, ...] = (
    _e(
        "market_structure",
        "market_structure",
        "Market structure: swings, BOS and CHoCH",
        "structure,trend,range,all,trending_up,trending_down,transitional,crypto,gold,fx,indices,1h,4h,swing",
        "Structure is the sequence of confirmed swing highs and lows on closed bars. "
        "Break of structure continues a leg; change of character is the first failure "
        "of that sequence and only a warning until a new extreme confirms it.",
        (
            "Anchor bias to the most recent confirmed structural break, not to an intrabar wick.",
            "Treat the swing that produced the break as the invalidation of the leg.",
        ),
        (
            "In a range every minor break is noise; structure calls need a trending or expanding tape.",
            "A wick through a swing without a close is a sweep, not a break.",
        ),
        ("What was the last confirmed break, on which closed bar?",),
    ),
    _e(
        "liquidity_sweep",
        "price_action",
        "Sweep versus breakout",
        "ict,smc,sweep,breakout,range,all,1m,5m,15m,1h",
        "A sweep takes resting orders beyond a reference extreme and closes back inside; "
        "a breakout accepts beyond it and holds. The close location, follow-through and "
        "speed of the return decide which one happened.",
        (
            "Require a closed-bar reclaim before trading a sweep back into the range.",
            "For breakouts, demand acceptance (close beyond, retest holds) rather than the first poke.",
        ),
        (
            "Thin sessions produce false breaks that look identical on the first bar.",
            "High-momentum news can sweep and keep going; the sweep thesis dies without reclaim.",
        ),
        ("Did price close back inside the level, or accept beyond it?",),
    ),
    _e(
        "support_resistance",
        "price_action",
        "Support and resistance as zones, not lines",
        "levels,snr,range,all,fx,gold,indices,crypto",
        "A level is a zone where prior supply and demand changed price. Its strength comes "
        "from the reaction it produced and how recently it was tested, not from how many "
        "traders drew the same line.",
        (
            "Prefer the first and second tests; each touch consumes resting liquidity.",
            "Judge the reaction at the zone (rejection wick, engulfing close) before entering.",
        ),
        (
            "A level that is tested repeatedly usually breaks; strength decays with touches.",
            "Round numbers and obvious highs attract stops that get swept first.",
        ),
        ("How many times has this zone already been tested and how did price leave it?",),
    ),
    _e(
        "trend_pullback",
        "price_action",
        "Trend continuation via pullback",
        "trend,trending_up,trending_down,continuation,pullback,trend_following,intraday,crypto,gold,fx,indices,1h,4h,swing",
        "In an established trend, the higher-probability entry is a pullback into a "
        "moving-average or supply/demand zone that resumes with a fresh impulse, not a "
        "chase of the extended bar.",
        (
            "Measure extension from the 20-EMA in ATR; beyond ~2.5 ATR the entry is late.",
            "Enter after a closed confirmation bar, stop behind the pullback swing, targets at prior impulse.",
        ),
        (
            "When momentum is fading (lower highs, failing impulse) pullbacks become reversals.",
            "Exhaustion candles near round numbers are distribution, not continuation.",
        ),
        ("Is the entry near value or extended? What confirmation did the pullback produce?",),
    ),
    _e(
        "mean_reversion",
        "regime",
        "Mean reversion in ranges",
        "range,reversion,oscillation,range_mean_reversion,intraday,fx,gold",
        "In a balanced range price oscillates around value. Fading edges works only while "
        "the range holds; the tactic must stop the moment the tape accepts outside the boundary.",
        (
            "Fade extension toward the range edge, target value/mid, stop beyond the failed edge.",
            "Demand momentum divergence or absorption at the edge before acting.",
        ),
        (
            "Mean reversion is fatal inside a new trend or a volatility expansion.",
            "Small ranges relative to ATR produce stop-inside-noise trades.",
        ),
        ("Is the regime still balanced, and where is value (mid) versus the edge?",),
    ),
    _e(
        "auction_value",
        "market_structure",
        "Auction market theory: value, balance and imbalance",
        "volume_profile,value_area,balance,imbalance,range,trend,all",
        "Price rotates around value (the price area with most accepted trade). Balance is "
        "rotation inside value; imbalance is price being repriced toward a new value area. "
        "Edges of value and low-volume nodes are where movement accelerates.",
        (
            "Buy acceptance above value or rejection at its lows; avoid fading in imbalance.",
            "Target the next high-volume node; expect resistance at the value-area edge.",
        ),
        (
            "Volume profile needs real volume; on CFD/FX feeds without volume the read is unavailable.",
            "Thin overnight value areas carry little information for the next session.",
        ),
        ("Is the market in balance or imbalance, and where is value?",),
    ),
    _e(
        "orderflow_absorption",
        "orderflow",
        "Order-flow absorption and trapped auctions",
        "orderflow,volume,microstructure,futures,crypto,1m,5m",
        "Absorption is heavy aggression that fails to move price because passive liquidity "
        "is absorbing it. Aggressive buying that produces no progress reveals a seller; "
        "aggressive selling that produces no progress reveals a buyer.",
        (
            "Look for high effort with low result at a level across consecutive bars.",
            "Treat absorption as a hypothesis until a closed candle confirms the rejection.",
        ),
        (
            "Absorption can be repeatedly refreshed; size and sweep context matter more than one bar.",
            "Without genuine bid/ask or volume data this concept cannot be measured; say so.",
        ),
        ("What did the data show: effort versus result, and was volume real?",),
    ),
    _e(
        "smart_money_zones",
        "smart_money",
        "Displacement and unmitigated zones",
        "smc,fvg,order_block,zone,ict,all,15m,1h,4h",
        "A zone is worth trading when it caused displacement (an imbalance left behind by "
        "an aggressive move) and has not yet been mitigated. Quality comes from origin "
        "displacement and freshness, not from a drawn box.",
        (
            "Trade the first return into an unmitigated zone that created a structural break.",
            "Stop beyond the zone origin; a close through the zone invalidates the idea.",
        ),
        (
            "Old zones in a changed regime carry stale orders; re-label only when price proves them.",
            "Wick-only touches that leave a body inside the zone still count as mitigation.",
        ),
        ("Did the zone create displacement, and is it still unmitigated?",),
    ),
    _e(
        "wyckoff_phase",
        "regime",
        "Wyckoff accumulation and distribution",
        "wyckoff,phase,range,accumulation,distribution,1h,4h,1d",
        "Large operators accumulate inside a range (spring/shakeout, test) or distribute "
        "inside one (upthrust, test) before markup or markdown. Phase analysis is range "
        "analysis with a volume/effort story attached.",
        (
            "Map the range, the spring/upthrust and the last point of support/supply.",
            "Enter on the test after the spring or on the sign of strength out of the range.",
        ),
        (
            "Phases are labelled with hindsight; live labelling is provisional until the markup begins.",
            "Without volume the effort story is a guess and must be downgraded.",
        ),
        ("Which phase is confirmed by a closed-bar event rather than a story?",),
    ),
    _e(
        "ict_time_liquidity",
        "smart_money",
        "Liquidity pools and time-of-day windows",
        "ict,liquidity,session,killzone,1m,5m,15m,fx,gold",
        "Resting stops above equal highs and below equal lows are liquidity pools. "
        "Algorithmic delivery often seeks those pools during specific session windows "
        "before reversing toward the opposite pool.",
        (
            "Mark equal highs/lows and prior session extremes before the session opens.",
            "Combine pool location with a closed-bar reclaim and the session context.",
        ),
        (
            "Session windows are statistical tendencies, not guarantees; news overrides them.",
            "In a fast trend liquidity is simply consumed and not reversed.",
        ),
        ("Where are the obvious stops, and did price reclaim them?",),
    ),
    _e(
        "volatility_regimes",
        "volatility",
        "Volatility regimes and expansion",
        "volatility,atr,cascade,expansion,contraction,squeeze,all,crypto,gold,fx,indices,1h,4h,swing",
        "Volatility clusters: contraction precedes expansion, and expansion mean-reverts. "
        "Stops and targets sized on a cascade bar are fiction; contraction breakouts need "
        "a measured trigger.",
        (
            "Compare current ATR with its own recent median; above ~2x is a cascade, below ~0.6x a squeeze.",
            "Widen stops or cut size when ATR expands; do not chase an expansion candle.",
        ),
        (
            "Low volatility can persist for long stretches; squeezes are not timing signals alone.",
            "Tight stops inside a normal noise band are the most common self-inflicted loss.",
        ),
        ("Is volatility contracting or expanding, and is the stop wider than noise?",),
    ),
    _e(
        "position_sizing",
        "risk",
        "Fixed-fractional risk and ruin math",
        "risk,sizing,kelly,drawdown,all",
        "Risk per trade must be small enough that a normal losing streak is survivable. "
        "With a win rate p and payoff b a losing streak of length k has probability "
        "p(1-p)^k; survival requires sizing for that, not for the average trade.",
        (
            "Size from the stop distance and a fixed fraction of equity (typically 0.25-1%).",
            "Use fraction of Kelly at most; full Kelly is far too aggressive with estimation error.",
        ),
        (
            "Martingale and averaging a loser convert one bad sequence into ruin.",
            "Correlated positions multiply effective risk beyond the nominal per-trade size.",
        ),
        ("What happens to the account after ten consecutive stops at this size?",),
    ),
    _e(
        "expectancy",
        "quant",
        "Expectancy, payoff and profit factor",
        "expectancy,backtest,stats,quant,all",
        "Expectancy in R is win_rate x avg_win - loss_rate x avg_loss. A system can win "
        "40% of the time and be profitable with a 2R payoff, or win 70% and lose money "
        "with a small payoff and tail losses.",
        (
            "Judge any change by expectancy and profit factor with costs, never by win rate alone.",
            "Report sample size and confidence interval; fewer than ~30 trades is anecdote.",
        ),
        (
            "Backtest expectancy is optimistic: selection, look-ahead and zero-slippage inflate it.",
            "Regime shifts change expectancy; a record from one market state may not transfer.",
        ),
        ("What is the net expectancy after spread and slippage, and on how many trades?",),
    ),
    _e(
        "calibration",
        "quant",
        "Confidence calibration and base rates",
        "calibration,confidence,probability,quant,backtest,research",
        "Calibration means a 70% confident call wins about 70% of the time across its "
        "cohort. Without measured base rates confidence labels are decorative.",
        (
            "Bucket historical calls by stated confidence/score and compare realized hit rate.",
            "Lower confidence when the evidence class has a poor measured base rate.",
        ),
        (
            "Small buckets produce noisy hit rates; never recalibrate from a handful of calls.",
            "Overconfidence clusters after winning streaks; the market does not remember the streak.",
        ),
        ("What did this confidence bucket actually deliver historically?",),
    ),
    _e(
        "backtest_hygiene",
        "research",
        "Backtest hygiene: no look-ahead, costs, out-of-sample",
        "backtest,research,quant,walk_forward,overfitting,all",
        "A backtest is only evidence if it uses closed bars before the cut, realistic "
        "costs, and an out-of-sample period the design never saw. Otherwise it measures "
        "hindsight and curve-fitting.",
        (
            "Split chronologically into in-sample and out-of-sample; prefer walk-forward.",
            "Charge spread, slippage and commission in R on every trade; count unfilled setups honestly.",
        ),
        (
            "Tuning thresholds on the same window that reported the result is data snooping.",
            "Too few sampled cut points or overlapping trades overstate the edge.",
        ),
        ("Was the evaluation out-of-sample and charged costs?",),
    ),
    _e(
        "trade_management",
        "trade_management",
        "Scale-out, breakeven and time stops",
        "management,scale_out,runner,expiry,all",
        "Partial exits at the first target lock in R while a runner stays for the larger "
        "move. Moving the stop to breakeven after TP1 reduces risk but increases the "
        "chance of a small win instead of a large one.",
        (
            "Follow the desk plan: partial at TP1, stop to entry, runner to TP2; expiry closes at market.",
            "Let the invalidation level, not the mood of the bar, decide when the trade is wrong.",
        ),
        (
            "Removing the runner cuts the right tail that makes the expectancy positive.",
            "Widening a stop after entry turns a planned loss into an unmeasured one.",
        ),
        ("Which part of the plan is being managed, and does it still match the original invalidation?",),
    ),
    _e(
        "macro_cross_asset",
        "intermarket",
        "Macro drivers: rates, dollar, risk sentiment",
        "macro,intermarket,dxy,yields,gold,fx,indices,oil,1h,4h,1d",
        "Gold trades mainly on real yields and the dollar; FX pairs on rate differentials "
        "and risk appetite; indices on growth/earnings and liquidity; oil on supply and "
        "demand. Cross-asset confirmation adds context, never a standalone entry.",
        (
            "State which macro channel applies to the symbol and whether its proxy agrees.",
            "Treat a conflicting cross-asset signal as a warning that lowers confidence.",
        ),
        (
            "Macro relationships are regime-dependent and can decouple for weeks.",
            "A narrative without a timestamped data point is storytelling, not evidence.",
        ),
        ("Which cross-asset channel matters here and what does the supplied data show?",),
    ),
    _e(
        "positioning_crowding",
        "positioning",
        "Crowding, funding and positioning extremes",
        "sentiment,positioning,funding,open_interest,cot,crypto,fx,1h,4h,1d",
        "When most participants sit on one side, the marginal buyer or seller is scarce "
        "and stops become fuel. Extremes in funding, open interest or speculative "
        "positioning flag vulnerability, not a precise reversal time.",
        (
            "Use positioning as a risk modifier: crowded side needs stronger confirmation.",
            "Combine with price rejection at an extreme before fading a crowded trend.",
        ),
        (
            "Crowded can stay crowded far longer than a small account survives.",
            "Positioning proxies are unverified; label them as proxies and state the basis.",
        ),
        ("Is the evidence true positioning data or a labelled proxy?",),
    ),
    _e(
        "multi_timeframe",
        "market_structure",
        "Top-down multi-timeframe alignment",
        "mtf,timeframe,structure,trend,all",
        "Higher timeframe sets the bias, the trading timeframe sets the setup, the lower "
        "timeframe sets the trigger. Alignment raises the odds; conflict lowers size or "
        "keeps the desk flat.",
        (
            "Check HTF trend/regime first, then the setup timeframe, then entry timing.",
            "A trading-timeframe continuation setup must not fight a clear HTF bias.",
        ),
        (
            "Waiting for all timeframes to agree often means the move is already mature.",
            "Three timeframes sharing one indicator are not three pieces of evidence.",
        ),
        ("What do HTF and setup timeframe say independently, and where is the trigger?",),
    ),
    _e(
        "session_behavior",
        "regime",
        "Session character and liquidity",
        "session,asia,london,new_york,1m,5m,15m,fx,gold,indices",
        "Asia tends to build ranges; London often expands and sweeps the Asian extreme; "
        "New York adds data-driven volatility, and mid-session overlaps carry the most "
        "liquidity. Thin late hours produce false breaks and wide effective spreads.",
        (
            "Match the playbook to session: range tactics in quiet hours, breakout/trend in active hours.",
            "Avoid fresh breakout entries into the low-liquidity rollover window.",
        ),
        (
            "Daylight-saving changes shift session boundaries; UTC windows are approximate.",
            "News can make any session behave like another; event checks come first.",
        ),
        ("Is this session's usual character compatible with the setup?",),
    ),
    _e(
        "behavioral_bias",
        "psychology",
        "Execution discipline and cognitive bias",
        "psychology,discipline,bias,revenge,fomo,all",
        "Revenge trading, FOMO chasing, loss aversion (moving stops), and confirmation "
        "seeking are the recurring ways a valid process is abandoned. Rules written "
        "before the trade are the defense.",
        (
            "Pause after a stop-out; the desk cooldown exists for a reason.",
            "Write the invalidation first and let only that, or expiry, close the trade.",
        ),
        (
            "Strong conviction after a winning streak is itself a bias, not extra evidence.",
            "Journaling a loss as 'bad luck' prevents the learning loop from working.",
        ),
        ("Is the urge to act coming from new evidence or from an open emotion?",),
    ),
    _e(
        "risk_of_ruin",
        "risk",
        "Streaks, drawdown recovery and correlation",
        "risk,drawdown,correlation,portfolio,all",
        "Recovering a drawdown needs a larger return than the loss (50% down needs 100% "
        "up). Losing streaks are mathematically normal even for a positive-expectancy "
        "system, and correlated positions behave as one larger position.",
        (
            "Cap total correlated exposure and daily/weekly loss budgets before the first trade.",
            "Cut size when the portfolio is in drawdown, never increase it to recover.",
        ),
        (
            "Independent-looking symbols (gold, BTC, indices) can all be one risk trade in a crisis.",
            "Averaging down is the fastest route from a small loss to ruin.",
        ),
        ("What is the total loss if every correlated position hits its stop today?",),
    ),
    _e(
        "event_risk",
        "intermarket",
        "Event risk and blackout windows",
        "event,news,calendar,macro,all",
        "Scheduled releases (CPI, NFP, central banks) reset volatility and can jump "
        "through stops. Trading inside the blackout window is a lottery, not an edge.",
        (
            "Check the calendar for the symbol's currency legs before any entry.",
            "Pause new entries around releases; manage open trades according to the plan.",
        ),
        (
            "Unscheduled geopolitical headlines cannot be pre-checked; size must assume gaps.",
            "A price jump can fill far beyond the stop; slippage is part of tail risk.",
        ),
        ("Is there a scheduled release inside the trade's validity window?",),
    ),
    _e(
        "signal_combination",
        "quant",
        "Combining independent signals without double counting",
        "confluence,ensemble,quant,all",
        "Several weak signals only help if they are independent measurements of different "
        "facts. Two oscillators computed from the same closes are one signal; structure "
        "plus liquidity plus momentum can be three.",
        (
            "Count votes by detector/concept, not by strategy name or indicator count.",
            "Require at least one structural reading; weight by measured reliability with sample size.",
        ),
        (
            "Averaging conflicting evidence hides the conflict; resolve it or stand aside.",
            "Optimizing weights on a small sample fits noise.",
        ),
        ("Which confirmations are independent facts, and which are duplicates?",),
    ),
    _e(
        "learning_loop",
        "research",
        "Post-trade review and evidence-based learning",
        "learning,review,memory,research,all",
        "A loss is data only if the entry context was recorded before the outcome. "
        "Reviews compare what was known at publication with what happened, and lessons "
        "need a sample before they become rules.",
        (
            "Store the snapshot before the trade; investigate using only that snapshot.",
            "Promote a lesson only when the sample is adequate and out-of-sample evidence agrees.",
        ),
        (
            "Rewriting the story after the fact turns random wins into false rules.",
            "Do not mutate live rules from one anecdote or one backtest.",
        ),
        ("What evidence existed at entry, and how large is the sample behind this lesson?",),
    ),
    _e(
        "chart_vision",
        "price_action",
        "Reading a chart image honestly",
        "vision,screenshot,chart,all",
        "A screenshot is a transcription with error bars: axis scale, symbol, timeframe "
        "and recency must be verified, and levels read from pixels are approximate until "
        "anchored to live price.",
        (
            "Check symbol, timeframe, last price and axis labels before reading candles.",
            "Reject impossible OHLC and drop unreadable candles rather than guessing them.",
        ),
        (
            "Volume panes and indicator sub-panels are often absent; never invent them.",
            "A stale screenshot can misprice every level relative to the live market.",
        ),
        ("Is the image's symbol/timeframe verified and its price scale anchored?",),
    ),
    _e(
        "gold_macro_drivers",
        "intermarket",
        "Gold drivers: real yields, dollar and risk stress",
        "gold,xauusd,metals,macro,intermarket,1h,4h,all",
        "Gold discounts the real yield and the dollar first; risk stress and official-sector demand "
        "add flow. The relationship is regime-dependent, not a fixed correlation, and no single "
        "headline is a durable trend.",
        (
            "List which channel is actually measured today: real yields, dollar, risk stress or flows.",
            "When a macro channel is missing, mark it unverified and cut confidence rather than assuming it.",
        ),
        (
            "Higher real yields raise the opportunity cost of non-yielding gold; lower yields do the opposite.",
            "A safe-haven spike can reverse violently once positioning and liquidity normalise.",
        ),
        ("Which gold driver is measured, which is missing, and what would invalidate the macro tilt?",),
    ),
    _e(
        "news_shock_lifecycle",
        "volatility",
        "Headline shock vs repricing",
        "news,event,volatility,all",
        "The first print after a scheduled or geopolitical headline is dominated by liquidity and stop "
        "runs. A durable repricing shows follow-through and a retest; a one-bar spike often fades.",
        (
            "Wait for a closed bar and a retest before treating the headline direction as established.",
            "Check spread and gap risk; if the stop would sit inside the event noise, stand aside.",
        ),
        (
            "Reacting to the headline alone is chasing; the first move is not an edge.",
            "A scheduled release can be fully priced before the print, producing a sell-the-news reversal.",
        ),
        ("Does the headline change the macro path or only sentiment, and is there follow-through?",),
    ),
    _e(
        "premortem_checklist",
        "risk",
        "Premortem before entry",
        "risk,psychology,review,all",
        "Before publishing a plan, imagine it has already stopped out and ask what killed it. The "
        "answer is usually one of a few repeatable failure modes: false break, range fade, event "
        "spike, trend exhaustion or chasing an extended move.",
        (
            "Name the two most plausible failure modes and the observable that confirms each.",
            "If a failure mode is already visible, reduce confidence or answer NO_SETUP; never widen risk.",
        ),
        (
            "A premortem is not a prediction; it is a discipline to surface hidden fragility.",
            "It cannot rescue a plan whose invalidation or data is missing: those remain hard refusals.",
        ),
        ("What is the strongest way this exact setup fails, and what would prove it early?",),
    ),
    _e(
        "decision_quality_scorecard",
        "research",
        "Decision quality scorecard",
        "review,process,risk,research,all",
        "A repeatable decision process is auditable before the outcome: score data quality, structural "
        "alignment, timing, risk geometry and independent agreement; any zero on a hard risk dimension "
        "is a refusal.",
        (
            "Score each dimension 0-2 from supplied evidence and state the total plus the weakest link.",
            "Use the weakest dimension as the first question for the critic rather than hiding it in an average.",
        ),
        (
            "A high total cannot rescue unusable data, missing invalidation or below-floor payoff.",
            "Self-scoring can be gamed; every score must cite the supplied field that supports it.",
        ),
        ("Which dimension is weakest, and is any hard risk zero present?",),
    ),
    _e(
        "scale_out_and_stop_migration",
        "trade_management",
        "Scale-outs and stop migration",
        "management,risk,scaleout,all",
        "Partial exits and stop moves are pre-committed risk decisions, not reactions to the last candle. "
        "They use the supplied target ladder and only after the stated milestone is actually reached.",
        (
            "State the milestone (e.g. TP1 filled) required before moving the stop to break-even.",
            "Never widen a stop or add a target outside the supplied ladder; manage by closed bars.",
        ),
        (
            "Moving a stop early converts noise into a loss and changes the R multiple after the fact.",
            "Partial fills and slippage can change realised R; missing data must be named.",
        ),
        ("What exact event permits the stop to move, and what does the plan do if it never occurs?",),
    ),
    _e(
        "thesis_decay",
        "trade_management",
        "Thesis decay and time stops",
        "time,expiry,management,risk,all",
        "A setup is a snapshot at a specific bar and regime. If the trigger has not occurred after a "
        "defined number of closed bars, the probabilities have changed and the plan should expire.",
        (
            "Set an expiry in closed bars before entry and cancel when the trigger fails to appear.",
            "Re-check the regime and trigger each bar; a stale plan is not a reason to chase.",
        ),
        (
            "Extending a stale plan turns a high-quality setup into a hope trade.",
            "Holiday or stale-feed bars do not count as valid confirmation time.",
        ),
        ("How many closed bars is this thesis valid for, and what cancels it sooner?",),
    ),
    _e(
        "cross_asset_divergence",
        "intermarket",
        "Cross-asset confirmation and divergence",
        "dxy,yields,indices,crypto,correlation,all",
        "Correlated markets can confirm or warn, but the evidence must be supplied and independent. "
        "Divergence lowers confidence; agreement is a tilt, not a vote.",
        (
            "Name only supplied cross-asset evidence and mark missing feeds explicitly.",
            "Never require correlation for a structural setup; never average conflicting assets.",
        ),
        (
            "Correlations change with regime and can break exactly during stress.",
            "A missing feed is not agreement; silence is not confirmation.",
        ),
        ("Which cross-asset evidence is supplied, and does it confirm or diverge?",),
    ),
    _e(
        "range_mean_reversion",
        "regime",
        "Range mean reversion",
        "range,meanreversion,regime,sideways,all",
        "A range is a tested boundary with a midpoint. Fading the edge works only while the range holds; "
        "a close beyond the edge turns the fade into a counter-trend loss.",
        (
            "Require a proven range, a tested edge and a closed-bar rejection before entry.",
            "Target the midpoint first; place invalidation beyond the range extreme.",
        ),
        (
            "In a trend or an expanding squeeze the edge breaks and mean reversion fails.",
            "Averaging into a failing fade turns a small loss into a large one.",
        ),
        ("Is the regime a proven range, and where is the invalidation beyond the edge?",),
    ),
    _e(
        "volatility_squeeze",
        "volatility",
        "Squeeze and expansion state",
        "volatility,atr,squeeze,expansion,all",
        "Volatility cycles between contraction and expansion. A break from contraction needs a closed-bar "
        "confirmation; expansion already far from the mean usually offers pullbacks rather than fresh chases.",
        (
            "Classify ATR as contracting, normal or expanding before choosing breakout or pullback.",
            "Trade the expansion only with a confirmed close and a stop behind the squeeze extreme.",
        ),
        (
            "Low volatility can stay low for a long time; contraction is not a direction.",
            "Chasing an already expanded bar often buys the exhaustion, not the break.",
        ),
        ("Is volatility contracting or expanding, and is this a confirmed break or a chase?",),
    ),
)

_BY_ID: dict[str, KnowledgeEntry] = {entry.id: entry for entry in KNOWLEDGE}

_ASSET_TOKENS: dict[str, str] = {
    "XAUUSD": "gold",
    "BTCUSDT": "crypto",
    "ETHUSDT": "crypto",
    "EURUSD": "fx",
    "GBPUSD": "fx",
    "NAS100": "indices",
    "USO": "oil",
}
_REGIME_TOKENS: dict[str, str] = {
    "TRENDING_UP": "trend",
    "TRENDING_DOWN": "trend",
    "RANGE": "range",
    "TRANSITIONAL": "transitional",
    "UNKNOWN": "",
}
_TF_TOKENS: dict[str, tuple[str, ...]] = {
    "1m": ("1m", "scalp"),
    "5m": ("5m", "scalp"),
    "15m": ("15m", "intraday"),
    "30m": ("intraday",),
    "1h": ("1h", "intraday"),
    "4h": ("4h", "swing"),
    "1d": ("1d", "swing"),
}


def all_entries() -> list[KnowledgeEntry]:
    return list(KNOWLEDGE)


def get_entry(entry_id: str) -> KnowledgeEntry | None:
    return _BY_ID.get(str(entry_id or "").strip().lower())


def categories() -> list[dict[str, Any]]:
    counts: dict[str, int] = {}
    for entry in KNOWLEDGE:
        counts[entry.category] = counts.get(entry.category, 0) + 1
    return [{"id": cat, "entries": counts.get(cat, 0)} for cat in CATEGORIES]


def score_entry(
    entry: KnowledgeEntry,
    *,
    symbol: str | None = None,
    timeframe: str | None = None,
    regime: str | None = None,
    asset_class: str | None = None,
) -> float:
    """Deterministic relevance score for one entry in one market context."""
    score = 1.0 if "all" in entry.tags else 0.0
    if "all" in entry.tags:
        score += 0.25
    asset = (_ASSET_TOKENS.get(str(symbol or "").upper(), "") or str(asset_class or "").lower())
    if asset and asset in entry.tags:
        score += 1.0
    regime_tag = _REGIME_TOKENS.get(str(regime or "").upper(), "")
    if regime_tag and regime_tag in entry.tags:
        score += 1.5
    tf = str(timeframe or "").lower()
    for tag in _TF_TOKENS.get(tf, ()):
        if tag in entry.tags:
            score += 1.0
    return score


def retrieve(
    *,
    symbol: str | None = None,
    timeframe: str | None = None,
    regime: str | None = None,
    asset_class: str | None = None,
    category: str | None = None,
    limit: int = 5,
) -> list[KnowledgeEntry]:
    """The most relevant entries for this context, ordered and capped."""
    pool = [e for e in KNOWLEDGE if category is None or e.category == category]
    ranked = sorted(
        pool,
        key=lambda e: (
            -score_entry(e, symbol=symbol, timeframe=timeframe, regime=regime, asset_class=asset_class),
            e.id,
        ),
    )
    return ranked[: max(1, min(int(limit), 12))]


def prompt_block(
    *,
    symbol: str | None = None,
    timeframe: str | None = None,
    regime: str | None = None,
    asset_class: str | None = None,
    limit: int = 4,
    budget_chars: int = 2200,
) -> str | None:
    """Compact, budgeted trading-knowledge block for a model prompt."""
    picked = retrieve(
        symbol=symbol, timeframe=timeframe, regime=regime, asset_class=asset_class, limit=limit
    )
    if not picked:
        return None
    lines = [
        "TRADING KNOWLEDGE (curated desk library; reference only, never a signal):",
        "Use an entry only when it explains the supplied evidence; cite its id as knowledge_refs only if you used it.",
    ]
    for entry in picked:
        lines.append(f"[{entry.id}] {entry.title} — {entry.core}")
        if entry.apply:
            lines.append(f"  apply: {entry.apply[0]}")
        if entry.failure:
            lines.append(f"  limit: {entry.failure[0]}")
    text = "\n".join(lines)
    if len(text) > budget_chars:
        text = text[: max(0, budget_chars - 3)].rstrip() + "..."
    return text


def stats() -> dict[str, Any]:
    return {
        "version": VERSION,
        "entries": len(KNOWLEDGE),
        "categories": categories(),
        "ids": [entry.id for entry in KNOWLEDGE],
    }


__all__ = [
    "CATEGORIES",
    "KNOWLEDGE",
    "VERSION",
    "KnowledgeEntry",
    "all_entries",
    "categories",
    "get_entry",
    "prompt_block",
    "retrieve",
    "score_entry",
    "stats",
]
