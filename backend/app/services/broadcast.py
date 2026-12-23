"""Signals and their notifications, pushed to Telegram.

The desk already had a Telegram client (``notify``) and a loop that fires price
alerts. What was missing is the thing people actually want in a chat window: the
signal itself, once, when it is published.

Rules, all of them deliberate:

* **Only published signals.** ``source == "seed"`` is demo history and never leaves
  the building; a chat message is a claim, and demo rows are not.
* **Once.** ``notified_at`` is stamped on the row, so a restart or a second worker
  cannot send the same setup twice.
* **Fresh only.** A signal older than :data:`STALE_AFTER_MS` is marked skipped rather
  than dropped into a chat as if it were new — a late alert is worse than none.
* **Opt-in.** A chat receives signals only when the account has ``notify_telegram``
  on; unlinking the chat stops the messages on the next sweep.
* **Honest failure.** Telegram being unconfigured or rejecting a chat is logged and
  leaves the row unsent, so nothing reports a delivery that never happened.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from sqlalchemy import select

from app.core.db import SessionLocal
from app.core.timeutil import now_ms
from app.models import Card, Signal, UserSettings
from app.services import notify

log = logging.getLogger("spt.broadcast")

SWEEP_SECONDS = 20.0
#: A setup that could not be delivered within this window is marked skipped. Sending
#: a two-hour-old BUY as if it were live would be a lie about the market.
STALE_AFTER_MS = 15 * 60_000
BATCH = 25


def _money(value: float | None, digits: int = 2) -> str:
    if value is None:
        return "—"
    return f"{value:,.{digits}f}"


def _digits(symbol: str) -> int:
    from app.services import market

    try:
        return int(market.symbol_info(symbol).digits)
    except Exception:
        return 2


def format_signal(signal: Signal, card: Card | None = None) -> str:
    """One message, plain text: levels, the reason, and the strength behind it."""
    digits = _digits(signal.symbol)
    why = _why_of(signal)
    tp1 = card.tp1 if card else signal.target
    tps = [
        tp1,
        card.tp2 if card else why.get("tp2"),
        getattr(card, "tp3", None) if card else why.get("tp3"),
        getattr(card, "tp4", None) if card else why.get("tp4"),
        getattr(card, "tp5", None) if card else why.get("tp5"),
    ]
    lines = [
        f"SABAY | {signal.direction} {signal.symbol} {signal.timeframe}",
        f"entry {_money(signal.entry, digits)}",
        f"stop  {_money(signal.stop, digits)}",
        f"TP1   {_money(tp1, digits)}",
    ]
    for index, level in enumerate(tps[1:], start=2):
        if level is not None:
            lines.append(f"TP{index}   {_money(level, digits)}")
    reasons = [str(item) for item in (why.get("why") or [])][:4]
    if reasons:
        lines.append("why: " + " | ".join(reasons))
    feet: list[str] = []
    if signal.conviction:
        feet.append(str(signal.conviction).lower())
    if signal.regime:
        feet.append(str(signal.regime).lower())
    if why.get("family"):
        feet.append(str(why["family"]))
    if card is not None and card.kind:
        feet.append("trade now" if card.kind == "TRADE_NOW" else card.kind.lower())
    rr = card.rr if card is not None else why.get("rr")
    if isinstance(rr, (int, float)) and rr:
        feet.append(f"{float(rr):.1f}R")
    if feet:
        lines.append(" | ".join(feet))
    lines.append("not financial advice")
    return "\n".join(lines)


def _why_of(signal: Signal) -> dict[str, Any]:
    raw = getattr(signal, "why_json", None)
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except (TypeError, ValueError):
        return {}


def claim(db: Any, *, limit: int = BATCH) -> list[tuple[Signal, Card | None]]:
    """Un-notified published signals, oldest first. Marks the stale ones skipped."""
    rows = list(
        db.scalars(
            select(Signal)
            .where(Signal.notified_at.is_(None))
            .where((Signal.source.is_(None)) | (Signal.source != "seed"))
            .order_by(Signal.opened_at.asc())
            .limit(limit)
        ).all()
    )
    now = now_ms()
    outgoing: list[tuple[Signal, Card | None]] = []
    for signal in rows:
        if now - int(signal.opened_at or 0) > STALE_AFTER_MS:
            # Too old to be news: a message now would be a false claim about *now*.
            signal.notified_at = now
            log.info("signal %s skipped: %.0f min old", signal.id, (now - signal.opened_at) / 60_000)
            continue
        card = db.get(Card, signal.card_id) if signal.card_id else None
        outgoing.append((signal, card))
    if outgoing:
        db.flush()
    return outgoing


def recipients(db: Any, signal: Signal) -> list[str]:
    """Every chat that should hear about this signal.

    A user's own signal goes to their chat only. A desk-wide signal (no owner) goes
    to every linked chat that kept notifications on.
    """
    stmt = select(UserSettings).where(UserSettings.telegram_chat_id.is_not(None))
    stmt = stmt.where(UserSettings.notify_telegram.is_(True))
    if signal.user_id:
        stmt = stmt.where(UserSettings.user_id == signal.user_id)
    chats: list[str] = []
    for row in db.scalars(stmt).all():
        if row.telegram_chat_id:
            chats.append(str(row.telegram_chat_id))
    return chats


async def deliver(db: Any, rows: list[tuple[Signal, Card | None]]) -> dict[str, int]:
    """Send what was claimed. Returns counts, so callers can log the truth."""
    sent = 0
    failed = 0
    skipped = 0
    if not rows:
        return {"sent": 0, "failed": 0, "skipped": 0}
    if not notify.telegram_configured():
        # No bot token: leave the rows un-notified so they go out once it exists,
        # unless they age out (the staleness rule above handles that).
        skipped = len(rows)
        log.info("telegram not configured: %d signal(s) waiting", skipped)
        return {"sent": 0, "failed": 0, "skipped": skipped}

    now = now_ms()
    for signal, card in rows:
        chats = recipients(db, signal)
        if not chats:
            # Nobody to tell yet. Keep it pending: linking a chat within the freshness
            # window should still deliver the setup that sparked it.
            skipped += 1
            continue
        text = format_signal(signal, card)
        delivered_any = False
        for chat in chats:
            result = await notify.send_telegram(chat, text)
            if result.get("delivered"):
                delivered_any = True
            else:
                failed += 1
                log.warning("signal %s → chat %s failed: %s", signal.id, chat, result.get("reason"))
        if delivered_any:
            signal.notified_at = now
            sent += 1
        db.flush()
    return {"sent": sent, "failed": failed, "skipped": skipped}


async def sweep_once() -> dict[str, int]:
    with SessionLocal() as db:
        rows = claim(db)
        counts = await deliver(db, rows)
        db.commit()
    return counts


async def run_forever(stop: asyncio.Event) -> None:
    """Background loop, started with the API lifespan."""
    while not stop.is_set():
        try:
            counts = await sweep_once()
            if counts.get("sent") or counts.get("failed"):
                log.info("broadcast: %s", counts)
        except Exception as exc:  # pragma: no cover - the loop must survive anything
            log.warning("broadcast sweep failed: %s", exc)
        try:
            await asyncio.wait_for(stop.wait(), timeout=SWEEP_SECONDS)
        except TimeoutError:
            continue


async def send_signal(db: Any, signal: Signal) -> dict[str, Any]:
    """Push one signal immediately (an explicit action, never a guess)."""
    if signal.source == "seed":
        return {"delivered": False, "reason": "demo_row"}
    card = db.get(Card, signal.card_id) if signal.card_id else None
    chats = recipients(db, signal)
    if not chats:
        return {"delivered": False, "reason": "no_linked_chat"}
    return await _send_to(db, signal, card, chats)


async def _send_to(db: Any, signal: Signal, card: Card | None, chats: list[str]) -> dict[str, Any]:
    text = format_signal(signal, card)
    delivered = 0
    for chat in chats:
        result = await notify.send_telegram(chat, text)
        if result.get("delivered"):
            delivered += 1
    if delivered:
        signal.notified_at = now_ms()
        db.flush()
    return {"delivered": delivered > 0, "chats": len(chats), "sent": delivered, "text": text}
