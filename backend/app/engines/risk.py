"""Risk management and trading-plan validation.

The engine validates a proposed plan. It never sizes an order against an
unverified contract table: contract specifications must be supplied explicitly,
otherwise position sizing returns an explicit ``unavailable`` status.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.engines.analyzers._common import evidence, fmt
from app.engines.base import BaseEngine, ComputeResult
from app.engines.config import IndicatorConfig
from app.engines.data import arrays_for
from app.engines.errors import InvalidInputError
from app.engines.indicators.volatility import atr as atr_series
from app.engines.schemas import (
    MarketData,
    PlanValidation,
    TradingPlan,
    ValidationIssue,
)
from app.engines.targets import ladder_band_issues, ladder_r_multiples


@dataclass(frozen=True, slots=True)
class RiskConfig:
    """Explicit, validated risk configuration."""

    min_reward_risk: float = 1.35
    max_risk_percent: float = 1.0
    atr_stop_multiple: float = 1.5
    structure_buffer_atr: float = 0.25
    max_spread_atr: float = 0.20
    max_stop_atr: float = 4.0
    min_stop_atr: float = 0.25

    def validate(self) -> None:
        if self.min_reward_risk < 1.0:
            raise ValueError("min_reward_risk must be at least 1.0 (1:1 reward-to-risk)")
        if self.max_stop_atr <= self.min_stop_atr:
            raise ValueError("max_stop_atr must be greater than min_stop_atr")
        if not 0 < self.max_risk_percent <= 100:
            raise ValueError("max_risk_percent must be in (0, 100]")
        if self.atr_stop_multiple <= 0 or self.structure_buffer_atr < 0:
            raise ValueError("stop multiples must be non-negative")
        if self.max_spread_atr <= 0:
            raise ValueError("max_spread_atr must be positive")


class ContractSpec(BaseModel):
    """Instrument specification supplied by the caller or broker integration."""

    model_config = ConfigDict(extra="forbid")

    symbol: str
    asset_class: str
    contract_size: float = Field(gt=0)
    tick_size: float = Field(gt=0)
    tick_value: float = Field(gt=0, description="Account-currency value of one tick for one contract")
    min_lot: float = Field(default=0.01, gt=0)
    lot_step: float = Field(default=0.01, gt=0)
    account_currency: str = "USD"
    source: str = "caller-supplied"


def atr_stop(side: Literal["BUY", "SELL"], entry: float, atr_value: float, multiple: float) -> float:
    if atr_value <= 0:
        raise ValueError("ATR must be positive")
    return entry - multiple * atr_value if side == "BUY" else entry + multiple * atr_value


def structure_stop(side: Literal["BUY", "SELL"], structure_level: float, buffer_value: float) -> float:
    """Stop just beyond a structural level (the level itself must be respected)."""
    return structure_level - buffer_value if side == "BUY" else structure_level + buffer_value


def position_size(
    *,
    balance: float,
    risk_percent: float,
    stop_distance: float,
    contract: ContractSpec,
) -> dict[str, Any]:
    """Lots from account risk. Requires a supplied contract specification."""
    if balance <= 0 or risk_percent <= 0 or stop_distance <= 0:
        raise ValueError("balance, risk_percent and stop_distance must be positive")
    risk_money = balance * risk_percent / 100.0
    risk_per_contract = stop_distance / contract.tick_size * contract.tick_value
    if risk_per_contract <= 0:
        return {"status": "unavailable", "reason": "risk per contract is zero"}
    raw_lots = risk_money / risk_per_contract
    steps = int(raw_lots / contract.lot_step)
    lots = round(steps * contract.lot_step, 8)
    if lots < contract.min_lot:
        return {
            "status": "unavailable",
            "reason": "calculated size is below the minimum tradable lot",
            "raw_lots": round(raw_lots, 6),
            "min_lot": contract.min_lot,
        }
    return {
        "status": "ok",
        "lots": lots,
        "risk_money": round(risk_money, 2),
        "risk_per_contract": round(risk_per_contract, 4),
        "raw_lots": round(raw_lots, 6),
        "contract": contract.model_dump(),
    }


def validate_trading_plan(
    plan: TradingPlan,
    *,
    risk: RiskConfig | None = None,
    atr_value: float | None = None,
    spread: float | None = None,
    account: Mapping[str, Any] | None = None,
    contract: ContractSpec | Mapping[str, Any] | None = None,
    require_inputs: bool = False,
) -> PlanValidation:
    """Independent deterministic validation of a proposed plan."""
    config = risk or RiskConfig()
    config.validate()
    issues: list[ValidationIssue] = []
    metrics: dict[str, Any] = {}

    side = plan.side
    entry, stop, tp1, tp2 = plan.entry, plan.stop_loss, plan.tp1, plan.tp2
    tp3, tp4, tp5 = plan.tp3, plan.tp4, plan.tp5
    extra = (tp3, tp4, tp5)
    full_ladder = all(value is not None for value in extra)
    partial_ladder = any(value is not None for value in extra) and not full_ladder

    def issue(code: str, message: str, severity: Literal["error", "warning"] = "error") -> None:
        issues.append(ValidationIssue(code=code, message=message, severity=severity))

    # --- finite, positive prices ---------------------------------------------
    prices: dict[str, float | None] = {
        "entry": entry,
        "stop_loss": stop,
        "tp1": tp1,
        "tp2": tp2,
        "tp3": tp3,
        "tp4": tp4,
        "tp5": tp5,
    }
    for name, value in prices.items():
        if value is None:
            continue
        if not math.isfinite(float(value)) or float(value) <= 0:
            issue("invalid_price", f"{name} must be a positive, finite price.")

    if partial_ladder:
        issue("target_order", "TP3, TP4 and TP5 must all be supplied together.")

    # --- structural ordering -------------------------------------------------
    if side == "BUY":
        if not stop < entry:
            issue("invalid_stop", "For a BUY, the stop loss must sit below the entry.")
        if not tp1 > entry:
            issue("invalid_target", "For a BUY, TP1 must sit above the entry.")
    else:
        if not stop > entry:
            issue("invalid_stop", "For a SELL, the stop loss must sit above the entry.")
        if not tp1 < entry:
            issue("invalid_target", "For a SELL, TP1 must sit below the entry.")

    risk_distance = abs(entry - stop)
    metrics["risk_distance"] = round(risk_distance, 6)
    if risk_distance <= 0:
        issue("zero_risk", "Entry and stop loss must differ.")

    ladder = (tp1, tp2, tp3, tp4, tp5) if full_ladder else (tp1, tp2)
    rewards: list[float] = []
    r_mult: list[float | None] = []
    for index, value in enumerate(ladder, start=1):
        if value is None:
            continue
        reward = abs(float(value) - entry)
        rewards.append(reward)
        rr = reward / risk_distance if risk_distance > 0 else None
        r_mult.append(round(rr, 3) if rr is not None else None)
        metrics[f"reward_tp{index}"] = round(reward, 6)
        metrics[f"rr_tp{index}"] = round(rr, 3) if rr is not None else None
    metrics["min_reward_risk"] = config.min_reward_risk

    # Ordering + distinct levels across every target that was supplied.
    previous = entry
    for index, value in enumerate(ladder, start=1):
        if value is None:
            continue
        if side == "BUY" and not float(value) > previous:
            issue(
                "target_order" if index > 1 else "invalid_target",
                f"TP{index} must sit above the previous level for a BUY.",
            )
        elif side == "SELL" and not float(value) < previous:
            issue(
                "target_order" if index > 1 else "invalid_target",
                f"TP{index} must sit below the previous level for a SELL.",
            )
        previous = float(value)

    levels = [float(v) for v in ladder if v is not None]
    if len({round(v, 8) for v in levels}) < len(levels):
        issue("duplicate_targets", "Each take-profit level must be distinct.")

    if full_ladder:
        # Five-target ladder: the R-band rule replaces the old two-target floor.
        for code, message in ladder_band_issues(side, entry, stop, ladder):
            issue(code, message)
        rr_1 = r_mult[0] if r_mult else None
    else:
        # Legacy two-target payloads stay readable and keep the old rule set.
        rr_1 = r_mult[0] if r_mult else None
        rr_2 = r_mult[1] if len(r_mult) > 1 else None
        if rr_1 is not None and rr_1 < config.min_reward_risk:
            issue(
                "reward_risk_below_floor",
                f"TP1 reward:risk is {rr_1:.2f}, below the {config.min_reward_risk:.2f} floor.",
            )
        if rr_1 is not None and rr_2 is not None and rr_2 <= rr_1:
            issue("tp2_not_beyond_tp1", "TP2 must offer more reward than TP1.")

    if rr_1 is not None and rr_1 > 0:
        metrics["break_even_win_rate"] = round(1.0 / (1.0 + rr_1), 4)

    rr_ladder = ladder_r_multiples(side, entry, stop, ladder)
    metrics["rr_ladder"] = rr_ladder

    if atr_value is None:
        if require_inputs:
            issue("missing_atr", "ATR is required to validate the stop distance.")
    elif atr_value <= 0:
        issue("invalid_atr", "ATR must be positive when supplied.")
    else:
        metrics["atr"] = round(atr_value, 6)
        stop_atr = risk_distance / atr_value
        metrics["stop_distance_atr"] = round(stop_atr, 3)
        if stop_atr < config.structure_buffer_atr:
            issue(
                "stop_too_tight",
                f"Stop distance is {stop_atr:.2f} ATR, inside the "
                f"{config.structure_buffer_atr:.2f} ATR noise buffer.",
                severity="warning",
            )
        if stop_atr > config.max_stop_atr:
            issue(
                "stop_too_wide",
                f"Stop distance is {stop_atr:.2f} ATR, above the {config.max_stop_atr:.2f} ATR limit.",
                severity="warning",
            )
        if not math.isfinite(risk_distance / atr_value):
            issue("invalid_stop", "Stop distance cannot be measured against ATR.")

    if spread is None and require_inputs:
        issue(
            "missing_spread",
            "No spread supplied by the provider: costs cannot be validated.",
            severity="warning",
        )

    if spread is not None:
        metrics["spread"] = round(spread, 6)
        if spread < 0:
            issue("invalid_spread", "Spread must be non-negative.")
        elif atr_value and atr_value > 0:
            ratio = spread / atr_value
            metrics["spread_atr"] = round(ratio, 4)
            if ratio > config.max_spread_atr:
                issue(
                    "spread_too_wide",
                    f"Spread is {ratio:.2f} ATR, above the {config.max_spread_atr:.2f} ATR limit.",
                )

    # --- position sizing -----------------------------------------------------
    metrics["position_size"] = {"status": "unavailable", "reason": "no contract specification supplied"}
    if contract is not None:
        spec = contract if isinstance(contract, ContractSpec) else ContractSpec.model_validate(contract)
        if account is None:
            issue("account_required", "Account balance is required for position sizing.", severity="warning")
        else:
            balance = float(account.get("balance", 0.0))
            risk_percent = float(account.get("risk_percent", 0.0))
            metrics["account"] = {"balance": balance, "risk_percent": risk_percent, "currency": spec.account_currency}
            if risk_percent > config.max_risk_percent:
                issue(
                    "risk_percent_too_high",
                    f"Requested risk {risk_percent:.2f}% exceeds the {config.max_risk_percent:.2f}% maximum.",
                )
            try:
                sizing = position_size(
                    balance=balance, risk_percent=risk_percent, stop_distance=risk_distance, contract=spec
                )
                metrics["position_size"] = sizing
                if sizing["status"] != "ok":
                    issue("position_size_unavailable", str(sizing.get("reason")), severity="warning")
            except ValueError as exc:
                issue("position_size_invalid", str(exc))
    elif account is not None:
        issue(
            "contract_spec_required",
            "Contract specifications are required for position sizing; none were supplied.",
            severity="warning",
        )

    errors = [item for item in issues if item.severity == "error"]
    return PlanValidation(
        valid=not errors,
        status="success" if not errors else "invalid_input",
        issues=issues,
        metrics=metrics,
    )


class RiskEngine(BaseEngine):
    id = "risk.plan_validation"
    name = "Risk & Plan Validation"
    category = "risk"
    description = (
        "Validates an actionable plan (entry, stop, TP1-TP5 ladder), computes risk/reward, spread and "
        "stop-distance checks, position sizing from supplied contract specs, and deterministic stop helpers."
    )
    tags = ("risk", "plan", "sizing")

    @classmethod
    def minimum_bars(cls, config: IndicatorConfig) -> int:
        return config.atr_period + 2

    def _compute(self, data: MarketData, config: IndicatorConfig, options: Mapping[str, Any]) -> ComputeResult:
        plan_payload = options.get("plan")
        if not plan_payload:
            raise InvalidInputError("options.plan is required")
        plan = TradingPlan.model_validate(plan_payload)
        risk_config = RiskConfig(
            min_reward_risk=float(options.get("min_reward_risk", RiskConfig().min_reward_risk)),
            max_risk_percent=float(options.get("max_risk_percent", RiskConfig().max_risk_percent)),
            atr_stop_multiple=float(options.get("atr_stop_multiple", RiskConfig().atr_stop_multiple)),
            structure_buffer_atr=float(options.get("structure_buffer_atr", RiskConfig().structure_buffer_atr)),
        )
        arrays = arrays_for(data)
        atr_values = atr_series(arrays.high, arrays.low, arrays.close, config.atr_period)
        atr_now = float(atr_values[-1]) if atr_values.size and atr_values[-1] == atr_values[-1] else None

        contract = options.get("contract")
        validation = validate_trading_plan(
            plan,
            risk=risk_config,
            atr_value=atr_now,
            spread=options.get("spread"),
            account=options.get("account"),
            contract=contract,
        )

        atr_stop_value = None
        if atr_now:
            atr_stop_value = atr_stop(plan.side, plan.entry, atr_now, risk_config.atr_stop_multiple)

        items = [
            evidence(
                "plan_validation",
                f"Plan is {'valid' if validation.valid else 'rejected'} with {len(validation.issues)} issue(s).",
                validation.valid,
            )
        ]
        if validation.metrics.get("rr_tp1") is not None:
            targets_text = ", ".join(
                f"TP{i} {validation.metrics.get(f'rr_tp{i}')}R"
                for i in range(1, 6)
                if validation.metrics.get(f"rr_tp{i}") is not None
            )
            items.append(
                evidence(
                    "reward_risk",
                    f"Target ladder: {targets_text}.",
                    validation.metrics["rr_tp1"],
                )
            )

        results = {
            "valid": validation.valid,
            "status": validation.status,
            "issues": [issue.model_dump() for issue in validation.issues],
            "metrics": validation.metrics,
            "reference": {
                "atr": fmt(atr_now),
                "atr_stop_suggestion": fmt(atr_stop_value),
                "risk_config": {
                    "min_reward_risk": risk_config.min_reward_risk,
                    "max_risk_percent": risk_config.max_risk_percent,
                    "atr_stop_multiple": risk_config.atr_stop_multiple,
                    "structure_buffer_atr": risk_config.structure_buffer_atr,
                    "max_spread_atr": risk_config.max_spread_atr,
                },
            },
            "execution": "none — this engine validates plans and never places orders",
        }
        return ComputeResult(results=results, evidence=items)
