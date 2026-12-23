"""Public data contract for the SABAY engine library.

Every engine consumes :class:`MarketData` and returns :class:`EngineOutput`.
The shape is deliberately boring and stable so LLM tools, the API and the
frontend can rely on it.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.engines.errors import EngineStatus

AssetClass = Literal["forex", "metals", "indices", "stocks", "crypto", "commodities"]
ASSET_CLASSES: tuple[str, ...] = ("forex", "metals", "indices", "stocks", "crypto", "commodities")

#: timeframe id -> minutes per bar (1M = calendar month, handled as 30 days)
TIMEFRAMES: dict[str, int] = {
    "1m": 1,
    "3m": 3,
    "5m": 5,
    "15m": 15,
    "30m": 30,
    "1h": 60,
    "2h": 120,
    "4h": 240,
    "6h": 360,
    "8h": 480,
    "12h": 720,
    "1d": 1440,
    "1w": 10080,
    "1M": 43200,
}
Timeframe = Literal["1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "8h", "12h", "1d", "1w", "1M"]

Direction = Literal["bullish", "bearish", "neutral"]
TradeSide = Literal["BUY", "SELL", "NO_TRADE"]


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class Candle(BaseModel):
    """One OHLCV bar. ``open_time`` is the bar's opening instant in UTC."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    open_time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0
    spread: float | None = None
    complete: bool = True
    symbol: str | None = None
    asset_class: AssetClass | None = None
    timeframe: Timeframe | None = None

    @field_validator("open_time")
    @classmethod
    def _tz(cls, value: datetime) -> datetime:
        return _utc(value)

    @field_validator("open", "high", "low", "close", "volume", "spread")
    @classmethod
    def _finite(cls, value: float | None) -> float | None:
        if value is None:
            return None
        if not math.isfinite(value):
            raise ValueError("prices and volume must be finite numbers")
        return float(value)

    @model_validator(mode="after")
    def _ohlc(self) -> Candle:
        if self.high < max(self.open, self.close) or self.low > min(self.open, self.close):
            raise ValueError("OHLC relationship violated: high/low do not contain open/close")
        if self.high < self.low:
            raise ValueError("high must be >= low")
        if self.low <= 0 or self.open <= 0 or self.close <= 0:
            raise ValueError("prices must be positive")
        if self.volume < 0:
            raise ValueError("volume must be >= 0")
        if self.spread is not None and self.spread < 0:
            raise ValueError("spread must be >= 0")
        return self


class MarketData(BaseModel):
    """Validated, chronologically ordered candles for one instrument/timeframe."""

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(min_length=1, max_length=32)
    asset_class: AssetClass
    timeframe: Timeframe
    candles: list[Candle] = Field(default_factory=list)
    provider: str = "unknown"
    digits: int | None = Field(default=None, ge=0, le=12)
    tick_size: float | None = Field(default=None, gt=0)
    volume_kind: Literal["exchange", "tick", "unknown"] = "unknown"
    retrieved_at: datetime | None = None

    @field_validator("symbol")
    @classmethod
    def _symbol(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned:
            raise ValueError("symbol must not be empty")
        allowed = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-/")
        if any(ch not in allowed for ch in cleaned):
            raise ValueError("symbol contains unsupported characters")
        return cleaned

    @field_validator("retrieved_at")
    @classmethod
    def _retrieved(cls, value: datetime | None) -> datetime | None:
        return _utc(value) if value else None

    @model_validator(mode="after")
    def _ordered(self) -> MarketData:
        previous: datetime | None = None
        for candle in self.candles:
            if previous is not None and candle.open_time <= previous:
                raise ValueError("candles must be strictly ascending with no duplicate timestamps")
            previous = candle.open_time
        return self

    # ------------------------------------------------------------------ api
    @property
    def completed(self) -> list[Candle]:
        return [c for c in self.candles if c.complete]

    @property
    def last(self) -> Candle | None:
        return self.candles[-1] if self.candles else None

    @property
    def first(self) -> Candle | None:
        return self.candles[0] if self.candles else None

    @property
    def last_closed(self) -> Candle | None:
        completed = self.completed
        return completed[-1] if completed else None

    def completed_view(self) -> MarketData:
        """Copy containing only completed candles (the default analysis input)."""
        if all(c.complete for c in self.candles):
            return self
        return self.model_copy(update={"candles": self.completed})

    def warm(self) -> int:
        return len(self.completed)

    def slice(self, count: int) -> MarketData:
        return self.model_copy(update={"candles": self.candles[-count:]})

    def bars_for(self, timeframe: str) -> int | None:
        """How many bars of this series fit one bar of ``timeframe``."""
        base = TIMEFRAMES.get(self.timeframe)
        other = TIMEFRAMES.get(timeframe)
        if not base or not other or other % base:
            return None
        return other // base


class EngineEvidence(BaseModel):
    """One checkable statement supporting (or contradicting) a result."""

    model_config = ConfigDict(extra="forbid")

    kind: str
    statement: str
    value: float | int | str | bool | None = None
    reference_time: datetime | None = None
    source: str = "engine"


class EngineWarning(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    message: str
    details: dict[str, Any] | None = None


class DataQualityReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bars: int
    completed_bars: int
    first_time: datetime | None = None
    last_time: datetime | None = None
    duplicate_timestamps: int = 0
    gaps_detected: int = 0
    gap_examples: list[dict[str, Any]] = Field(default_factory=list)
    invalid_values: int = 0
    freshness_seconds: float | None = None
    volume_kind: Literal["exchange", "tick", "unknown"] = "unknown"
    provider: str = "unknown"
    notes: list[str] = Field(default_factory=list)


class EngineMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    version: str
    description: str
    category: str
    requires: list[str] = Field(default_factory=list)
    min_bars: int = 1
    parameters: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)


class EngineInput(BaseModel):
    """Request contract for running an engine."""

    model_config = ConfigDict(extra="forbid")

    data: MarketData
    overrides: dict[str, Any] = Field(default_factory=dict)
    options: dict[str, Any] = Field(default_factory=dict)
    completed_only: bool = True


class EngineErrorInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    message: str
    details: dict[str, Any] | None = None


class EngineOutput(BaseModel):
    """Uniform result envelope returned by every engine."""

    model_config = ConfigDict(extra="forbid")

    engine_id: str
    engine_name: str
    engine_version: str
    category: str
    status: EngineStatus
    symbol: str
    asset_class: str
    timeframe: str
    config_version: str
    parameters: dict[str, Any]
    calculated_at: datetime
    input_timestamp: datetime | None = None
    results: dict[str, Any] = Field(default_factory=dict)
    evidence: list[EngineEvidence] = Field(default_factory=list)
    warnings: list[EngineWarning] = Field(default_factory=list)
    data_quality: DataQualityReport | None = None
    error: EngineErrorInfo | None = None
    duration_ms: float = 0.0
    deterministic_key: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == "success"


class TradingPlan(BaseModel):
    """A proposed actionable plan, validated by the risk engine only."""

    model_config = ConfigDict(extra="forbid")

    symbol: str
    asset_class: AssetClass
    timeframe: Timeframe
    side: Literal["BUY", "SELL"]
    entry: float = Field(gt=0)
    stop_loss: float = Field(gt=0)
    tp1: float = Field(gt=0)
    tp2: float = Field(gt=0)
    #: Five-target ladder. TP3..TP5 are optional only so legacy two-target
    #: payloads stay readable; every plan the desk produces fills all five.
    tp3: float | None = Field(default=None, gt=0)
    tp4: float | None = Field(default=None, gt=0)
    tp5: float | None = Field(default=None, gt=0)
    confidence: float | None = Field(default=None, ge=0, le=1)
    rationale: list[str] = Field(default_factory=list)
    invalidation: list[str] = Field(default_factory=list)
    created_at: datetime | None = None
    evidence_refs: list[str] = Field(default_factory=list)


class ValidationIssue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    message: str
    severity: Literal["error", "warning"] = "error"


class PlanValidation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    valid: bool
    status: EngineStatus
    issues: list[ValidationIssue] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)


def utcnow() -> datetime:
    return datetime.now(tz=UTC)
