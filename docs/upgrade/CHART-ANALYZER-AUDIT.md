# Chart Analyzer — technical audit (Phase 0)

Date: 2026-12-13 · Repo: `C:/Users/ASUS/sabay` · Scope: existing Chart Analyzer
(`/chart-analyzer` + `app/services/chart_read.py` + the engine/orchestration stack it
depends on).

This is the Phase 0 deliverable: what exists, what is missing, what is
architecturally wrong, and what order to fix it in. **No code was changed for this
audit.**

---

## 1. What the repository actually contains

| Layer | Location | Verified state |
|---|---|---|
| Frontend | `homepage/` (Next 15, React 19, `@/components/app/analyzer/*`) | `/chart-analyzer` page, 561 lines, 3 analyzer components (run, agents, verdict), job-based polling, plan-gated |
| Backend | `backend/` (FastAPI, SQLAlchemy, SQLite `backend/data/desk.db`) | 884–896 tests depending on run, deterministic mode clean |
| Analyzer service | `app/services/chart_read.py` (548 lines) | vision → quality audit → optional second read → six agents → HTF → desk signal → card |
| Analyzer routes | `app/api/desk.py` (`/analyze`, job start/status/poll) | job queue with 15-min TTL, quota charged before the work |
| Engines | `app/engines/analyzers/*` + `indicators/*` | **22 engines**, confirmed by `bootstrap.build_registry()` |
| Strategy catalog | `GET /strategies` | **22 strategies** in 17 categories (`bbma, correlation, ichimoku, ict, levels, mtf, orderflow, patterns, price_action, regime, risk, smc, snr, structure, technical, volume, wyckoff`) |
| Card engine | `app/services/engine.py` → `plans.create_card` | kinds `TRADE_NOW` / `RESTING` / `PLAN` / `REFUSED`, entry band for resting orders |
| Risk validator | `app/engines/risk.py::validate_trading_plan` | ordering, RR floor, stop distance, spread, contract, account; deterministic |
| LLM panel | `app/services/six_agents.py` | 6 agents + final decision, `FINAL_SYSTEM` returns `BUY/SELL/BUY_LIMIT/SELL_LIMIT/NO_SETUP` |
| Desk read | `app/services/desk_llm.py` | one shared read + panel payload, `read_payload()` now carries the 5-way decision, `levels.order_type`, `entry_validation` |
| Vision | `app/engines/llm/vision.py`, `vision_audit.py` | candle transcription, arithmetic audit, second-opinion consensus |
| Grading / memory | `app/services/grading.py`, `app/engines/llm/memory.py` | outcome sweep, R multiples, retrieval lessons with sample sizes |
| Backtest | `app/services/backtest.py` + `/backtest` | rules-based, profit factor / expectancy / max DD; **not** engine- or strategy-driven |

The myth in the brief ("22 engines, 16 strategy families") is close but not exact:
the catalog serves **22** entries, and they share **17** categories. Nothing needs to
be rebuilt to match the number — the correct framing is "22 engines, 22 registered
strategies".

## 2. What the analyzer does today, step by step

`chart_read.run()` emits these stages (from `report(...)` calls):

1. **upload** — screenshot received, size/quota checked upstream.
2. **vision** — `read_candles()` transcribes candles + a `VisionReading`
   (bias, zones, patterns, levels, summary). Cached 15 min by image hash.
3. **candles** — transcription becomes a synthetic series, `source` labelled
   "transcribed from the screenshot (approximate), not provider data".
4. **quality audit** — `vision_audit.audit_reading()`: inverted levels, price
   outside its own axis, candles disagreeing with the quoted price, staleness; if
   the score is weak, one second read from another provider and a consensus.
5. **agents** — six agents run on **live bars** (not the transcription), producing
   the priced card (`analyze_six`).
6. **htf** — one higher timeframe confirmation with agreement
   (`confirms / conflicts / neutral / unknown`).
7. **signal** — the desk's own deterministic signal (`engine.analyze`), withheld
   when the transcription sits ≥1% from the live price.
8. **verdict** — the card payload, image block, agents payload, `history_id`.

Payload keys: `stages, checked, symbol, timeframe, image, card, signal,
signal_withheld, htf, agents, history_id, usage`.

## 3. Requirement-by-requirement gap analysis

Legend: **HAVE** = implemented and reachable · **PARTIAL** = exists but thin/not
surfaced · **MISSING** = no implementation.

| # | Requirement | State | Evidence / gap |
|---|---|---|---|
| 2 | Vision reads candles, bias, zones, levels | HAVE | `vision.py`, `vision_audit.py`; observed vs inferred separation exists only inside the model's prose, not as typed fields |
| 2 | Cross-check vision against OHLCV | PARTIAL | staleness/offset checks exist (`price_difference_pct`, `series_offset_pct`); no per-structure cross-check (e.g. "the FVG the model drew is 0.3 ATR from the real one") |
| 3 | 22 technical engines used by the analyzer | PARTIAL | the engines run inside `technical_agent`; the analyzer payload exposes only the agent summary, not the per-engine outputs |
| 3 | Indicator agreement / divergence / exhaustion | PARTIAL | `technical_agent` computes agreement/conflicts; exhaustion is not modelled |
| 4 | ICT: BOS, CHoCH, FVG, OB, liquidity, premium/discount, equal highs | HAVE | `analyzers/ict.py`, `structure.py` |
| 4 | ICT: IFVG, Judas swing, inducement, session levels, strong/weak highs | MISSING | no `IFVG`, `judas`, `inducement`, `strong_high` matches in `app/engines` or `app/services`; session windows exist in `engines/data.py` but are not turned into session high/low levels |
| 4 | Breaker / mitigation blocks | PARTIAL | strings exist in `analyzers/smc.py`; not surfaced per-setup in the analyzer payload |
| 5 | SMC internal vs external structure, inducement, multi-timeframe structure | PARTIAL | `smc.zones` + `mtf.multi_timeframe` engines exist; the analyzer payload does not expose internal/external split |
| 6 | SNR: major/minor, role reversal, multi-TF confluence, combos | HAVE (engine) / PARTIAL (payload) | `snr.confluence`, `levels.support_resistance`, `levels.pivots` (incl. OTE) |
| 6 | Price action: pin/engulfing/inside/outside/rejection/momentum/breakout-retest | HAVE | `price_action.patterns`; confirmation state is per-pattern but not enforced as "confirmed vs potential" in the payload |
| 7 | Multi-timeframe: 1m→1M, per-TF trend/structure/zones/regime, alignment verdict | PARTIAL | `mtf.multi_timeframe` engine + `analysis._frame_read` over 5m/15m/1h/4h; the analyzer only reports **one** higher timeframe; no 1w/1mo; no timestamp-alignment test |
| 8 | Fundamentals per asset class | PARTIAL | `fundamental_agent` exists; asset-class branching is thin (no rate-differential model for FX, real-yield model for gold, on-chain for crypto) |
| 9 | Global news intelligence with freshness/dedupe/provenance | PARTIAL | `news_agent` + `services/news.py`; payload carries titles/sources/age, no reliability score, no event-vs-publication split, no dedupe key in the analyzer output |
| 10 | Sentiment (F&G, funding, OI, COT, positioning) | PARTIAL | `sentiment_agent`; proxies are not separated from direct data in the payload |
| 11 | LLM panel with assigned roles + cross-validation | PARTIAL | 6 agents (technical, fundamental, sentiment, news, risk, final); no vision/ICT/SMC/SNR/PA/MTF analysts, no explicit "correlated evidence" discount, no counter-analysis agent |
| 12 | Four signal types evaluated each cycle | PARTIAL | the final agent may answer `BUY_LIMIT`/`SELL_LIMIT` and `resolve_entry()` validates a proposed level — but the analyzer does **not** evaluate all four candidates and rank them; it takes one answer or NO_SETUP |
| 12 | Full signal envelope (strategy family, setup name, confirmation, invalidation, expiry, lifecycle) | PARTIAL | most fields exist across `card_payload`/`agents`; not in one contract, and `strategy` is often `None` on the analyzer path |
| 13 | Risk Validator authority, pending-order validity, spam/duplicate protection | HAVE | `risk.validate_trading_plan`, one-active-signal lifecycle, closed-candle rule |
| 14 | Backtesting per strategy/regime/session with costs, walk-forward | MISSING | `backtest.py` is a 3-EMA/RSI rule set with RR sweep; no strategy-family runner, no spread/fee/slippage inputs, no walk-forward, no regime/session breakdown |
| 15 | Self-learning feedback with MAE/MFE and rule recommendations | PARTIAL | `grading` + `llm.memory` give outcome lessons with sample sizes; no MAE/MFE capture, no per-condition failure mining |
| 16 | One timestamp-aligned context, unified orchestrator | PARTIAL | `desk_llm.build_context` is the shared context for the read; `chart_read` builds its **own** context (image series + live bars) → two context builders is the main architectural problem below |
| 17 | Analyzer UI: all sections, confirmed vs inferred | PARTIAL | page shows verdict/agents/image/HTF; no ICT/SMC/SNR/PA/MTF/fundamental/news/sentiment sections, no per-claim confirmation state |
| 19 | Tests: vision vs data, MTF alignment, news freshness, four signal types, no leakage | PARTIAL | `tests/test_chart_annotations.py` only; `test_signal_engine.py`/`test_limit_levels.py` cover the live engine and limit levels |

## 4. Architectural problems (in priority order)

1. **Two analysis contexts, one pipeline.** `chart_read` runs six agents on live
   bars and a vision read on the screenshot, then compares them with a percentage
   offset. There is no single timestamp-aligned snapshot object that both the
   vision path and the engine path consume, so "the chart you uploaded" and "the
   bars the engines read" can silently be different markets.
2. **The analyzer does not evaluate four candidates.** It asks the model for one
   answer. Nothing ranks "buy now" against "buy limit at the FVG" for the same
   setup, so a limit is chosen by the model's taste rather than by measured
   feasibility (distance vs ATR, zone quality, R:R).
3. **Engine output is discarded at the agent boundary.** 22 engines run, then the
   payload keeps a summary string. Nothing downstream (UI, grading, memory) can
   cite which engine produced which claim, which blocks requirement 11's
   "no double-counting correlated evidence".
4. **No provenance/freshness contract.** `image`, `htf`, `card`, `agents` each
   carry their own ad-hoc timestamps. There is no `data_quality` object with
   `as_of`, `closed_bars_only`, `provider_age_ms`, per-source freshness.
5. **Backtesting and the live engines are two different worlds.** The lab cannot
   validate the strategies the analyzer actually trades, so no "measured" claim
   about a strategy family can be made today.
6. **Frontend shows a verdict, not an analysis.** The page cannot display ICT/SMC/
   SNR/PA/MTF evidence separately because the payload does not carry it as a
   structure.

## 5. What to build, in what order

The order is chosen so each phase is independently testable and nothing later
depends on a guess made earlier.

| Phase | Work | Why first |
|---|---|---|
| **1. Contracts** | `MarketSnapshot` (symbol, timeframe, as_of, provider, age, closed-bars-only, bars hash) + `EvidenceItem` (source engine, claim, value, kind: `observed / inferred / confirmed / uncertain`) + `DataQuality` block; one builder both `chart_read` and `desk_llm` consume | every later phase cites these objects; without them, "confirmed vs inferred" cannot be enforced |
| **2. Analysis integration** | surface the 22 engines' outputs per section (technical, ICT, SMC, SNR, PA, MTF) into the payload; add missing detectors (IFVG, inducement, session H/L, strong/weak highs, Judas-window labelling); enforce confirmation state | makes requirement 11's evidence registry real instead of prose |
| **3. Global intelligence** | fundamentals per asset class, news with dedupe + freshness + reliability + event-vs-publication time, sentiment with direct-vs-proxy flags | currently the weakest data layer; also feeds the ranking in phase 5 |
| **4. LLM cross-validation** | roles per evidence section, explicit correlated-evidence discount, counter-analysis agent, typed structured output validated against the schema | needs phase 2/3 evidence to review |
| **5. Four-type pipeline** | generate all four candidates (market/limit × long/short) from the same setup, rank by measured feasibility + R:R + alignment, hand the winner to the existing card engine and risk validator | the actual product change; depends on 1–4 |
| **6. Backtest + feedback** | run the real strategy families through the existing lab with spread/fees/slippage, walk-forward split; capture MAE/MFE and per-condition failures in grading | gives phase 5 its evidence base and the memory its next lessons |
| **7. Frontend** | section-by-section analyzer UI with confirmed/inferred/uncertain labels and data-quality strip | last, because it renders what 1–6 produce |
| **8. Validation** | acceptance tests per phase + regression of the 896-test suite | continuous, but formalised here |

## 6. Known constraints for this environment

- **Market feed is offline** (`data_status: OFFLINE`, last bar ~38 h old). Any
  analysis end-to-end here is refused by the freshness veto — correct behaviour,
  but it means live-data verification must be done elsewhere.
- **No reachable LLM provider.** Vision and panel paths can only be verified with
  fakes in this sandbox.
- **Same SQLite file** is used by the dev API and the tests, which is why the suite
  occasionally reports a rotating failure in `tests/smdi/test_gateway.py` and once
  a `signals.playbook` NOT NULL.

## 7. Decisions that need approval before code

1. **Single context refactor (phase 1)** touches `chart_read` and `desk_llm`. It is
   the only way to satisfy "one timestamp-aligned snapshot", but it is the riskiest
   change in the plan. Recommend doing it first, behind the existing payload keys.
2. **Four-candidate evaluation (phase 5)** changes what the analyzer publishes:
   a setup that today yields "BUY" may yield "BUY LIMIT" or "WAITING FOR VALID
   ENTRY". This changes user-visible behaviour and grading input.
3. **New detectors (IFVG, inducement, session levels, Judas window)** add ICT
   concepts the repo does not currently claim. They must be rule-based and
   testable, not prompt-only.
4. **Backtest lab rewrite** is the largest single piece; it can be scoped to
   "strategies the analyzer trades" instead of all 22 at once.

## 8. Phase 1 — done (contracts)

Implemented after this audit, additive only:

| File | Change |
|---|---|
| `backend/app/services/snapshot.py` (new) | `MarketSnapshot`, `closed_bars()`, `data_quality()`, `EvidenceItem`, `EvidenceRegistry`, `registry_for()` |
| `backend/app/services/chart_read.py` | builds one snapshot, records evidence for the vision read / withholding decision / desk signal, returns `snapshot`, `data_quality`, `evidence`, `evidence_summary` (all new keys) |
| `backend/tests/test_snapshot_contract.py` (new) | 20 tests |
| `homepage/src/lib/desk-api.ts` | types for the new payload keys |
| `homepage/src/app/(app)/chart-analyzer/page.tsx` | "Market snapshot" panel: provider, status, closed bars, fingerprint, usable/refused verdict, claims by warrant |

Properties held by tests: the forming candle is dropped; duplicate and
out-of-order bars are repaired; every bar is at or before `as_of`; the fingerprint
changes when the series changes; a dead feed is refused with a reason while a
closed session is reported and allowed; an empty snapshot is refused rather than
faked; a confirmation **upgrades** a claim instead of counting it twice.

One regression was caught and fixed during the work: prepending a "Data quality"
stage broke the existing analyzer stage-order contract in `tests/test_api.py`, so
the verdict lives in the payload and the stage list is untouched.

Verified: full backend suite **929 passed**; `tsc` clean; `next build` exit 0;
`/chart-analyzer` a11y 0 and contrast 0 in both themes.

## 9. Phases 2 and 5 — partially done

### New ICT detectors (inside the existing `ict.liquidity` engine, not a 23rd engine)

| Detector | Rule | Where |
|---|---|---|
| strong / weak highs & lows | *weak* once a close goes through the swing; *strong* when price displaced away and never closed through it; otherwise `unclassified` | `results["strong_weak"]` |
| inducement | a minor swing swept with a close back on the original side, then displacement within 3 bars | `results["inducement"]` |
| Judas window | the first bars of a session take the prior extreme and close back inside | `results["judas"]` |

Each carries its own evidence row, so the analyzers and the LLM panel can cite it.
The audit's earlier claim that IFVG was missing was wrong: `fvg.inverse` already
existed; this pass corrected the engine description to say so.

### Four candidates, ranked — `app/services/candidates.py`

`BUY`, `SELL`, `BUY_LIMIT`, `SELL_LIMIT` are all evaluated from one setup. The
ranking is measured, not voted: geometry via `engine_checks.audit_levels`,
reachability (≤ 1.25 ATR for a limit), discount/premium location, zone quality, and
a patience cost for limits that ask price to travel. The opposite board is built and
rejected with a reason. A limit candidate **only exists when a structure supplies the
level** (nearest unfilled FVG on the correct side, else a vision-quoted level marked
lower quality) — with no structure the two limit rows are reported as unavailable
rather than invented.

The winning limit is adopted by the signal block: entry moves, the card's stop and
targets stay, R:R is recomputed. When nothing survives, the payload says
`WAITING FOR VALID ENTRY` with the blockers.

### One shared context

`desk_llm.build_context` / `build_context_async` and `chart_read` now both read the
series through `snapshot.snapshot()` (one provider read, closed bars only,
fingerprint, quality verdict). A warm chart cache can no longer substitute a
different series for the one the engines and the model are measured against.

### Verified this pass

- `tests/test_candidates.py` (12), `tests/engines/test_ict_extras.py` (6),
  `tests/test_snapshot_contract.py` (21), plus the existing 22-engine and strategy suites.
- Full backend suite on a **fresh database**: **950 passed**, 1 failure —
  `tests/smdi/test_gateway.py`, which fails a different test on each run and fails
  in isolation too (pre-existing, unrelated).
- Live `POST /chart-analyzer/analyze` on the offline sandbox feed returns
  `snapshot`, `data_quality` (refused: provider offline), `evidence_summary`
  (1 inferred + 1 confirmed), and `candidates` with all four rows and
  `WAITING FOR VALID ENTRY` — the veto path working, not a faked signal.
- `/chart-analyzer` renders the snapshot panel and the candidate ladder: a11y 0,
  contrast 0 in both themes, `tsc` clean, `next build` exit 0.

### Test suite repairs made along the way (honest list)

- `tests/test_signal_broadcast.py`: the fixture score (0.71) sat **below**
  `desk_broadcast.MIN_STRENGTH` (0.72), so "this should publish" assertions tested
  the opposite of the product rule. Fixture moved to 0.75 (above the floor, below
  the 0.78 "High" band) and the "nothing published" test now clears signals first.
- `tests/test_api.py::test_signal_limit_enforced` hammered `/cards/analyze` 60 times
  expecting a 402. The desk now meters `symbol:timeframe:as_of` and allows one active
  card, so repeat reads of the same bar are free by design. Rewritten to assert the
  rule where it lives (`usage.consume_signal`): same bar free, new bar charged, and
  `GET /usage` exposes the meter.

## 10. Phases 3, 4 (deterministic half), 6 and the UI — done

| File | What it is |
|---|---|
| `app/services/intel.py` (new) | news ageing/dedupe/reliability, asset-class fundamentals, sentiment split into `direct` positioning and `proxies` |
| `app/services/counter.py` (new) | indicator families (one vote per family), correlated-evidence discount, and the counter view built from recorded evidence |
| `app/services/backtest.py` (extended) | `spread` / `slippage` / `commission` priced in R, `walk_forward` chronological split, `by_side`, always-present `costs`, explicit caveats |
| `app/schemas.py`, `app/api/meta.py` | the new backtest parameters on `POST /backtest` |
| `app/services/chart_read.py` | payload gains `counter`, `intel` (news/fundamentals/sentiment), and records all three in the evidence registry |
| `app/services/desk_llm.py` | the LLM read now carries the same four-candidate ranking as the analyzer |
| analyzer page | "Against this read" and "Global intelligence" panels |

**Rules enforced by tests, not by prose:**

- a reworded headline from another outlet is the same story (token containment +
  Jaccard, not exact title matching); an undated headline cannot be aged and is
  therefore `uncertain`, never counted;
- gold is not asked for on-chain flows, crypto is not asked for bond yields, and an
  unknown asset class claims nothing at all;
- positioning (funding, OI, retail long %, put/call) lives in `direct`; Fear & Greed
  and social live in `proxies`; a crowded-trade call is only made from `direct`;
- four momentum indicators contribute **one** family vote, and the discount is
  reported when it happens;
- the counter view never invents: with no opposing evidence it says so
  ("that is not proof, only absence"), and the stop is always a veto;
- the backtest prices friction into every trade's R, and its caveats state that a
  short sample is not proof.

Verified: full backend suite on a **fresh database** → **988 passed, 0 failed**;
`tsc` clean; `next build` exit 0; `/chart-analyzer` a11y 0 and contrast 0 in both
themes. Live analyzer call on the offline sandbox returns `counter`, `intel`
(news missing stated, metals fundamentals 0/4, sentiment `unavailable`),
`candidates` (`WAITING FOR VALID ENTRY`, 4 evaluated), `snapshot`, `data_quality`
and `evidence_summary`.

## 11. The gap list, closed (with two stated exceptions)

| Item from §4/§10 | State now | Where |
|---|---|---|
| Vision levels vs measured structure | **done** | `app/engines/llm/vision_cross.py` — each quoted support/resistance is matched to the nearest engine level within 0.35 ATR and labelled `corroborated / far / wrong_side / unmeasurable / uncorroborated`; the model's bias is compared with the engines'. Wired into `chart_read` as `vision_cross` and an evidence row. |
| News provider on the analyzer path | **done** | `chart_read` calls `desk_llm.symbol_news`; live call returned **7 fresh headlines** through `intel.news_intel` (ageing, dedupe, tiers). |
| Fundamentals provider values | **partly** — the contract, asset-class relevance and the macro block are wired; this repo has no rate/inflation/yield series, so those rows stay `missing` and say so | `intel.fundamentals(asset_class_for(symbol), macro_rows)` |
| Strategy replay with costs, walk-forward, sessions, outcomes | **done** | `strategy_backtest.run(spread=, slippage=, commission=, walk_forward=)` — friction priced in R per trade, `by_session`, TP1/TP2/stop rates, caveats; cache key includes the cost settings so one run cannot answer for another. |
| MAE/MFE capture | **done** | `grading.grade_signal` returns `mfe_r`/`mae_r`; `persist_grade` stores them; `signals.mfe_r`/`mae_r` columns + migration rows. A database that predates the columns keeps working. |
| LLM panel roles | **partly** — the panel now states which role owns which evidence and which roles are **not** separate model calls (`uncovered_roles`), instead of implying ten models ran; splitting vision/ICT/SMC/SNR/PA/MTF into separate calls would multiply a 12–30 s panel by six | `desk_llm.read_payload` → `roles`, `uncovered_roles`, `roles_note` |
| Analyzer UI sections | **done** | `/chart-analyzer` renders "Evidence by section" (ICT, SMC, SNR, liquidity, price action, structure, MTF, strategies detected, vision-vs-structure) plus snapshot, four candidates, counter and intel panels. |

## 12. Still open, and why

| Item | Reason it is open |
|---|---|
| Separate model call per panel role | cost: six extra 12–30 s calls per read. The roles are named, the uncovered ones are disclosed, and the evidence is attributed to an engine — but the calls are not split. |
| Fundamental series (yields, CPI, NFP) | the repository has no provider for these; the desk reports them missing rather than inventing numbers. |
| MAE/MFE used to mine failing conditions | **closed** — `grading` captures MFE/MAE, `Signal` persists them, and `memory.derive()` mines give-back, stopped-from-profit, deep-heat and fast-fail lessons with sample sizes. |
| Vision cross-check on a live vision provider | implemented and unit-tested; the sandbox has no vision model, so the live path returns `vision_cross: null`. |

Final verification of this pass: fresh-database backend suite **1003 passed, 0 failed**;
`/chart-analyzer` a11y 0, contrast 0, overflow 0; `tsc` clean; `next build` exit 0;
live analyzer call returns `sections` (ICT 2, SMC 2, SNR 5, price action 3, 4 strategies,
MTF 1h confirms), `intel` with 7 fresh headlines, `counter`, `candidates`
(WAITING FOR VALID ENTRY, 4 evaluated), `snapshot` and `data_quality`.

| Item | Why it is still open |
|---|---|
| Panel *roles* as separate model calls (vision/ICT/SMC/SNR/PA/MTF analysts) | the deterministic half (roles, discount, counter) is done; splitting the model panel into six roles would multiply the 12–30 s panel cost. Needs a product decision. |
| News provider wiring into the analyzer | **done** — the analyzer reads `desk_llm.symbol_news` and macro context through the ageing/dedupe/tier pipeline; unavailable feeds are stated explicitly. |
| Fundamentals provider values | the asset-class relevance map is done; the macro provider still returns nothing on this path in the sandbox. |
| Strategy-family backtest through the card engine | **done** — `strategy_backtest.run` replays one catalog strategy with costs/walk-forward/sessions, and `run_book` replays the whole catalog on shared cut points with metrics and calibration. |
| MAE/MFE capture and per-condition failure mining | **done** — grading records MFE/MAE and R, `signals` persists both, and `memory.derive()` mines the excursion lessons. |
| Analyzer UI sections for ICT/SMC/SNR/PA/MTF | **done** — `analyzer-detail.tsx` renders evidence-by-section, snapshot, four candidates, counter and intel blocks. |
| Vision-vs-data cross-checks beyond the offset | **implemented and unit-tested** — `vision_cross` reports offset/quality; a live cross-check needs vision-provider quota and currently returns `null` in the sandbox. |

See §7 for the decisions that shaped this list.
