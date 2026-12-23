"""The single authoritative decision pipeline, as an auditable stage trace.

Order (fixed, each stage can veto publication but never invent data):

    Data → Validation (decision.assess)
        → TA / Structure (market_intel.validate: indicators + StructureEngine)
        → ICT / SMC (ICTEngine, SMCEngine)
        → Risk (engines.risk.validate_trading_plan, strict inputs)
        → LLM / Consensus (caller-supplied agent outcome, if any)
        → Final validation (engine_checks.audit_levels + two TPs + R:R >= 1:1)
        → Publication verdict (decision.publication_gate)

The deterministic structural ladder remains the only source of side and prices.
The LLM and its vote are commentary/consensus: a disagreement is recorded as a
conflict and can never overwrite the ladder's numbers or publish a side the
ladder did not produce. Outcome tracking then belongs to ``grading``.

``evaluate_card()`` is what the card publisher calls; ``trace`` travels in API
payloads so any decision can be replayed from its recorded stages.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal, cast

from app.core.config import settings as cfg
from app.engines.portfolio import validate_portfolio_exposure
from app.engines.risk import validate_trading_plan
from app.engines.schemas import TradingPlan
from app.services import decision, engine, engine_checks, market, market_intel

PIPELINE_VERSION = "pipeline/10.0.0"


def _risk_verdict(
    symbol: str,
    timeframe: str,
    card: Any,
    *,
    open_positions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if card is None or getattr(card, "refused", False):
        return {"status": "NOT_EVALUATED", "errors": [], "warnings": ["no priced plan"], "metrics": {}}
    side = str(getattr(card, "direction", "")).upper()
    if side not in {"BUY", "SELL"}:
        return {"status": "NOT_EVALUATED", "errors": [], "warnings": ["no side"], "metrics": {}}
    info = market.symbol_info(symbol)
    try:
        plan = TradingPlan(
            symbol=info.id,
            asset_class=engine._asset_class(info.id),
            timeframe=engine._timeframe_bucket(timeframe),
            side=cast(Literal["BUY", "SELL"], side),
            entry=float(card.entry),
            stop_loss=float(card.stop),
            tp1=float(card.tp1),
            tp2=float(card.tp2),
            tp3=getattr(card, "tp3", None),
            tp4=getattr(card, "tp4", None),
            tp5=getattr(card, "tp5", None),
        )
        result = validate_trading_plan(
            plan,
            atr_value=float(getattr(card, "atr", 0.0) or 0.0) or None,
            spread=None if cfg.env == "test" else market.spread(symbol),
            require_inputs=True,
        )
        # Correlated-cluster and total-book budget check. The desk sizes at the
        # risk config's maximum (1.0% per trade) when no account risk is supplied;
        # open positions come from the caller's active desk signals, never invented.
        # Same-symbol handling stays with the one-active-trade guard in plans, so
        # this stage looks at correlated clusters and total book risk only.
        others = [
            row
            for row in (open_positions or [])
            if str(row.get("symbol") or "").upper() != info.id
        ]
        portfolio = validate_portfolio_exposure(
            new_position={"symbol": info.id, "side": side, "risk_percent": 1.0},
            open_positions=cast(list[Mapping[str, Any]], others),
        )
    except Exception as exc:
        return {"status": "REJECTED", "errors": [f"validator error: {exc}"[:180]], "warnings": [], "metrics": {}}
    errors = [issue.message for issue in result.issues if issue.severity == "error"]
    warnings = [issue.message for issue in result.issues if issue.severity != "error"]
    for issue in portfolio.get("issues") or []:
        message = str(issue.get("message") or "portfolio limit")
        if issue.get("severity") == "error":
            errors.append(f"portfolio: {message}")
        else:
            warnings.append(f"portfolio: {message}")
    status = "REJECTED" if errors else ("CONDITIONAL" if warnings else "APPROVED")
    metrics = dict(result.metrics or {})
    metrics["portfolio"] = {
        "ok": portfolio.get("ok"),
        "cluster": portfolio.get("cluster"),
        "projected_cluster_risk_percent": portfolio.get("projected_cluster_risk_percent"),
        "projected_total_risk_percent": portfolio.get("projected_total_risk_percent"),
    }
    return {"status": status, "errors": errors, "warnings": warnings, "metrics": metrics}


def evaluate_card(
    symbol: str,
    timeframe: str,
    card: Any,
    *,
    bars: list[dict[str, Any]] | None = None,
    price: float | None = None,
    llm: dict[str, Any] | None = None,
    open_positions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run every stage over a priced card and return the trace + publication verdict."""
    trace: list[dict[str, Any]] = []
    info = market.symbol_info(symbol)
    close_price = float(price) if price is not None else market.quote(info.id)

    dq = decision.assess(
        info.id,
        timeframe,
        bars=bars,
        now_ms=market.now_ms(),
        require_quote=False if cfg.env == "test" else None,
    )
    trace.append(
        {
            "stage": "data",
            "ok": bool(dq["usable"]),
            "reasons": list(dq["reasons"]),
            "warnings": list(dq["warnings"]),
        }
    )

    validated = market_intel.validate(info.id, timeframe, bars=bars, now_ms=market.now_ms())
    trace.append(
        {
            "stage": "technical_structure",
            "ok": bool(validated.get("available")) and (validated.get("structure") or {}).get("status") == "success",
            "trend": (validated.get("structure") or {}).get("trend"),
            "last_label": (validated.get("structure") or {}).get("last_label"),
            "indicators": {
                "rsi14": (validated.get("indicators") or {}).get("rsi14"),
                "atr14": (validated.get("indicators") or {}).get("atr14"),
            },
            "closed_bars_only": validated.get("closed_bars_only", True),
        }
    )
    trace.append(
        {
            "stage": "ict_smc",
            "ok": (
                (validated.get("ict") or {}).get("status") == "success"
                and (validated.get("smc") or {}).get("status") == "success"
            ),
            "location": validated.get("location"),
            "order_blocks": len((validated.get("smc") or {}).get("order_blocks") or []),
            "fvg_active": len((validated.get("ict") or {}).get("fvg_active") or []),
            "lookahead_free": validated.get("lookahead_free", True),
        }
    )

    risk = _risk_verdict(info.id, timeframe, card, open_positions=open_positions)
    trace.append({"stage": "risk", "ok": risk["status"] != "REJECTED", **risk})

    # LLM / consensus stage: never overrides prices or the ladder's side.
    llm_block: dict[str, Any] = {"present": False}
    consensus_ok = True
    if llm:
        llm_decision = str(llm.get("decision") or "").upper()
        llm_side = (
            "BUY"
            if llm_decision in {"BUY", "BUY_LIMIT"}
            else "SELL"
            if llm_decision in {"SELL", "SELL_LIMIT"}
            else None
        )
        structural_side = str(getattr(card, "direction", "") or "").upper()
        agrees = llm_side is None or llm_side == structural_side
        consensus_ok = agrees
        llm_block = {
            "present": True,
            "decision": llm_decision,
            "side": llm_side,
            "confidence": llm.get("confidence"),
            "agrees": agrees,
            "provenance": llm.get("provenance"),
        }
    trace.append({"stage": "llm_consensus", "ok": consensus_ok, **llm_block})

    # Final validation: geometry from the one engine audit; two distinct TPs; R:R >= 1.
    geometry_ok = False
    geometry_failed: list[str] = []
    if card is not None and not getattr(card, "refused", False):
        side = str(getattr(card, "direction", "")).upper()
        if side in {"BUY", "SELL"}:
            audit = engine_checks.audit_levels(
                direction=side,
                entry=float(card.entry),
                stop=float(card.stop),
                tp1=float(card.tp1),
                tp2=float(card.tp2),
                tp3=getattr(card, "tp3", None),
                tp4=getattr(card, "tp4", None),
                tp5=getattr(card, "tp5", None),
                price=close_price,
                atr=float(getattr(card, "atr", 0.0) or 0.0),
            )
            geometry_ok = bool(audit["ok"])
            geometry_failed = list(audit.get("failed") or [])
        else:
            geometry_failed = ["no directional side"]
    else:
        geometry_failed = ["refused plan"]
    trace.append({"stage": "final_validation", "ok": geometry_ok, "failed": geometry_failed})

    gate = decision.publication_gate(info.id, timeframe, now_ms=market.now_ms())
    publishable = (
        bool(gate["allowed"])
        and bool(dq["usable"])
        and geometry_ok
        and risk["status"] != "REJECTED"
        and card is not None
        and not getattr(card, "refused", False)
        and consensus_ok
    )
    trace.append(
        {
            "stage": "publication",
            "ok": publishable,
            "allowed": bool(gate["allowed"]),
            "block_reason": gate.get("block_reason"),
        }
    )
    return {
        "version": PIPELINE_VERSION,
        "symbol": info.id,
        "timeframe": timeframe,
        "publishable": publishable,
        "risk_status": risk["status"],
        "risk_errors": risk["errors"],
        "risk_warnings": risk["warnings"],
        "llm": llm_block,
        "data_quality": dq,
        "trace": trace,
    }
