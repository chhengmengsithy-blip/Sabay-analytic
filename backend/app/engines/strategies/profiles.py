"""Risk profiles and trading styles.

Two independent axes, both explicit:

- **Risk profile** answers *how much of the account and how much evidence* is
  required: risk per trade, minimum score (signal density), stop width ceiling,
  spread and extension tolerance, volatility ceiling.
- **Trading style** answers *how long the trade is meant to live*: which
  timeframes are in scope, how targets and stops are scaled, and how many bars a
  setup stays valid before it is stale.

Nothing here is a new rule engine. The numbers are handed to
:func:`app.engines.strategies.setups.build`, and the account risk is handed to the existing
sizing helper. The validator in :mod:`app.engines.risk` remains the final word.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

VERSION = "1.0.0"


@dataclass(frozen=True, slots=True)
class RiskProfile:
    """How much risk the desk may take, and how strict the entry must be."""

    id: str
    label: str
    description: str
    #: Percent of account balance risked on one trade.
    risk_percent: float
    #: Minimum blended quality score for a setup to be published.
    min_score: float
    #: Minimum reward:risk for TP1.
    min_rr: float
    #: Widest acceptable stop, in ATR. A wider stop means less size for the same risk.
    max_stop_atr: float
    #: Spread may consume at most this share of the risked distance.
    max_spread_share: float
    #: Entry may not sit further than this from the 20-EMA.
    max_extension_atr: float
    #: ATR as a multiple of its median before entries are refused.
    volatility_ceiling: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "description": self.description,
            "risk_percent": self.risk_percent,
            "min_score": self.min_score,
            "min_rr": self.min_rr,
            "max_stop_atr": self.max_stop_atr,
            "max_spread_share": self.max_spread_share,
            "max_extension_atr": self.max_extension_atr,
            "volatility_ceiling": self.volatility_ceiling,
        }


@dataclass(frozen=True, slots=True)
class TradingStyle:
    """How long the trade is meant to live."""

    id: str
    label: str
    description: str
    timeframes: tuple[str, ...]
    #: Applied to the family's stop multiple (ATR × spec.stop_atr × this).
    stop_scale: float
    #: Applied to every target multiple.
    target_scale: float
    #: How long a published setup stays valid, in bars of its own timeframe.
    expiry_bars: int
    #: Hard ceiling on hold, in bars — the reason this is not "until it hits".
    max_hold_bars: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "description": self.description,
            "timeframes": list(self.timeframes),
            "stop_scale": self.stop_scale,
            "target_scale": self.target_scale,
            "expiry_bars": self.expiry_bars,
            "max_hold_bars": self.max_hold_bars,
        }


PROFILES: tuple[RiskProfile, ...] = (
    RiskProfile(
        id="low",
        label="Low risk",
        description="Small size, only well-evidenced setups. Fewer signals, wider margin for error.",
        risk_percent=0.35,
        # Measured, not guessed: walk-forward over 28 pairs (see
        # scripts/measure_signal_quality.py) put the score floor at ~0.70 for a
        # positive expectancy; the cautious profile keeps a margin above it.
        min_score=0.72,
        min_rr=1.5,
        max_stop_atr=2.0,
        max_spread_share=0.06,
        max_extension_atr=2.0,
        volatility_ceiling=2.0,
    ),
    RiskProfile(
        id="medium",
        label="Medium risk",
        description="The desk default: balanced evidence, normal size.",
        risk_percent=0.75,
        # 0.70 is where the record turns: below it the sampled setups lost money
        # (26-28% win, E[R] -0.27), at 0.70 they broke even or better (47-51% win).
        min_score=0.70,
        min_rr=1.35,
        max_stop_atr=2.5,
        max_spread_share=0.12,
        # Matches the desk's long-standing hard ceiling: a genuine trend entry can
        # sit 3+ ATR from its mean, and the score already penalises the distance.
        max_extension_atr=4.0,
        volatility_ceiling=2.5,
    ),
    RiskProfile(
        id="high",
        label="High risk",
        description="Larger size and a lower evidence bar. More signals, more losses accepted.",
        risk_percent=1.5,
        # Aggressive still means above the measured losing band.
        min_score=0.66,
        min_rr=1.25,
        max_stop_atr=3.5,
        max_spread_share=0.18,
        max_extension_atr=5.0,
        volatility_ceiling=3.5,
    ),
)

STYLES: tuple[TradingStyle, ...] = (
    TradingStyle(
        id="scalper",
        label="Scalper",
        description="1m–15m only. Tight stops, quick targets, a setup expires fast.",
        timeframes=("1m", "5m", "15m"),
        # Tighter stop, same R multiple: the target is closer in price because the
        # risk is smaller, not because the trade is asked to accept less than 1.5R.
        stop_scale=0.8,
        target_scale=1.0,
        expiry_bars=3,
        max_hold_bars=24,
    ),
    TradingStyle(
        id="intraday",
        label="Intraday",
        description="5m–4h. Closed inside the session; the desk default.",
        timeframes=("5m", "15m", "1h", "4h"),
        stop_scale=1.0,
        target_scale=1.0,
        expiry_bars=8,
        max_hold_bars=48,
    ),
    TradingStyle(
        id="swing",
        label="Swing",
        description="1h–1d. Wider stops, larger targets, a setup is valid for longer.",
        timeframes=("1h", "4h", "1d"),
        stop_scale=1.3,
        target_scale=1.4,
        expiry_bars=20,
        max_hold_bars=160,
    ),
)

#: Five-target R ladder per trading style. Each tuple obeys the desk bands:
#: TP1 0.5-1R, TP2 1-1.5R, TP3 (1.5,2]R, TP4 (2,2.5]R, TP5 (2.5,3]R.
#: Swing targets sit higher inside the same bands than scalp/intraday.
STYLE_TARGET_LADDER: dict[str, tuple[float, float, float, float, float]] = {
    "scalper": (0.7, 1.2, 1.7, 2.2, 2.7),
    "intraday": (0.8, 1.25, 1.75, 2.25, 2.75),
    "swing": (0.9, 1.4, 1.9, 2.4, 2.9),
}

DEFAULT_PROFILE = "medium"
DEFAULT_STYLE = "intraday"

_BY_PROFILE = {profile.id: profile for profile in PROFILES}
_BY_STYLE = {style.id: style for style in STYLES}


def get_profile(profile_id: str | None) -> RiskProfile:
    """Resolve a profile id. Unknown ids fall back to the default, never to a guess."""
    return _BY_PROFILE.get(str(profile_id or "").lower(), _BY_PROFILE[DEFAULT_PROFILE])


def get_style(style_id: str | None) -> TradingStyle:
    return _BY_STYLE.get(str(style_id or "").lower(), _BY_STYLE[DEFAULT_STYLE])


def style_supports(style: TradingStyle, timeframe: str) -> bool:
    return timeframe in style.timeframes


def catalogue() -> dict[str, Any]:
    """Everything the UI needs to render the two selectors."""
    return {
        "version": VERSION,
        "defaults": {"profile": DEFAULT_PROFILE, "style": DEFAULT_STYLE},
        "profiles": [profile.to_dict() for profile in PROFILES],
        "styles": [style.to_dict() for style in STYLES],
    }


def combined(profile_id: str | None, style_id: str | None) -> dict[str, Any]:
    """The resolved pair as one dict, for the cycle payload and the UI."""
    profile = get_profile(profile_id)
    style = get_style(style_id)
    return {
        "profile": profile.to_dict(),
        "style": style.to_dict(),
        "resolved_from": {"profile": profile_id, "style": style_id},
    }
