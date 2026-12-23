# How SABAY Analytics Works

> A complete walk-through of the platform: what runs where, how a read becomes a
> signal, what every page does, and exactly what the LLMs are — and are not —
> allowed to decide.
>
> Written from the code, not from the marketing copy. File paths are real.

---

## Contents

1. [In one paragraph](#1-in-one-paragraph)
2. [The shape of the system](#2-the-shape-of-the-system)
3. [The four read paths](#3-the-four-read-paths-this-is-the-part-that-matters)
4. [The strategy and signal engine](#4-the-strategy-and-signal-engine)
5. [What the LLMs do](#5-what-the-llms-do-and-what-they-are-forbidden-to-do)
6. [The pages, one by one](#6-the-pages-one-by-one)
7. [Live data, streams and caching](#7-live-data-streams-and-caching)
8. [Accounts, plans and quotas](#8-accounts-plans-and-quotas)
9. [Persistence and lifecycle](#9-persistence-and-lifecycle)
10. [Background work](#10-background-work-no-browser-required)
11. [Running it (Windows)](#11-running-it-windows)
12. [Code map](#12-code-map)
13. [Tests and verification](#13-tests-and-verification)
14. [Honest constraints](#14-honest-constraints)

---

## 1. In one paragraph

SABAY Analytics is a **trading-desk web app**. A FastAPI backend pulls live candles
from public market-data providers, runs deterministic strategy engines and a gated
"structural" setup over them, and turns the result into a **card** (direction,
entry, stop, two targets). A Next.js frontend draws the chart, the card and all the
evidence. Large language models are used as **readers, explainers and rankers** —
a chart screenshot reader, six analysis agents, a grounded chat assistant, a
translator — but **they never invent a price, a stop or a target**. Every level in
the product is computed by code from the same candles the chart draws, so it can be
reproduced and graded later.

---

## 2. The shape of the system

```
                        ┌──────────────────────────────────────────┐
    browser  :3100 ────▶│  Next.js 16 app (homepage/)              │
                        │  React pages + /api/desk/* rewrite proxy │
                        └───────────────┬──────────────────────────┘
                                        │  /api/desk/:path*  →  /api/v1/:path*
                        ┌───────────────▼──────────────────────────┐
                        │  FastAPI (backend/), uvicorn 127.0.0.1:8000 │
                        │  api/  services/  engines/  smdi/        │
                        └───┬───────────────┬──────────────┬───────┘
                            │               │              │
                 ┌──────────▼─────┐ ┌───────▼──────┐ ┌─────▼──────────┐
                 │ market data    │ │ SQLite       │ │ LLM providers  │
                 │ Binance /      │ │ back-        │ │ OpenAI-compat. │
                 │ Yahoo / Biquote│ │ end/data/    │ │ HTTP providers │
                 │ + RSS/calendar │ │ desk.db      │ │ vision + text  │
                 └────────────────┘ └──────────────┘ └────────────────┘
```

| Piece | Where | What it is |
|---|---|---|
| API | `backend/app/` | FastAPI, Python 3.12, SQLAlchemy + SQLite |
| Web | `homepage/src/` | Next.js 16 App Router, React 19, Tailwind |
| Proxy | `homepage/next.config.mjs` | `/api/desk/:path*` → `http://127.0.0.1:8000/api/v1/:path*` |
| DB | `backend/data/desk.db` | users, cards, signals, trades, usage, audit |
| Ops | `ops/*.ps1` | start / stop / health / watchdog (Windows) |

Everything is local: one SQLite file, no Redis, no queue, no container. Background
work happens in-process (warmers, streams, alert evaluator).

---

## 3. The four read paths (this is the part that matters)

The product does **not** have one signal generator. It has four paths, and they
share the same market data but differ in what they produce:

All four paths take their side and levels from the **same** gate ladder — **SABAY Engine v16.0** (`gate-ladder-v16`; legacy `gate-ladder` v1–v15 rows stay in the record); trade-ready entries publish on **5m / 15m / 30m / 1h / 4h**, grade B+ (60), **ADX(14) ≤ 34** and higher-timeframe stretch **≤ 1.2 HTF ATR**. v16 keeps the same quality gate and widens publication: one active trade per symbol+timeframe, desk broadcast on all five timeframes and every trade-ready B+ rung. A readable-but-undecided higher timeframe can publish an aligned trigger or B+ pullback, while off-grid timeframes, late-trend and stretched-HTF setups stay priced as labelled plans
(`structural.evaluate_any` → `structural.repair` → `engine_checks.audit_levels`), so
they cannot disagree about what the plan is. They differ only in what they wrap
around it.

| Path | Entry point | Produces | Uses an LLM? |
|---|---|---|---|
| **A. Terminal read** | `GET /api/v1/markets/analysis` | The desk read: decision, evidence, levels, "why" | Only for the chat, not for the card |
| **B. Chart Analyzer** | `POST /api/v1/chart-analyzer/jobs` | A read of an uploaded screenshot | Yes — vision + final agent |
| **C. Desk cards / signals** | `POST /api/v1/cards/analyze` | A stored `Card`, and a `Signal` when it is tradeable | No |
| **D. Chart plan** | `GET /api/v1/markets/plan` | The same gate-ladder plan, drawn on `/chart` (no quota) | No |
| **E. Chart sweep** | `POST /api/v1/strategies/scan` | Rail dots for other pairs on the desk | No |

### A. Terminal read — `analysis.analyze()`

`backend/app/services/analysis.py`

1. Pull ~260 closed bars (`market.candles`).
2. **Freshness check** — `engine_checks.freshness()` measures the age; a stale series
   is published at `quality: low` with the age named, not withheld.
3. Indicators: EMA20/50, RSI14, MACD, ATR14, swings; ICT/SMC zones (`_ict`).
4. Multi-timeframe read across 5m/15m/1h/4h (`_frame_read`) and the timeframe above
   (`engine_checks.higher_timeframe`).
5. Votes from technical + ICT + MTF lenses produce a *proposal*, and the confluence
   checklist (`engine_checks.confluence`) produces the narrative.
6. **The shared gate ladder decides** the side and the levels: the *same*
   `structural.evaluate_any()` call the Chart Analyzer and the card engine use (§4.3).
   The votes are kept as the explanation, not as the decider.
7. `engine_checks.audit_levels` re-checks the geometry (stop on the winning side,
   targets in order, R:R floor). An objection repairs the entry once and then
   publishes with `audit_refused: true` / `quality: low` — it never blanks the card.
8. Returns `decision`, `main_reasons`, `technical`, `ict`, `mtf`, `confluence`,
   `audit`, `invalidation`, `setup` (the "why this trade" block), `conflicts`.

The terminal calls this on **Analyze**, then runs the six agents (`/agents/analyze`)
and only publishes the card when both settle (`scanPhase: reading → scanning → done`).

### B. Chart Analyzer — `services/chart_read.py`

1. `POST /chart-analyzer/jobs` starts a job (a screenshot read takes 20–90 s, so it
   cannot be a plain request). `GET /chart-analyzer/jobs/{id}` reports progress.
2. **Vision** (`engines/llm/vision.py`) transcribes the candles and levels from the
   image; `vision_audit` scores the transcription arithmetically.
3. The transcribed series is stitched onto real feed history to reach ≥240 bars
   (`chart_read.MIN_SERIES_BARS`): the gate needs 120 and its folded higher
   timeframe needs 240, so a shorter stitch could never quote a level.
4. **Six agents** run on those bars (`services/six_agents.py`).
5. `structural.evaluate_any()` builds the plan from the **gate ladder** (§4.3);
   the **candidate board** (`services/candidates.py`) audits the levels. If the
   audit objects, the entry is repaired once (moved to the price now, risk kept)
   and re-audited; a surviving objection downgrades the card to `quality: low` with
   `audit_refused: true` instead of deleting the plan.
6. `vision_cross` checks the levels the model *drew* against the levels the engines
   *measured*; a series more than 1% away from the live price no longer withholds
   the read — the plan is built on the live series instead and the payload says so.
7. Verdict: **a plan on every read**, carrying `tier` (`gated`, `aligned_trigger`,
   `pullback_limit`, `counter_htf`, `momentum`, `engine`), `tier_label` and
   `quality` (`high`/`medium`/`low`). The raw engine card is kept as `card`
   (context only, labelled).

### C. Cards and signals — `plans.create_card()` → `engine.analyze()`

`backend/app/services/plans.py`, `engine.py`

- One press of Analyze creates one `Card` per user × symbol × timeframe × candle ×
  source (`uq_card_candle`); pressing twice on the same bar is a **cached read**.
- Card kinds: `TRADE_NOW` (an order now), `PLAN` (reference levels, not an order),
  `RESTING` (a limit — only when the candidate board has a real level), `REFUSED`.
- The Terminal's **Analyze** posts `/cards/analyze`, so the desk's read is recorded:
  **every priced card writes one `Signal` row** (`plans._publish_signal`, one per
  card) into the Signals feed, with its own kind. `TRADE_NOW` (the gated rung) is a
  published trade; `PLAN` / `RESTING` are plans — shown in the feed, labelled, and
  excluded from the track-record headline (`grading.track_record` reports them under
  `plans`).
- **A PLAN costs no daily signal. A `TRADE_NOW` spends one.**
- Cooldowns: too many stop-outs on a symbol in the window refuses a new card;
  a news blackout refuses entries around a high-impact release.

### D. Chart plan — `GET /markets/plan`

The chart draws the **same** gate-ladder decision Terminal and Chart Analyzer read
(`analysis.analyze` → `decision`). The endpoint is public, quota-free and calls no
model, so polling it cannot spend signals or move the plan away from the other
surfaces.

### E. Chart sweep — `strategies/scan.py`

`POST /strategies/scan` runs the engine registry over every symbol × timeframe,
**cache-first**: one read per pair per closed bar. On `/chart` it now only powers the
tiny rail dots for pairs elsewhere on the desk; the trade drawn on the glass comes
from the shared `/markets/plan` decision above.

---

## 4. The strategy and signal engine

### 4.1 Data

`services/feed.py`, `services/biquote.py`, `services/market.py`

| Instrument | Provider |
|---|---|
| XAUUSD | Biquote live SignalR tick (preferred) → Yahoo `GC=F` fallback |
| BTCUSDT / ETHUSDT | Binance (`data-api.binance.vision`) |
| EURUSD / GBPUSD / NAS100 / USO | Yahoo Finance chart API |
| Calendar | TradingView public economic-calendar JSON |
| Headlines | Public RSS newsroom feeds |

Rules baked in: providers are never blended into one series, each row carries its
provider and timestamp, a stale value is labelled `STALE` not silently served, and
a historical window (`end_ts` in the past, used by grading and backtests) is served
by a **deterministic tape** — the app never pretends it has real past bars it does
not have.

### 4.2 Indicators

`app/engines/indicators/*` — EMA, SMA, RSI, MACD, ATR, ADX, Bollinger, Keltner,
Donchian, stochastic, VWAP-ish volume proxies, pivot points. All vectorised numpy,
all computed from closed bars only.

### 4.3 The structural gate (the core of the signal)

`backend/app/services/structural.py`

A card is published **only** when all of these hold, in order:

1. **Trend** — the 20/50 EMA stack is separated by ≥ **0.5 × ATR** (a flat stack is
   noise, not a trend).
2. **Persistence** — the gap stayed on the same side for the last **3 closed bars**
   (this is what kills the "BUY then SELL one minute later" whipsaw).
3. **Higher timeframe** — the folded timeframe (4× the chart's) agrees with it,
   read from real OHLC folds, completed folds only.
4. **Trigger** — either price closed beyond the last **20-bar** extreme
   (continuation), or price tagged the 20 EMA and the bar left a **rejection wick**
   ≥ 0.2 × ATR back with the trend (pullback).
5. **Stop** — beyond the 40-bar swing, at least **1.8 × ATR** from entry, capped at
   **3.2 × ATR**. (A screenshot-supplied level only refines the stop when it sits
   *beyond* that noise floor.)
6. **Targets** — fixed **TP1 = 2.8R, TP2 = 3.5R**, managed as a measured
   scale-out: half the position is banked at TP1, the stop moves to entry, the
   runner targets TP2. Before TP1 the risk is the full 1R.

`evaluate()` is the strict gate: when any of 1–4 fails, it produces no card and
returns the reason as a sentence (e.g. *"the 15m stack points up but the higher
timeframe is undecided; the desk only trades with the larger trend"*).

`evaluate_any()` is what the **Chart Analyzer** publishes from. It walks a ladder so
a read never ends in a blank card, and every rung is labelled:

| Rung | When it fires | Order | Quality |
|---|---|---|---|
| `gated` | trend + higher timeframe + trigger | market | high |
| `aligned_trigger` | trend + trigger, HTF undecided | market | medium |
| `pullback_limit` | trend, no trigger yet | limit at/below the 20 EMA | medium |
| `counter_htf` | trend + trigger, HTF against it | market | low |
| `momentum` | no trend stack: range break or drift | market | low |
| `engine` | no structural card could be built | market | low |
| (floor) | no readable series at all — sized from the live price | market | low |

Every rung keeps the same invariants — stop beyond the swing and inside
0.8–3.4 × ATR, TP1 = 2.8R, TP2 = 3.5R — so the candidate board can still audit and
refuse the geometry rather than the prose. The levels are arithmetic on closed bars;
nothing is invented to avoid saying "no".

Measured on the real replay series (`scripts/gate_replay.py`, 91 filled gated
trades across 15m/1h/4h, costs applied, chronological halves): **62.6% win rate,
+0.69R expectancy, PF 3.60, max drawdown 3.19R** (halves +0.68R / +0.71R). The
publication filter (no chase beyond 2.2 ATR, no RSI exhaustion, no fresh EMA
cross) and the TP1 2.8R / TP2 3.5R scale-out are what moved expectancy from the
earlier +0.41R baseline to +0.69R.

### 4.4 The candidate board

`backend/app/services/candidates.py`

Four candidates are always evaluated — **BUY NOW / SELL NOW / BUY LIMIT /
SELL LIMIT** — and the strongest survivor is reported:

- *aligned*: a candidate that fights the read is rejected, not down-weighted;
- *geometry*: stop behind the level, targets in order, R:R ≥ 1.5;
- *reachable*: a limit further than 1.25 × ATR is a wish;
- *location*: a limit into discount (buy) / premium (sell) scores higher;
- *no invention*: a limit exists only if a structure (FVG, order block, swing)
  supplies the level — otherwise the row is blocked with the reason.

If nothing survives: **WAITING FOR VALID ENTRY** — and that is shown, not hidden.

### 4.4b The engine ↔ strategy contract

The strategy catalogue and the engine library are one package now, and the link
between them is enforced rather than assumed (`app/engines/strategies/contract.py`):

| Rule | What it prevents |
|---|---|
| every strategy's `detector` is a **registered** engine id | a catalogue row pointing at an engine that was renamed or deleted |
| every detector engine has a **directional adapter** | an engine that can never report a side |
| no adapter points at a missing engine | dead adapters left behind by a refactor |
| every detector engine is used by at least one strategy | an orphan engine with no documentation |
| a runnable *candle* strategy must have a detector | "IMPLEMENTED" rows that cannot run |
| external-data rows (calendar, sentiment, funding, macro series) are classified **context** | macro reads being mistaken for candle detectors |

Current state: **22 engines** (21 detectors + 1 context-only validator), **67 strategies
wired to a detector**, 16 strategy rows reading external feeds (calendar, sentiment,
funding, macro series) and the rest declared research-only.

`GET /api/v1/strategies/coverage` returns the family coverage **and** the whole
contract (`engine_contract`): counts, a per-engine table of which strategies use it,
and every gap. `contract.ensure_contract()` raises with the exact broken links, and
`tests/strategies/test_engine_contract.py` calls it — so the catalogue and the engine
library cannot drift apart in a merge.

### 4.4c One reading, every family that takes it

Confluence publishes **one finding per detector** — two strategies on the same engine
count as one vote, which is what stops "five oscillators agree" from looking like a
crowd. That dedupe used to decide *which family* got the credit, and when a second
strategy was wired to the same detector the fact followed the winning strategy into
its family and left the other one a confirmation short: the trend family silently
refused a setup the engine had produced.

Now a finding is credited to **every executable strategy that shares its detector and
its concept** (`orchestrator._reading_holders`), and to nothing else — not to a
strategy reading a different concept from the same engine, never across detectors.
The vote count is unchanged; only who may use the fact is.

The trend engine itself now publishes two more facts, because three catalogue
strategies named them and nothing computed them:

| Block | What it says |
|---|---|
| `donchian` | 20-bar channel taken over the bars **before** the current one (a channel containing the current high could never be broken), plus the bar where the current excursion broke it |
| `supertrend` | 10-bar ATR bands × 3, ratcheted, with the side and the bar of the last flip |

Supertrend and the channel break lead the trend engine's directional read because
they update on the bar that causes them; +DI/−DI and PSAR are smoothed and can lag a
turn by several bars.

### 4.5 The other gates

| Check | File | What it does |
|---|---|---|
| Freshness | `engine_checks.freshness` | Refuses a read on a stale series |
| Confluence | `engine_checks.confluence` | N-of-M checklist (trend, momentum, structure, HTF, volatility) |
| Level audit | `engine_checks.audit_levels` | Stop on the winning side, targets in order, R:R floor, entry reachable |
| Counter | `counter.py` | Correlated indicators count once; the "case against" is built from evidence rows |
| Confidence | `engine_checks.confidence` | Bounded score from votes, confluence, conflicts |
| 22 engines | `app/engines/*` | `technical.trend`, `technical.momentum`, `technical.moving_averages`, `technical.volatility`, `technical.volume`, `structure.market_structure`, `smc.zones`, `ict.liquidity`, `snr.confluence`, `levels.support_resistance`, `levels.pivots`, `price_action.patterns`, `patterns.harmonic`, `bbma.setups`, `ichimoku.cloud`, `orderflow.pressure`, `volume.profile`, `wyckoff.phase`, `mtf.multi_timeframe`, `regime.market_regime`, `correlation.cross_asset`, `risk.plan_validation` |

Every engine is deterministic and synchronous: same bars in, same output out.

### 4.6 From card to track record

`plans.py` → `grading.py` → `trading.py`

```
Card (per candle)  ──TRADE_NOW──▶  Signal  ──grade_signal()──▶  outcome
        │                             │                          tp2 / tp1_sl / sl / timeout
        └──PLAN──────────────────────▶│                          (unfilled = not a result)
                                      └─▶  track record, journal, performance
```

`grading.grade_signal()` replays the signal against price with unflattering rules:
stop wins ties, an entry that never filled is not a win, a trade open longer than
24 h is closed as timed out.

---

## 5. What the LLMs do (and what they are forbidden to do)

### 5.1 The rule

> **Models read, explain, rank and translate. They never emit a price.**
> Entry, stop, TP1 and TP2 are always computed by code from the same closed bars
> the chart draws. A model that returns a number the engines cannot reproduce is
> rejected by a gate, and the response says which engine produced the answer
> (`llm` or `fallback`).

### 5.2 Provider layer

`backend/app/engines/llm/providers.py`, `router.py`

- OpenAI-compatible HTTP providers configured from the environment
  (`LLM_*` / `backend/.env`), each with a **reasoning model** (decision/critic roles), a **fast
  model** (specialist roles) and an optional **vision model**.
- **Failover**: providers are tried in order, first successful response wins.
  Fallback model names cover a provider that 404s a model. A total failure is
  reported honestly (`ModelUnavailableError`) and the deterministic read is used.

### 5.3 The six agents — `services/six_agents.py`

Exactly six, always in this order:

| # | Agent | What it does | LLM? |
|---|---|---|---|
| 1 | **Technical** | Runs every strategy engine, indicators, price action, structure, ICT/SMC, MTF, agreement/conflict | No |
| 2 | **Fundamental** | Economic-calendar records + macro readings, asset-aware | No |
| 3 | **Sentiment** | Fear & Greed + volume/order-flow *proxies*, labelled as proxies | No |
| 4 | **News** | RSS headlines + scheduled events, sourced and timed | No |
| 5 | **Risk** | Deterministic validation of the plan (levels, R:R, spread, staleness, sizing) — **no LLM arithmetic** | No |
| 6 | **Final** | One LLM call over the five reports, then a deterministic gate | **Yes** |

Decision vocabulary is fixed: `BUY · SELL · BUY_LIMIT · SELL_LIMIT · NO_SETUP`.
The final agent may pick a side and argue; the gate may override it and the payload
records which report was missing.

### 5.4 The LLM analyst roles — `engines/llm/agents.py`

`chart_analyst · technical_analyst · ict_analyst · structure_analyst ·
macro_analyst · news_analyst · fundamental_analyst · sentiment_analyst ·
risk_analyst` plus `critic` and `decision`.

Each role is given **only its own evidence digest** (`ROLE_EVIDENCE`), so a macro
role cannot talk about order blocks it was never shown. Roles fan out in waves,
empty roles are retried once, and the critic reviews the decision.

### 5.5 Vision — reading a screenshot

| Module | Job |
|---|---|
| `llm/vision.py` | Image → candles, levels, bias, last price. Only providers marked multimodal and given a vision model are asked. |
| `llm/vision_audit.py` | Arithmetic audit of that transcription (OHLC sanity, ATR consistency, gaps) |
| `llm/vision_cross.py` | Cross-checks what the model *drew* (support/resistance) against what the engines *measured* (FVGs, swings, zones) |

A transcription more than 1% away from the live price withholds the read instead of
quoting an entry from it.

### 5.6 The LLM desk read — `services/desk_llm.py`

`POST /api/v1/markets/analyze` returns the deterministic read **plus** an `ai`
block:

1. Engine evidence (all 22 registered engines on the same bars).
2. Macro (Fear & Greed, regime) and the next high-impact releases.
3. News with sources and ages.
4. **One model call** that may only describe what it was given and pick a side.
5. **A gate**: unresolvable evidence ids, malformed JSON or impossible level
   ordering → the deterministic read wins and `engine: "fallback"` is returned.

### 5.7 The chat assistant — `services/desk_ai.py`

`POST /api/v1/markets/ask`, `POST /api/v1/content/chat/ask`

Grounded by construction: the prompt carries quotes, the analysis payload and the
calendar — and the assistant answers from the caller's own cards, trades and grading
rules. It **cannot invent a level because it never generates numbers that are not
already in the database**. With no provider available it says so and returns a
deterministic summary labelled `engine: "fallback"`.

### 5.8 The rest of the model surface

| Feature | Endpoint | Model job |
|---|---|---|
| Best setup | `POST /markets/best-setup` | Engines score 3 timeframes, **one** model call ranks them |
| Indicators ask | `POST /content/indicators/ask` | Explains an indicator, grounded in the current read |
| News read | `POST /markets/news/analyze` | Summarises headlines with sources |
| Event read | `GET /markets/events/{id}/read` | Pre/ post-release read for one event |
| Zone explain | `POST /markets/read` | Narrates the ICT zones the engine already computed |
| Translate | `POST /content/translate` | Khmer translation shown **beside** the original, never instead of it |
| Learning | `GET /engines/learning/*` | Lessons, performance, change proposals from graded outcomes |

### 5.9 Cost control

Every model-spending call is metered in **credits** (`cfg.credit_*`): chat 10,
desk analyze 15, best setup 20, agent scan 25, chart snap 30, analyzer read 40,
panel 60. Daily quotas and plan limits are enforced before the work starts, not
after it fails.

---

## 6. The pages, one by one

| Route | What the user does | What powers it |
|---|---|---|
| `/terminal` | Chart + Analyze / Best setup / Trade, the card, the dock, six agents, chat | `markets/candles`, SSE `markets/stream`, `markets/analysis`, `agents/analyze`, `markets/best-setup`, `trading/*` |
| `/chart` | A chart and nothing else: the shared gate-ladder plan plus every stored signal history marker drawn automatically | `markets/candles` 800 bars (15 s) + `markets/plan` (30 s) + `signals` history up to 500 (15 s) + `strategies/scan` rail dots (20 s), no model |
| `/chart-analyzer` | Upload a screenshot, watch it being read step by step | `chart-analyzer/jobs` + polling |
| `/dashboard` | Overview: prices (top mover highlighted), latest cards, the honest record with an equity sparkline, and a per-symbol R scorecard. No signal feed here — that is /signals' job — and no provider chips: plumbing is not information | `markets/quotes`, `cards`, `track-record` (now also returns `equity` + `by_symbol`) |
| `/signals` | Every published setup with its outcome, unfilled ones included | `trading/signals` |
| `/news-signals` | High-impact releases with each exposed instrument's lean | `markets/events`, `event_desk`, `markets/events/{id}/read` |
| `/news` | Headlines with publisher, time, link, optional Khmer translation | `content/news`, `content/translate` |
| `/backtest` | Replays rule-based strategies on history | `meta/backtest`, `meta/backtest/strategies` |
| `/alerts` | Price alerts, checked against the live feed (never places an order) | `trading/alerts`, background evaluator |
| `/profile` | Identity and the account logo: pick a colour + mark from the presets, edit the display name, see today's usage | `account/profile` (GET/PATCH), presets served by the API — nothing is uploaded |
| `/settings` | Notifications, Telegram link | `account/settings`, `account/telegram/*` |
| `/subscription` | Plans, KHQR checkout, promo, referral | `account/billing/*`, `account/promo/*` |
| `/workspace` | Team/free workspace view | shared shell |
| `/admin` | Ops: users, plans, usage | `admin/*` (role-gated) |

### The terminal, step by step

```
open /terminal
  ├─ GET /markets/candles        draw the chart (closed candles + forming bar)
  ├─ GET /markets/quotes         watchlist prices
  ├─ GET /markets/stream (SSE)   ticks, candle updates, feed status
  └─ GET /markets/calendar       event markers

press Analyze
  ├─ GET /markets/analysis       deterministic read (structural gate + evidence)
  │     └─ decision · main_reasons · setup{trigger, htf_trend, stop_atr, reason}
  ├─ POST /agents/analyze        six agents → final LLM call → gate
  └─ when both settle (reading → scanning → done):
        ├─ card drawn on the chart with entry / stop / tp1 / tp2
        ├─ dock shows WHY THIS TRADE or WHY NO SETUP
        └─ Trade opens the ticket, which writes the read's own levels
```
---

## 7. Live data, streams and caching

### Streams

| Transport | Endpoint | Carries |
|---|---|---|
| SSE | `GET /api/v1/markets/stream?symbol=XAUUSD&interval_ms=2000` | Quote ticks, candle updates, feed status |
| SSE | `GET /api/v1/meta/stream` | Desk-level status |
| WebSocket | `/market-data/ws` (`app/smdi/gateway.py`) | `SUBSCRIBE` / `UNSUBSCRIBE` / `PING` → `tick`, `candle_update`, `candle_closed`, `feed_status`, `error` |

The WebSocket reuses the desk session cookie. Anonymous access is closed unless
`SPT_SMDI_ALLOW_ANON=1` is set explicitly.

### Warmers and background refresh

Started in `app/main.py` `lifespan` (skipped when `SPT_ENV=test`, so tests never
touch the network):

| Starter | Service | Keeps warm |
|---|---|---|
| `feed.start_warmer()` | `services/feed.py` | Quotes and candle series for every symbol |
| `biquote.start()` | `services/biquote.py` | One SignalR connection for the live XAUUSD tick |
| `news_service.start()` | `services/news.py` | RSS headlines |
| `research_news.register()` | `services/research_news.py` | Research/sentiment sources |
| `calendar_service.start()` | `services/calendar.py` | Economic calendar; 45 s refresh around a print |
| `seed()` | `services/seed.py` | Demo seed data on first boot |
| `market_service.start()` | `smdi/gateway.py` | The streaming market-data service |

### Cache and honesty rules

- Every cached quote/candle carries `provider`, `received_at`, `age_ms` and a
  `data_status` of `LIVE · DELAYED · STALE · OFFLINE`.
- Providers are never blended into one series; a fallback is labelled as itself.
- A failed refresh backs off per provider instead of hammering it.
- A request for a **historical** window (`end_ts` in the past — grading, backtests)
  is served by a deterministic tape, because that is the only series that exists
  for the past. The UI never presents the tape as real history.

---

## 8. Accounts, plans and quotas

### Auth

| Endpoint | Purpose |
|---|---|
| `POST /auth/register` | Email + password sign-up |
| `POST /auth/login` | Session cookie (httpOnly), rate limited per IP |
| `POST /auth/logout` | Ends the session |
| `GET /auth/me`, `GET /auth/me/usage` | Identity and today's counters |
| `GET /auth/google/start` → `/callback` → `POST /exchange` | Server-side Google OAuth code flow (the client secret never reaches the browser) |

### Plans

`core/config.py` — `PLAN_LIMITS` and `PLAN_FEATURES`:

| Plan | Signals/day | Credits/day | Alerts | Analyzer reads/day | Screenshots/day | Price |
|---|---|---|---|---|---|---|
| Free | 3 | 25 | 20 | 0 | 0 | 0 |
| Plus | 10 | 150 | 50 | 0 | 0 | 15 |
| Pro | 25 | 1,000 | 150 | 3 | 30 | 25 |
| Premium | unlimited | unlimited | unlimited | 1,000 | 100 | 50 |

Page access is separate (`FEATURE_PLANS`): the terminal is on every plan; the
chart analyzer, signals, news and backtest unlock on Pro and are unlimited on
Premium. `require_feature()` raises a **402 with the upgrade options**, which the
web app renders as a lock screen rather than a dead link.

### What costs what

- **A signal** (`usage.consume_signal`) is charged only by a `TRADE_NOW` card or a
  tradeable terminal read, and the key is the closed bar
  (`symbol:timeframe:as_of`) — re-reading the same bar is a refresh, not a second
  signal.
- **Credits** (`cfg.credit_*`) are charged per model-spending action: chat 10,
  desk analyze 15, best setup 20, agent scan 25, chart snap 30, analyzer read 40,
  panel 60, news read 12, event read 8, zone explain 10.
- Quota is checked **before** the work starts, and a refusal never leaves a
  half-published card.

---

## 9. Persistence and lifecycle

Tables (`backend/app/models.py`):

```
users · auth_sessions · user_settings · usage_daily
cards · card_events · signals · trades · journal · alerts · agent_reads
subscriptions · referrals · chat_threads · chat_messages
news · pulse · news_events · backtests · google_identities · oauth_handoffs · audit_log
```

### Card lifecycle

`services/plans.py`

| State | Meaning |
|---|---|
| `ARMED` | A plan exists, the level has not been reached, an alert is armed |
| `LIVE` | Re-checked and confirmed — the only state that may become a trade |
| `STILL` | Price reached the level but the re-check did not confirm |
| `EXPIRED` | `valid_until` passed with the level never reached |
| `CANCELLED` | Cancel condition hit, or the user dismissed it |
| `REFUSED` | The desk declined (R:R floor, cooldown, news blackout) |

Every transition writes a `card_events` row (`cached_read`, `geometry_refreshed`,
`strategy_changed`, `alert_armed`, …), so the audit trail is a database fact, not a
log line.

### Signals and the record

- `plans._publish_signal()` writes a `Signal` only for a tradeable card.
- `grading.grade_signal()` replays each signal against price: **stop wins ties**,
  an entry that never filled is not a result, and a trade open past 24 h is closed
  as timed out (`tp2`, `tp1_sl`, `sl`, `timeout`).
- `trading.performance` / `trading.track-record` and the Signals page read the same
  graded rows — there is one record, not a marketing number beside an internal one.

---

## 10. Background work (no browser required)

| Task | File | Does |
|---|---|---|
| Alert evaluator | `services/alerts.py` | Compares armed levels with the live quote; marks fired and notifies Telegram |
| Desk broadcast | `services/desk_broadcast.py` | Sweeps pairs, stores strong setups, delivers entries and their results to Telegram |
| Signal broadcast | `services/broadcast.py` | One message per published signal, plus its outcome |
| Plan expiry | `desk /plans/expire` + `plans.py` | Retires stale plans and arms the next alert |
| Feed warmers | `services/feed.py` | Keeps quotes and candles hot |
| Biquote stream | `services/biquote.py` | One real-time gold socket for the whole process |

All of it runs inside the API process and is cancelled on shutdown; none of it
runs under `SPT_ENV=test`.

---

## 11. Running it (Windows)

```
ops\start-all.ps1     # backend + frontend, detached, logs to logs\
ops\health.ps1        # probes :8000/api/v1/health and :3100/
ops\stop-all.ps1      # normal termination, no unrelated kills
ops\watch.ps1         # supervisor loop with exponential backoff
```

- API: `backend\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000`
- Web: `npx next start -p 3100` with `SPT_DIST_DIR=.next-prod` (prod) or `next dev`
- Logs: `logs\backend-main.log`, `logs\backend-main.err.log`, `logs\backend-watchdog.log`,
  `logs\web-prod.log`
- Recovery: the **SPT Backend Watchdog** scheduled task runs every minute through
  `ops\watchdog-launch.vbs` (a GUI-subsystem launcher, so no PowerShell window ever
  flashes) and starts the API when port 8000 is down.

---

## 12. Code map

| Area | Files |
|---|---|
| HTTP surface | `backend/app/api/*.py` |
| Market data | `services/feed.py`, `services/biquote.py`, `services/market.py`, `smdi/*` |
| Read + evidence | `services/analysis.py`, `services/engine_checks.py`, `services/counter.py`, `services/intel.py`, `services/sentiment.py` |
| Signal engine | `services/engine.py`, `services/structural.py`, `services/candidates.py` |
| Engines | `backend/app/engines/analyzers/*` (22 executable analyzers), `engines/indicators/*` |
| Strategy layer | `backend/app/engines/strategies/*` — catalog (100 defs), families (16 + macro context), detectors, setups, confluence, reliability, orchestrator, `contract.py` |
| Screenshot read | `services/chart_read.py`, `engines/llm/vision*.py` |
| Agents | `services/six_agents.py`, `engines/llm/agents.py` |
| LLM plumbing | `engines/llm/providers.py`, `router.py`, `validation.py`, `json_repair.py` |
| Cards / signals | `services/plans.py`, `services/grading.py`, `services/agent_history.py` |
| Chat | `services/desk_ai.py`, `api/content.py` |
| Pages | `homepage/src/app/(app)/*/page.tsx` |
| Terminal UI | `homepage/src/components/app/terminal/*` |
| Charts | `homepage/src/components/app/candles-chart.tsx`, `desk-chart.tsx` |
| Shared API client | `homepage/src/lib/*` |
| Ops | `ops/*.ps1`, `ops/README.md` |

---

## 13. Tests and verification

```
cd backend
.\.venv\Scripts\python.exe -m pytest        # ~1,100 tests, no network
.\.venv\Scripts\python.exe -m ruff check app tests

cd ..\homepage
npx tsc --noEmit                            # typecheck
npx next build                              # production build
```

What the suite protects: engine determinism and level geometry, the structural
gate (trend/persistence/HTF/trigger), candidate ranking, the chart-analyzer payload
contract, plan quotas and metering, grading rules, auth and plan gates, and the
no-invented-level rule in every read path.

---

## 14. Honest constraints

1. **History is a tape.** For timestamps in the past, the app serves a deterministic
   series (it is what grading and backtests use). Only live windows use real
   provider data.
2. **Models are optional.** With no provider configured or every provider failing,
   every read still works deterministically; the `ai` block says
   `engine: "fallback"` and why.
3. **Provider limits are real.** Yahoo/Binance/calendar feeds rate-limit; the app
   backs off and labels the data rather than inventing a value.
4. **One process, one SQLite file.** That is deliberate for a single-desk
   deployment; horizontal scaling would need a database server and a queue.
5. **A signal is a plan, not advice.** The desk prints a refusal when the gates
   fail, keeps a public track record, and never hides the losing rows.

## 9. AI analyst skill (`SKILL.md`)

The research-backed market-analysis skill for AI agents/LLMs lives at
`.agents/skills/market-analysis/SKILL.md`. It defines the ordered protocol
(data quality/time integrity → regime/volatility → HTF → structure/levels →
entry timing → catalysts → risk/scale-out → adversarial self-check →
calibration/decision), hard anti-hallucination rules, failure modes and
evaluation discipline. Its compact runtime rules are implemented in
`backend/app/engines/llm/skills.py` (v10.0.0) and injected into the desk's LLM
prompts (`six_agents` final, `desk_llm` read/best-setup/news, vision).
