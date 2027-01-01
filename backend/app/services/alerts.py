"""Alert evaluation.

An alert is armed with a price level. A background task compares each armed row
with the live quote and, when the level is crossed, marks it fired and (if the
account has a verified Telegram chat) sends the message. Nothing fires on a
guess: the quote comes from the same feed the chart draws.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlalchemy import select

from app.core.db import SessionLocal
from app.core.timeutil import now_ms
from app.models import Alert, Card, User, UserSettings
from app.services import market, notify

log = logging.getLogger("spt.alerts")

CHECK_SECONDS = 15.0


def evaluate_once(db: Any, *, user_id: str | None = None) -> list[dict[str, Any]]:
    """Fire every armed price alert whose level the market has reached."""
    stmt = select(Alert).where(Alert.state == "armed")
    if user_id:
        stmt = stmt.where(Alert.user_id == user_id)
    fired: list[dict[str, Any]] = []
    for alert in db.scalars(stmt).all():
        if alert.kind not in ("Price", "Plan level"):
            continue
        try:
            price = market.quote(alert.symbol, now_ms())
        except Exception:  # a missing quote must not stop the sweep
            continue
        if price <= 0:
            continue
        # "Reached" means the market is at the level now. The alert stores no
        # reference price, so a tolerance is the honest rule — no hindsight.
        reached = abs(price - alert.level) / max(alert.level, 1e-9) <= 0.0005
        if not reached:
            continue
        alert.state = "fired"
        alert.fired_at = now_ms()
        event: dict[str, Any] = {
            "id": alert.id,
            "user_id": alert.user_id,
            "symbol": alert.symbol,
            "level": alert.level,
            "price": price,
            "kind": alert.kind,
        }
        # A plan-level alert reached its level: re-check the plan on the same
        # sweep, structurally, and carry the verdict with the alert. The card
        # event trail and Telegram both get the real outcome ("is now live" /
        # "still a plan, not a trade" / re-checks used up), never a guess.
        if alert.kind == "Plan level" and alert.card_id:
            card = db.get(Card, alert.card_id)
            user = db.get(User, alert.user_id)
            if card is not None and user is not None and card.state in ("ARMED", "STILL"):
                from app.core.errors import ApiError
                from app.services import plans

                try:
                    result = plans.recheck(db, user, card)
                    event["recheck"] = {
                        "outcome": result.get("outcome"),
                        "message": result.get("message"),
                        "card_id": card.id,
                        "kind": card.kind,
                        "direction": card.direction,
                        "entry": card.entry,
                        "stop": card.stop,
                        "tp1": card.tp1,
                    }
                except ApiError as exc:
                    event["recheck"] = {"outcome": "blocked", "message": exc.message, "card_id": card.id}
                except Exception:  # a failed re-check must not hide the alert itself
                    log.warning("auto re-check failed for card %s", card.id, exc_info=True)
                    event["recheck"] = {
                        "outcome": "blocked",
                        "message": "The automatic re-check could not finish. Open the Terminal and run Analyze.",
                        "card_id": card.id,
                    }
        fired.append(event)
    if fired:
        db.flush()
    return fired


async def _deliver(events: list[dict[str, Any]]) -> None:
    if not events or not notify.telegram_configured():
        return
    with SessionLocal() as db:
        for event in events:
            row = db.get(UserSettings, event["user_id"])
            if not row or not row.telegram_chat_id:
                continue
            text = (
                f"SABAY Analytics alert: {event['symbol']} reached {event['level']} "
                f"(now {event['price']})."
            )
            recheck = event.get("recheck")
            if recheck:
                text += "\nPlan re-check: " + str(recheck.get("message") or "")
                if recheck.get("outcome") == "live":
                    sym = str(recheck.get("symbol", event["symbol"]))
                    text += (
                        "\nTRADE NOW "
                        + str(recheck.get("direction"))
                        + " "
                        + sym
                        + " @ "
                        + str(recheck.get("entry"))
                        + " · SL "
                        + str(recheck.get("stop"))
                        + " · TP1 "
                        + str(recheck.get("tp1"))
                    )
            result = await notify.send_telegram(row.telegram_chat_id, text)
            if not result.get("delivered"):
                log.warning("alert %s: telegram delivery failed (%s)", event["id"], result.get("reason"))


def sweep() -> list[dict[str, Any]]:
    """Evaluate every account's alerts and return what fired (sync, testable)."""
    with SessionLocal() as db:
        events = evaluate_once(db)
        db.commit()
    return events


async def run_forever(stop: asyncio.Event) -> None:
    """Background loop used by the API lifespan."""
    while not stop.is_set():
        try:
            events = await asyncio.to_thread(sweep)
            await _deliver(events)
        except Exception as exc:  # pragma: no cover - the loop must survive anything
            log.warning("alert sweep failed: %s", exc)
        try:
            await asyncio.wait_for(stop.wait(), timeout=CHECK_SECONDS)
        except TimeoutError:
            continue


def armed_card(db: Any, card: Card) -> int:
    """Count the alerts still waiting on one card (used by the UI)."""
    return len(list(db.scalars(select(Alert).where(Alert.card_id == card.id, Alert.state == "armed")).all()))
