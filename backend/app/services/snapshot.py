"""One timestamp-aligned market snapshot, and the evidence that cites it.

Why this module exists
----------------------
The analyzer used to build its context twice: `chart_read` assembled a series from
a screenshot and compared it to live bars with a percentage offset, while
`desk_llm` built its own context for the written read. Two builders means two
"current markets", and no way to say which claim came from which data.

This module is the single contract both paths use:

``MarketSnapshot``  the bars, the bar they are closed to, the provider, the age
``data_quality``    whether that snapshot may be traded on, and why not
``EvidenceItem``    one claim, with its source, its kind, and the snapshot it saw
``EvidenceRegistry`` the collection, de-duplicated, grouped by kind

Kinds are deliberately narrow, because "the model said so" and "the engine
measured it" are not the same evidence:

``observed``   read off the chart or a provider directly (a candle, a price axis)
``inferred``   derived by a rule from observed data (a swing high, a zone)
``confirmed``  observed *and* independently corroborated (engine + structure)
``uncertain``  ambiguous, stale, or below the desk's confidence floor

Nothing here is allowed to look forward: a snapshot is closed to the last
*completed* candle, and every bar in it is at or before that time.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Literal

from app.services import market

EVIDENCE_KINDS = ("observed", "inferred", "confirmed", "uncertain")
EvidenceKind = Literal["observed", "inferred", "confirmed", "uncertain"]


# --------------------------------------------------------------- bar alignment


def closed_bars(bars: Iterable[dict[str, Any]], timeframe: str, now: int | None = None) -> list[dict[str, Any]]:
    """Drop the forming candle, sort, and remove duplicate timestamps.

    A provider can hand back a partially formed bar, an out-of-order row, or the
    same minute twice. Any of those silently poisons an ATR, a swing, or a signal,
    and the failure looks like a bad read rather than bad data.
    """
    now = market.now_ms() if now is None else now
    step = market.TIMEFRAME_MINUTES.get(timeframe, 15) * 60_000
    seen: dict[int, dict[str, Any]] = {}
    for bar in bars:
        stamp = int(bar["t"])
        # A bar whose bucket has not closed yet is not evidence.
        if stamp + step > now:
            continue
        seen[stamp] = bar
    return [seen[key] for key in sorted(seen)]


def bars_hash(bars: list[dict[str, Any]]) -> str:
    """A short fingerprint of the series, so two reads can be compared."""
    digest = hashlib.sha1()
    for bar in bars:
        row = f"{bar['t']}:{bar.get('o')}:{bar.get('h')}:{bar.get('l')}:{bar.get('c')}:{bar.get('v', 0)}"
        digest.update(row.encode())
    return digest.hexdigest()[:16]


# ----------------------------------------------------------------- the snapshot


@dataclass(frozen=True)
class MarketSnapshot:
    """The one market a read is allowed to look at."""

    symbol: str
    timeframe: str
    as_of: int
    bars: tuple[dict[str, Any], ...]
    provider: str
    data_status: str
    provider_ts: int | None = None
    received_at: int | None = None
    source: str = "live feed"
    closed_only: bool = True
    fingerprint: str = ""

    def as_payload(self) -> dict[str, Any]:
        """The part that travels in an API response: never the whole series."""
        return {
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "as_of": self.as_of,
            "bars": len(self.bars),
            "provider": self.provider,
            "data_status": self.data_status,
            "provider_ts": self.provider_ts,
            "received_at": self.received_at,
            "source": self.source,
            "closed_bars_only": self.closed_only,
            "fingerprint": self.fingerprint,
        }


def snapshot(
    symbol: str,
    timeframe: str,
    count: int = 260,
    *,
    now: int | None = None,
    bars: list[dict[str, Any]] | None = None,
    source: str = "live feed",
) -> MarketSnapshot:
    """Build the snapshot every downstream claim will cite."""
    now = market.now_ms() if now is None else now
    info = market.symbol_info(symbol)
    if bars is None:
        # One read path for the series: `market.candles` is the provider call with its
        # own cache. `market.chart` is consulted only for provenance — provider, status
        # and timestamps — so a warm chart cache can never substitute a different
        # series for the one the engines and the model are being measured against.
        raw = market.candles(info.id, timeframe, count)
        chart = market.chart(info.id, timeframe, count) or {}
        source_info = market.source(info.id)
        provider = str(chart.get("provider") or source_info.get("provider") or "unknown")
        status = str(chart.get("data_status") or source_info.get("data_status") or "UNKNOWN")
        provider_ts = chart.get("provider_ts") or source_info.get("provider_ts")
        received_at = chart.get("received_at") or source_info.get("received_at")
    else:
        raw = bars
        provider = source
        status = "SCREENSHOT"
        provider_ts = None
        received_at = now

    aligned = closed_bars(raw, timeframe, now=now)
    return MarketSnapshot(
        symbol=info.id,
        timeframe=timeframe,
        as_of=int(aligned[-1]["t"]) if aligned else 0,
        bars=tuple(aligned),
        provider=provider,
        data_status=status,
        provider_ts=provider_ts,
        received_at=received_at,
        source=source,
        closed_only=True,
        fingerprint=bars_hash(aligned),
    )


# ----------------------------------------------------------------- data quality


def _session_closed(symbol: str, now: int) -> bool:
    from datetime import UTC, datetime

    try:
        info = market.symbol_info(symbol)
    except Exception:
        return False
    if getattr(info, "session", "") == "24/7":
        return False
    return datetime.fromtimestamp(now / 1000, tz=UTC).weekday() >= 5


def data_quality(snap: MarketSnapshot, now: int | None = None) -> dict[str, Any]:
    """May this snapshot be traded on? The answer, and the reason, in one place."""
    now = market.now_ms() if now is None else now
    minutes = market.TIMEFRAME_MINUTES.get(snap.timeframe, 15)
    limit = minutes * 1.5
    if not snap.bars:
        return {
            "usable": False,
            "reason": "no closed bars in this snapshot",
            "as_of": snap.as_of,
            "bars": 0,
            "closed_bars_only": True,
            "provider": snap.provider,
            "data_status": snap.data_status,
            "fingerprint": snap.fingerprint,
        }
    age_minutes = max(0.0, (now - snap.as_of) / 60_000 - minutes)
    closed = _session_closed(snap.symbol, now)
    stale = age_minutes > limit and not closed
    usable = not stale and snap.data_status not in {"OFFLINE", "UNAVAILABLE"}
    reason = None
    if stale:
        reason = (
            f"the last {snap.timeframe} bar is {age_minutes / minutes:.1f} bars old; "
            "the provider is not publishing"
        )
    elif snap.data_status in {"OFFLINE", "UNAVAILABLE"}:
        reason = f"the provider reports {snap.data_status.lower()} for this instrument"
    return {
        "usable": usable,
        "reason": reason,
        "as_of": snap.as_of,
        "bars": len(snap.bars),
        "age_minutes": round(age_minutes, 1),
        "age_bars": round(age_minutes / minutes, 2),
        "limit_minutes": limit,
        "stale": stale,
        "market_closed": closed,
        "closed_bars_only": True,
        "provider": snap.provider,
        "data_status": snap.data_status,
        "fingerprint": snap.fingerprint,
        "note": (
            "the session is closed, so this is the last price of the week rather than a dead feed"
            if closed
            else None
        ),
    }


# -------------------------------------------------------------------- evidence


@dataclass(frozen=True)
class EvidenceItem:
    """One claim, told apart by where it came from and how sure it is."""

    kind: EvidenceKind
    source: str
    claim: str
    value: Any = None
    detail: str | None = None
    as_of: int | None = None
    fingerprint: str | None = None
    refs: tuple[str, ...] = ()

    def as_payload(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "source": self.source,
            "claim": self.claim,
            "value": self.value,
            "detail": self.detail,
            "as_of": self.as_of,
            "fingerprint": self.fingerprint,
            "refs": list(self.refs),
        }


@dataclass
class EvidenceRegistry:
    """Every claim the read makes, in one list, with the duplicates collapsed."""

    as_of: int | None = None
    fingerprint: str | None = None
    items: list[EvidenceItem] = field(default_factory=list)
    _seen: set[tuple[str, str]] = field(default_factory=set, repr=False)

    def add(
        self,
        kind: EvidenceKind,
        source: str,
        claim: str,
        *,
        value: Any = None,
        detail: str | None = None,
        as_of: int | None = None,
        refs: Iterable[str] = (),
    ) -> EvidenceItem | None:
        """Add one claim. The same engine saying the same thing twice is one claim."""
        if kind not in EVIDENCE_KINDS:
            raise ValueError(f"unknown evidence kind: {kind}")
        key = (source, claim)
        if key in self._seen:
            # The same claim arriving with a stronger warrant is an upgrade, not a
            # second piece of evidence: counting it twice is how a read talks itself
            # into confidence it did not earn.
            existing = next(item for item in self.items if (item.source, item.claim) == key)
            if kind == "confirmed" and existing.kind != "confirmed":
                upgraded = EvidenceItem(
                    kind="confirmed",
                    source=existing.source,
                    claim=existing.claim,
                    value=existing.value,
                    detail=detail or existing.detail,
                    as_of=existing.as_of,
                    fingerprint=existing.fingerprint,
                    refs=existing.refs,
                )
                self.items[self.items.index(existing)] = upgraded
                return upgraded
            return None
        self._seen.add(key)
        item = EvidenceItem(
            kind=kind,
            source=source,
            claim=claim,
            value=value,
            detail=detail,
            as_of=self.as_of if as_of is None else as_of,
            fingerprint=self.fingerprint,
            refs=tuple(refs),
        )
        self.items.append(item)
        return item

    def of_kind(self, kind: EvidenceKind) -> list[EvidenceItem]:
        return [item for item in self.items if item.kind == kind]

    def by_source(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for item in self.items:
            counts[item.source] = counts.get(item.source, 0) + 1
        return counts

    def summary(self) -> dict[str, Any]:
        return {
            "total": len(self.items),
            "by_kind": {kind: len(self.of_kind(kind)) for kind in EVIDENCE_KINDS},  # type: ignore[arg-type]
            "by_source": self.by_source(),
            "as_of": self.as_of,
            "fingerprint": self.fingerprint,
        }

    def as_payload(self) -> list[dict[str, Any]]:
        return [item.as_payload() for item in self.items]


def registry_for(snap: MarketSnapshot) -> EvidenceRegistry:
    """A registry already bound to the snapshot it may cite."""
    return EvidenceRegistry(as_of=snap.as_of, fingerprint=snap.fingerprint)
