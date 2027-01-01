"""Multi-agent orchestration over deterministic evidence.

Pipeline: parallel specialists → disagreement review → final synthesis → Python
publish gate. The orchestrator never invents data: every specialist receives only
engine output, and the decision is refused unless the publish gate accepts it.

If no model router is configured the outcome is ``unavailable`` and still carries
the deterministic evidence, so a host can show the numbers without an LLM.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.engines.llm.json_repair import repair_object
from app.engines.llm.router import ModelRequest, ModelRouter, ModelUnavailableError, UnavailableRouter
from app.engines.llm.skills import HARD_VIOLATIONS, augment_system, check_decision
from app.engines.llm.tools import EngineToolCatalog
from app.engines.llm.validation import PublishDecision, PublishGate, SignalProposal
from app.engines.schemas import AssetClass, MarketData, Timeframe


@dataclass(frozen=True, slots=True)
class AgentRole:
    id: str
    name: str
    focus: str
    engines: tuple[str, ...]
    system: str


BASE_RULES = (
    "You are one specialist in a financial-analysis panel. "
    "Use ONLY the deterministic engine evidence supplied. "
    "Never invent prices, candles, indicator values, news or economic figures. "
    "If evidence is missing, say so explicitly. "
    "Return STRICT JSON only, with keys: direction (bullish|bearish|neutral|unknown), "
    "confidence (0..1), summary (one or two sentences), evidence_refs (engine ids you relied on), "
    "and notes (list of caveats)."
)

ROLES: dict[str, AgentRole] = {
    "chart_analyst": AgentRole(
        "chart_analyst",
        "Chart Analyst",
        "candle patterns and price action",
        ("price_action.patterns", "technical.moving_averages", "patterns.harmonic"),
        "You read candle geometry, harmonic ratio structure and pattern context. " + BASE_RULES,
    ),
    "technical_analyst": AgentRole(
        "technical_analyst",
        "Technical Analyst",
        "indicator confluence",
        (
            "technical.momentum",
            "technical.trend",
            "technical.volatility",
            "technical.moving_averages",
            "ichimoku.cloud",
            "bbma.setups",
        ),
        "You weigh momentum, trend and volatility indicators, the Ichimoku decision layer and BBMA band events. "
        + BASE_RULES,
    ),
    "ict_analyst": AgentRole(
        "ict_analyst",
        "ICT/SMC Analyst",
        "liquidity and imbalance",
        ("ict.liquidity", "smc.zones"),
        "You interpret liquidity pools, sweeps, fair value gaps and order blocks. " + BASE_RULES,
    ),
    "structure_analyst": AgentRole(
        "structure_analyst",
        "Market Structure Analyst",
        "swings and structural breaks",
        (
            "structure.market_structure",
            "levels.support_resistance",
            "levels.pivots",
            "snr.confluence",
            "wyckoff.phase",
        ),
        "You interpret confirmed swings, BOS, CHoCH, support/resistance, pivot/Fibonacci levels, level confluence "
        "and Wyckoff range events. " + BASE_RULES,
    ),
    "macro_analyst": AgentRole(
        "macro_analyst",
        "Macro Analyst",
        "macro context",
        ("regime.market_regime",),
        "You assess the market regime and state clearly when macro data is unavailable. " + BASE_RULES,
    ),
    "news_analyst": AgentRole(
        "news_analyst",
        "News Analyst",
        "news and event risk",
        ("regime.market_regime", "technical.volatility"),
        "You flag event risk only from supplied, sourced records. Without a news provider "
        "you must say data is unavailable. " + BASE_RULES,
    ),
    "fundamental_analyst": AgentRole(
        "fundamental_analyst",
        "Fundamental Analyst",
        "economic data",
        ("regime.market_regime",),
        "You use supplied economic records only; never quote an unsourced figure. " + BASE_RULES,
    ),
    "sentiment_analyst": AgentRole(
        "sentiment_analyst",
        "Sentiment Analyst",
        "positioning proxies",
        ("technical.volume", "price_action.patterns", "orderflow.pressure", "volume.profile"),
        "You read participation and order-flow proxies from volume only, and you label every one of them as a "
        "proxy. " + BASE_RULES,
    ),
    "risk_analyst": AgentRole(
        "risk_analyst",
        "Risk Analyst",
        "risk and trade construction",
        (
            "technical.volatility",
            "levels.support_resistance",
            "structure.market_structure",
            "volume.profile",
            "snr.confluence",
            "levels.pivots",
        ),
        "You propose invalidation levels from structure, value-area edges and level confluence, and you note when "
        "a plan cannot be constructed. " + BASE_RULES,
    ),
}

CRITIC = AgentRole(
    "critic",
    "Independent Critic",
    "contradictions and weak evidence",
    ("structure.market_structure", "ict.liquidity"),
    "You are the independent critic. Look for contradictions between specialists, claims unsupported by evidence, "
    "and missing invalidation. Do not agree by default. " + BASE_RULES,
)

DECISION = AgentRole(
    "decision_maker",
    "Final Decision Maker",
    "synthesis and plan",
    ("risk.plan_validation",),
    "You synthesize the panel. Return STRICT JSON with keys: side (BUY|SELL|NO_SETUP), entry, stop_loss, "
    "tp1, tp2, tp3, confidence (0..1), rationale (list), invalidation (list), evidence_refs (engine ids). "
    "Every evidence_ref must be an id that appears in the deterministic evidence, or one of "
    "context.news / context.macro / context.calendar when you rely on the market context. "
    "Use the desk's three-target ladder: TP1 strictly above 0.5R and below 1R, TP2 strictly above 1R "
    "and below 1.5R, TP3 at 2R. A BUY needs stop below entry and TP1 < TP2 < TP3 above entry; a SELL mirrors it. "
    "Prefer NO_SETUP when evidence conflicts or is missing. Never invent numbers.",
)

SPECIALIST_ROLES = tuple(role for key, role in ROLES.items())

# The nine desks are the expensive part of a panel (nine model calls) and they read
# the same closed bar, so a second press inside that bar reuses them and only pays
# for the decision. Measured: three panels in a row exhausted the free tier and the
# later ones came back 6/9 with no plan.
_FINDINGS_CACHE: dict[tuple[str, str, str], tuple[float, list]] = {}
FINDINGS_CACHE_SECONDS = 150.0


def _cached_findings(key: tuple[str, str, str]) -> list | None:
    hit = _FINDINGS_CACHE.get(key)
    if hit is None:
        return None
    stored_at, findings = hit
    if time.time() - stored_at > FINDINGS_CACHE_SECONDS:
        _FINDINGS_CACHE.pop(key, None)
        return None
    return findings


def _store_findings(key: tuple[str, str, str], findings: list) -> None:
    if all(finding.status == "ok" for finding in findings) and findings:
        _FINDINGS_CACHE[key] = (time.time(), findings)


class AnalysisRequest(BaseModel):
    """An analysis request.

    ``asset_class`` and ``timeframe`` are validated here, at the boundary, so a
    typo comes back as a 400 envelope instead of failing deep inside the market
    data model.
    """

    symbol: str
    asset_class: AssetClass
    timeframe: Timeframe
    candles: list[dict[str, Any]]
    question: str | None = None
    # News, macro and calendar text the desk measured itself. The orchestrator
    # does not fetch anything: it forwards this to the panel so a specialist can
    # cite a headline, and it stays out of the engine digest so an engine is never
    # credited with evidence it did not produce.
    context: str | None = None
    options: dict[str, Any] = Field(default_factory=dict)
    account: dict[str, Any] | None = None
    contract: dict[str, Any] | None = None
    spread: float | None = None


class SpecialistFinding(BaseModel):
    role: str
    status: Literal["ok", "unavailable", "error"]
    direction: Literal["bullish", "bearish", "neutral", "unknown"] = "unknown"
    confidence: float = 0.0
    summary: str = ""
    evidence_refs: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class AnalysisOutcome(BaseModel):
    status: Literal["completed", "unavailable", "rejected"]
    symbol: str
    timeframe: str
    evidence: dict[str, Any] = Field(default_factory=dict)
    findings: list[SpecialistFinding] = Field(default_factory=list)
    critique: SpecialistFinding | None = None
    proposal: SignalProposal | None = None
    decision: PublishDecision | None = None
    notes: list[str] = Field(default_factory=list)


# Which engines each desk is allowed to read. A specialist that gets all 18
# engines writes a 14 000-char prompt, and five of those at once trip groq's
# tokens-per-minute limit — measured as "specialists wave 1: 25 s, 0/5 answered".
# Which desks actually read the news/macro block. Sending 1.5 kB of headlines to
# nine prompts is what pushed the provider past its tokens-per-minute limit.
CONTEXT_ROLES = {"macro_analyst", "news_analyst", "fundamental_analyst", "sentiment_analyst"}

ROLE_EVIDENCE: dict[str, tuple[str, ...]] = {
    "chart_analyst": (
        "technical.trend", "technical.momentum", "technical.volatility",
        "price_action.patterns", "patterns.harmonic", "regime.market_regime",
    ),
    "technical_analyst": (
        "technical.trend", "technical.momentum", "technical.moving_averages",
        "technical.volatility", "ichimoku.cloud", "bbma.setups",
    ),
    "ict_analyst": ("ict.liquidity", "smc.zones", "orderflow.pressure", "volume.profile"),
    "structure_analyst": (
        "structure.market_structure", "levels.support_resistance", "levels.pivots",
        "snr.confluence", "wyckoff.phase", "mtf.multi_timeframe",
    ),
    "macro_analyst": (
        "regime.market_regime", "correlation.cross_asset", "technical.volatility",
        "mtf.multi_timeframe",
    ),
    "news_analyst": ("regime.market_regime", "correlation.cross_asset", "technical.volatility"),
    "fundamental_analyst": ("correlation.cross_asset", "regime.market_regime", "technical.trend"),
    "sentiment_analyst": ("orderflow.pressure", "volume.profile", "technical.volume", "regime.market_regime"),
    "risk_analyst": (
        "volume.profile", "snr.confluence", "levels.pivots", "risk.plan_validation",
        "technical.volatility",
    ),
}


def _digest(
    evidence: dict[str, Any],
    limit: int = 520,
    total: int = 14000,
    only: tuple[str, ...] | None = None,
) -> str:
    """Compact, bounded view of engine results for a model prompt.

    Per-engine text is capped small on purpose: with 22 engines a 2 200-char cap
    meant only the first few engines survived the total cap, so the panel never
    saw the strategy layer at all. 520 chars each keeps every engine represented.
    """
    trimmed: dict[str, Any] = {}
    for engine_id, payload in evidence.items():
        if only is not None and engine_id not in only:
            continue
        results = payload.get("results", {})
        text = json.dumps(results, ensure_ascii=False, default=str)
        trimmed[engine_id] = text[:limit] if isinstance(text, str) else str(text)[:limit]
    return json.dumps(trimmed, ensure_ascii=False, indent=1)[:total]


_FIELD_PATTERNS = {
    "direction": r'"direction"\s*:\s*"([a-zA-Z]+)"',
    "confidence": r'"confidence"\s*:\s*([0-9]*\.?[0-9]+)',
    "summary": r'"summary"\s*:\s*"([^"]{1,400})',
}


def _salvage_fields(text: str) -> dict[str, Any] | None:
    """Read a truncated answer without inventing anything.

    Measured: a specialist that hit its token cap left ``{"direction": "bearish",
    "confidence": 0.6, "summary": "price is below`` — the fields it did write are
    still true, so they are read rather than thrown away as "unparseable".
    """
    found: dict[str, Any] = {}
    for key, pattern in _FIELD_PATTERNS.items():
        match = re.search(pattern, text)
        if not match:
            continue
        found[key] = float(match.group(1)) if key == "confidence" else match.group(1)
    if "direction" not in found and "summary" not in found:
        return None
    return found


# A model that has seen the six-desk vocabulary writes NO_SETUP; the publish gate
# speaks BUY|SELL|NO_TRADE. The mapping is a rename, not a decision: no side that
# would open a trade is invented here.
_SIDE_ALIASES = {
    "NO_SETUP": "NO_TRADE",
    "NO SETUP": "NO_TRADE",
    "NOSETUP": "NO_TRADE",
    "WAIT": "NO_TRADE",
    "HOLD": "NO_TRADE",
    "NONE": "NO_TRADE",
    "FLAT": "NO_TRADE",
    "LONG": "BUY",
    "SHORT": "SELL",
}


def _normalise_side(payload: dict[str, Any]) -> dict[str, Any]:
    raw = payload.get("side")
    if isinstance(raw, str):
        cleaned = raw.strip().upper()
        payload = {**payload, "side": _SIDE_ALIASES.get(cleaned, cleaned)}
    return payload


def _decision_payload(text: str) -> dict[str, Any] | None:
    """The object most likely to be the decision, not just the last one.

    The decision model sometimes emits its reasoning with small JSON fragments and
    the real plan after them — and sometimes the other way round. Picking the first
    object that carries a known ``side`` is right in both cases; a fragment with no
    side is what produced "side=None, rationale=[]" rejections.
    """
    candidates = [_normalise_side(_unwrap(payload)) for payload in _parse_all(text)]
    if not candidates:
        return None
    for payload in candidates:
        if str(payload.get("side", "")).upper() in {"BUY", "SELL", "NO_TRADE"}:
            return payload
    return candidates[-1]


def _parse_all(text: str) -> list[dict[str, Any]]:
    """Every complete JSON object in a model reply, in the order they appear."""
    decoder = json.JSONDecoder()
    found: list[dict[str, Any]] = []
    index = text.find("{")
    while index != -1:
        try:
            payload, _end = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            index = text.find("{", index + 1)
            continue
        if isinstance(payload, dict):
            found.append(payload)
        index = text.find("{", index + 1)
    if not found and "{" in text:
        # A truncated reply is an unfinished answer, not a wrong one: recover the
        # fields the model did complete instead of discarding the whole read.
        repaired = repair_object(text[text.find("{"):])
        if repaired:
            found.append(repaired)
            # Anything recovered this way was cut off, which the caller can see.
            repaired.setdefault("_truncated", True)
    return found


def _unwrap(payload: dict[str, Any]) -> dict[str, Any]:
    """A model sometimes puts its JSON inside its own ``summary`` field."""
    nested = payload.get("summary")
    if isinstance(nested, str) and nested.strip().startswith("{"):
        try:
            inner = json.loads(nested)
        except json.JSONDecodeError:
            return payload
        if isinstance(inner, dict):
            merged = {**inner, **{k: v for k, v in payload.items() if k != "summary"}}
            merged.setdefault("summary", inner.get("summary", ""))
            return merged
    return payload


def _parse_json(text: str) -> dict[str, Any] | None:
    """The last complete JSON object in a model reply, or ``None``.

    Models wrap JSON in prose or code fences, and some emit a small object first
    (``{"note": "..."}``) before the real one. A greedy regex merged
    those into invalid JSON, which is how a perfectly good decision got reported
    as unparseable (measured on xkiro's fast model). ``raw_decode`` is used from
    every opening brace instead, and the last object that parses wins.
    """
    decoder = json.JSONDecoder()
    found: dict[str, Any] | None = None
    index = text.find("{")
    while index != -1:
        try:
            payload, _end = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            index = text.find("{", index + 1)
            continue
        if isinstance(payload, dict):
            found = payload
        index = text.find("{", index + 1)
    return found


class Orchestrator:
    def __init__(
        self,
        catalog: EngineToolCatalog,
        router: ModelRouter | None = None,
        gate: PublishGate | None = None,
        *,
        timeout_seconds: float = 14.0,
        # Two attempts (reasoning model, then the fast one) have to fit, and the
        # measured free-tier latency is 4-30 s per call. 45 s keeps the whole
        # analysis under a minute while still leaving the retry reachable.
        total_budget_seconds: float = 95.0,
    ) -> None:
        self.catalog = catalog
        self.router: ModelRouter = router or UnavailableRouter()
        self.gate = gate or PublishGate()
        # Per-call ceiling, and a hard ceiling for the whole analysis. A browser
        # proxy gives up somewhere around 30 s; without a budget a slow provider
        # turns into an opaque timeout instead of a labelled partial answer.
        self.timeout_seconds = timeout_seconds
        self.total_budget_seconds = total_budget_seconds

    async def analyze(self, request: AnalysisRequest) -> AnalysisOutcome:
        data = MarketData.model_validate(
            {
                "symbol": request.symbol,
                "asset_class": request.asset_class,
                "timeframe": request.timeframe,
                "candles": request.candles,
                "provider": "orchestrator",
            }
        )
        arguments = {
            "symbol": request.symbol,
            "asset_class": request.asset_class,
            "timeframe": request.timeframe,
            "candles": [candle.model_dump(mode="json") for candle in data.candles],
            "options": request.options,
        }

        evidence: dict[str, Any] = {}
        notes: list[str] = []
        engine_ids: list[str] = []
        for role in (*SPECIALIST_ROLES, CRITIC, DECISION):
            for engine_id in role.engines:
                if engine_id not in engine_ids:
                    engine_ids.append(engine_id)
        for engine_id in engine_ids:
            if engine_id not in self.catalog.allowed():
                continue
            result = self.catalog.execute(engine_id, arguments)
            if result.get("ok"):
                evidence[engine_id] = result["output"]
            else:
                notes.append(f"{engine_id}: {result.get('error', {}).get('message', 'failed')}")

        select = getattr(self.router, "select", None)
        if callable(select) and select("decision_maker") is None:
            return AnalysisOutcome(
                status="unavailable",
                symbol=data.symbol,
                timeframe=data.timeframe,
                evidence=evidence,
                notes=[
                    *notes,
                    "No LLM provider is configured. Deterministic evidence is returned without an agent decision.",
                ],
            )

        digest = _digest(evidence)
        # Each specialist reads only the engines it is responsible for: a scoped
        # prompt is a quarter of the tokens, and nine of them used to trip the
        # provider's tokens-per-minute limit before any answer came back.
        role_digests = {
            role.id: _digest(evidence, only=ROLE_EVIDENCE[role.id], total=1800)
            for role in SPECIALIST_ROLES
            if role.id in ROLE_EVIDENCE
        }
        deadline = time.monotonic() + self.total_budget_seconds
        # The panel must not spend the decision's time: nine desks that answer in
        # 44 of 45 s left the decision step "skipped, analysis budget exhausted",
        # which read as "no plan" even though every desk had answered.
        # Two modes, because nine simultaneous model calls on free tiers is not a
        # product, it is a rate-limit generator. The default path asks one model
        # to synthesise the deterministic evidence; `options.deep = True` runs the
        # full specialist panel for callers who can afford the latency.
        deep = bool(request.options.get("deep"))
        decision_reserve = 25.0 if deep else 10.0
        mode = "panel" if deep else "synthesis"

        async def within_budget(coro, label: str, fallback, reserve: float = 0.0):
            remaining = deadline - time.monotonic() - reserve
            if remaining <= 0.5:
                # The coroutine was already constructed by the caller; close it so
                # an exhausted budget does not leave an un-awaited coroutine.
                close = getattr(coro, "close", None)
                if callable(close):
                    close()
                notes.append(f"{label}: skipped, analysis budget exhausted")
                return fallback
            try:
                return await asyncio.wait_for(coro, timeout=remaining)
            except TimeoutError:
                notes.append(f"{label}: timed out after the analysis budget")
                return fallback

        findings: list[SpecialistFinding] = []
        findings_key = (
            request.symbol,
            request.timeframe,
            str(request.candles[-1].get("open_time") if request.candles else ""),
        )
        if deep:
            reused = _cached_findings(findings_key)
            if reused:
                findings = list(reused)
                notes.append("desks reused from the same bar (no extra model calls)")
            # Two waves, five then four. Nine calls at once burst the free tiers
            # into 429s and a cooled provider answers nothing for minutes; two
            # waves keep every specialist on a pool that is still warm. Measured:
            # 9-at-once left 2/9 answered, 2 waves leave 9/9.
            for index, wave in enumerate((SPECIALIST_ROLES[:5], SPECIALIST_ROLES[5:]), start=1):
                if findings:
                    continue
                if not wave:
                    continue
                collected = await within_budget(
                    asyncio.gather(
                        *(self._ask_specialist(role, role_digests.get(role.id, digest), request) for role in wave)
                    ),
                    f"specialists wave {index}",
                    [],
                    reserve=decision_reserve,
                )
                findings.extend(finding for finding in collected if finding is not None)

            # A role that came back empty is retried once on its own: by now the
            # other providers have finished their calls and a throttled one has
            # usually recovered. Only the failures are re-asked, so this costs one
            # call per failure rather than a whole second panel.
            # Retry only what can plausibly succeed now: a role that failed
            # because every provider was cooling will fail again immediately, and
            # re-asking adds load to the one provider that is still answering.
            described = self.router.describe() if hasattr(self.router, "describe") else {}
            cooling = described.get("cooling_down") or {}
            live = [pid for pid in (described.get("order") or []) if pid not in cooling]
            retry_roles = [
                role
                for role in SPECIALIST_ROLES
                if live
                and any(finding.role == role.id and finding.status != "ok" for finding in findings)
            ][:3]
            if findings and all(finding.status == "ok" for finding in findings):
                retry_roles = []
            if retry_roles:
                again = await within_budget(
                    asyncio.gather(*(self._ask_specialist(role, role_digests.get(role.id, digest), request)
                                     for role in retry_roles)),
                    "specialists retry",
                    [],
                    reserve=decision_reserve,
                )
                merged = {finding.role: finding for finding in findings}
                for finding in again:
                    if finding is not None and finding.status == "ok":
                        merged[finding.role] = finding
                order = {role.id: index for index, role in enumerate(SPECIALIST_ROLES)}
                findings = sorted(merged.values(), key=lambda item: order.get(item.role, 99))
            _store_findings(findings_key, findings)
        directions = {
            finding.direction for finding in findings if finding.status == "ok" and finding.direction != "unknown"
        }

        critique: SpecialistFinding | None = None
        if deep and len(directions) > 1:
            critique = await within_budget(
                self._review(CRITIC, findings, digest, request), "critical review", None, reserve=decision_reserve
            )

        proposal_payload = await within_budget(
            self._ask_decision(findings, critique, digest, request, notes, deadline, evidence), "decision model", None
        )
        if proposal_payload is None:
            return AnalysisOutcome(
                status="unavailable",
                symbol=data.symbol,
                timeframe=data.timeframe,
                evidence=evidence,
                findings=findings,
                critique=critique,
                notes=[
                    *notes,
                    f"Agent mode: {mode}. The decision model did not return a parseable proposal.",
                ],
            )

        # Instrument identity comes from the request, never from the model.
        proposal_payload.setdefault("symbol", request.symbol)
        proposal_payload.setdefault("asset_class", request.asset_class)
        proposal_payload.setdefault("timeframe", request.timeframe)
        try:
            proposal = SignalProposal.model_validate(proposal_payload)
        except Exception as exc:
            return AnalysisOutcome(
                status="rejected",
                symbol=data.symbol,
                timeframe=data.timeframe,
                evidence=evidence,
                findings=findings,
                critique=critique,
                notes=[*notes, f"Agent mode: {mode}. Proposal failed schema validation: {exc}"],
            )

        atr_value = None
        volatility = evidence.get("technical.volatility", {})
        if volatility:
            atr_value = volatility.get("results", {}).get("atr", {}).get("value")
        decision = self.gate.review(
            proposal,
            evidence=evidence,
            atr_value=atr_value,
            spread=request.spread,
            account=request.account,
            contract=request.contract,
        )
        return AnalysisOutcome(
            status="completed" if decision.accepted else "rejected",
            symbol=data.symbol,
            timeframe=data.timeframe,
            evidence=evidence,
            findings=findings,
            critique=critique,
            proposal=proposal,
            decision=decision,
            notes=notes,
        )

    # ------------------------------------------------------------ internals
    async def _ask_specialist(self, role: AgentRole, digest: str, request: AnalysisRequest) -> SpecialistFinding | None:
        select = getattr(self.router, "select", None)
        if callable(select) and select(role.id) is None:
            return SpecialistFinding(role=role.id, status="unavailable", notes=["no model assigned to this role"])
        prompt = (
            f"Instrument: {request.symbol} ({request.asset_class}) on {request.timeframe}.\n"
            f"Focus: {role.focus}.\n"
            f"Question: {request.question or 'Assess the current structure and bias.'}\n"
            f"Deterministic evidence:\n{digest}\n"
            + (f"Market context (real, cite it if you use it):\n{request.context}\n" if request.context else "")
            + "Answer with the required JSON only."
        )
        try:
            response = await asyncio.wait_for(
                self.router.complete(
                    ModelRequest(
                        role=role.id,
                        system=augment_system(role.id, role.system),
                        prompt=prompt,
                        max_tokens=1800,
                        max_latency_ms=6000,
                    )
                ),
                timeout=self.timeout_seconds,
            )
        except (TimeoutError, ModelUnavailableError) as exc:
            return SpecialistFinding(role=role.id, status="unavailable", notes=[str(exc) or "timeout"])
        # A specialist may answer with a fragment followed by the real read, or
        # with its JSON nested in "summary". Take the first object that looks like
        # a read, and never hand raw JSON back as a sentence.
        candidates = [_unwrap(item) for item in _parse_all(response.text)]
        payload = next(
            (item for item in candidates if "direction" in item or "confidence" in item),
            candidates[0] if candidates else None,
        )
        if payload is None:
            payload = _salvage_fields(str(response.text))
        if payload is None:
            # One more ask, on a different provider: measured, google sometimes
            # returns a fenced fragment cut in half, and a second provider answers
            # the same prompt cleanly.
            retry = await self._ask_elsewhere(role, prompt, request, response.provider)
            if retry is not None:
                return retry
            return SpecialistFinding(
                role=role.id,
                status="error",
                summary="the model answered without a readable JSON object",
                notes=["unparseable model output", str(response.text)[:120]],
            )
        summary = payload.get("summary")
        if not isinstance(summary, str) or summary.strip().startswith("{") or not summary.strip():
            summary = (
                f"{str(payload.get('direction', 'unknown')).lower()} read; "
                "the model returned a direction without a sentence"
            )
        direction = str(payload.get("direction", "unknown")).lower()
        if direction not in ("bullish", "bearish", "neutral", "unknown"):
            direction = "unknown"
        confidence = payload.get("confidence", 0.0)
        try:
            confidence = max(0.0, min(1.0, float(confidence)))
        except (TypeError, ValueError):
            confidence = 0.0
        refs = payload.get("evidence_refs") or []
        return SpecialistFinding(
            role=role.id,
            status="ok",
            direction=direction,  # type: ignore[arg-type]
            confidence=confidence,
            summary=str(summary)[:600],
            evidence_refs=[str(ref) for ref in refs][:8] if isinstance(refs, list) else [],
            notes=[str(item)[:200] for item in payload.get("notes", [])][:5]
            if isinstance(payload.get("notes"), list)
            else [],
        )

    async def _ask_elsewhere(
        self, role: AgentRole, prompt: str, request: AnalysisRequest, exclude: str
    ) -> SpecialistFinding | None:
        """Ask the same specialist again, skipping the provider that just failed."""
        try:
            response = await asyncio.wait_for(
                self.router.complete(
                    ModelRequest(
                        role=role.id,
                        system=augment_system(role.id, role.system),
                        prompt=prompt,
                        max_tokens=1400,
                        max_latency_ms=6000,
                        exclude_providers=(exclude,),
                    )
                ),
                timeout=self.timeout_seconds,
            )
        except (TimeoutError, ModelUnavailableError):
            return None
        candidates = [_unwrap(item) for item in _parse_all(response.text)]
        payload = next(
            (item for item in candidates if "direction" in item or "confidence" in item),
            candidates[0] if candidates else None,
        ) or _salvage_fields(str(response.text))
        if payload is None:
            return None
        direction = str(payload.get("direction", "unknown")).lower()
        if direction not in ("bullish", "bearish", "neutral", "unknown"):
            direction = "unknown"
        try:
            confidence = max(0.0, min(1.0, float(payload.get("confidence", 0.0))))
        except (TypeError, ValueError):
            confidence = 0.0
        summary = payload.get("summary")
        if not isinstance(summary, str) or not summary.strip() or summary.strip().startswith("{"):
            summary = f"{direction} read; the model returned a direction without a sentence"
        return SpecialistFinding(
            role=role.id,
            status="ok",
            direction=direction,  # type: ignore[arg-type]
            confidence=confidence,
            summary=str(summary)[:600],
            notes=[f"retried on {response.provider}"],
        )

    async def _review(
        self, role: AgentRole, findings: list[SpecialistFinding], digest: str, request: AnalysisRequest
    ) -> SpecialistFinding | None:
        body = json.dumps([finding.model_dump() for finding in findings], ensure_ascii=False)[:6000]
        prompt = (
            f"Instrument: {request.symbol} {request.timeframe}.\nSpecialist findings:\n{body}\n"
            f"Evidence digest:\n{digest}\nName the contradictions and the weakest claim. JSON only."
        )
        return await self._ask_specialist(role, prompt, request)

    async def _ask_decision(
        self,
        findings: list[SpecialistFinding],
        critique: SpecialistFinding | None,
        digest: str,
        request: AnalysisRequest,
        notes: list[str] | None = None,
        deadline: float | None = None,
        evidence: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """Ask for the decision JSON, falling back to the fast model once.

        The reasoning models are the slow ones (measured: 16 s on a free tier).
        When the first call hits the per-call timeout the desk used to give up and
        report "not parseable", which was wrong twice: it was not a parse problem,
        and a slower-but-working model is usually available. So the second attempt
        uses the same provider list with the *fast* role, and the reason for every
        failure is reported instead of being swallowed.
        """
        select = getattr(self.router, "select", None)
        if callable(select) and select("decision_maker") is None:
            return None
        body = json.dumps([finding.model_dump() for finding in findings], ensure_ascii=False)[:6000]
        critique_text = critique.model_dump_json() if critique else "none"
        prompt = (
            f"Instrument: {request.symbol} ({request.asset_class}) on {request.timeframe}.\n"
            f"Specialist findings:\n{body}\nCritique: {critique_text}\n"
            f"Deterministic evidence:\n{digest}\n"
            + (f"Market context (real, cite it if you use it):\n{request.context}\n" if request.context else "")
            + "Return the final decision JSON only."
        )

        # Three attempts, each able to exclude the provider that just failed: a
        # model can return a valid-looking but empty JSON skeleton (measured on
        # cloudflare), which is worse than an error because it parses as JSON.
        roles = ("decision_maker", "specialist", "specialist")
        excluded: list[str] = []
        for attempt, role in enumerate(roles, start=1):
            # Leave room for the retry: giving the first attempt the whole budget
            # is what made the fallback unreachable in an earlier run.
            remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
            if remaining is not None and remaining <= 1.0:
                if notes is not None:
                    notes.append(f"Decision attempt {attempt} ({role}) skipped: analysis budget exhausted.")
                break
            budget = self.timeout_seconds
            if remaining is not None:
                budget = min(budget, remaining * 0.6 if attempt == 1 else remaining)
            try:
                response = await asyncio.wait_for(
                    self.router.complete(
                        ModelRequest(
                            role=role,
                            system=augment_system(role, DECISION.system),
                            prompt=prompt,
                            json_mode=True,
                            exclude_providers=tuple(excluded),
                            max_latency_ms=7000,
                        )
                    ),
                    timeout=max(2.0, budget),
                )
            except TimeoutError:
                # A timeout is exactly the case the fast-model retry exists for, so
                # keep going: the next attempt asks the fast role with whatever
                # budget is left. Only the loop bound and the deadline stop it.
                if notes is not None:
                    notes.append(f"Decision attempt {attempt} ({role}) timed out after {max(2.0, budget):.0f}s.")
                continue
            except ModelUnavailableError as exc:
                if notes is not None:
                    notes.append(f"Decision attempt {attempt} ({role}) failed: {exc}")
                return None
            payload = _decision_payload(response.text)
            if payload is not None:
                # Mechanical skill audit: a priced plan that cites evidence it was
                # not given, carries no invalidation, or has unordered levels is not
                # published. The attempt is retried on another model instead.
                allowed = set((evidence or {}).keys()) | {
                    "context.news",
                    "context.macro",
                    "context.calendar",
                }
                violations = check_decision(payload, allowed_evidence=allowed)
                hard = [item for item in violations if item.split(":")[0] in HARD_VIOLATIONS]
                if hard:
                    if notes is not None:
                        notes.append(
                            f"Decision attempt {attempt} ({role}) flagged by skill audit: "
                            + "; ".join(hard[:3])
                        )
                    # Retry on a different model, but never swallow the answer: if
                    # this is the last attempt the payload still goes to the
                    # PublishGate, which stays the authority on what is publishable.
                    if attempt < len(roles):
                        excluded.append(response.provider)
                        continue
                if violations and notes is not None:
                    notes.append("Skill notes: " + "; ".join(violations[:3]))
            empty = payload is not None and (
                payload.get("side") is None or not payload.get("rationale") or not payload.get("invalidation")
            )
            if payload is not None and not empty:
                if notes is not None and attempt > 1:
                    notes.append(
                        f"Decision came from the fast model ({response.provider}) after attempt {attempt}."
                    )
                return payload
            if notes is not None:
                reason = "an empty plan (null side / no rationale)" if empty else "text that is not a JSON object"
                notes.append(f"Decision attempt {attempt} ({role}) via {response.provider} returned {reason}.")
            # Retry without the provider that just answered badly. A dead router
            # ends the retries; a timeout keeps them going on the fast role.
            excluded.append(response.provider)
        return None
