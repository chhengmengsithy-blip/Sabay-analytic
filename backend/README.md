# Desk API — SABAY Analytics

FastAPI + SQLAlchemy. One process, **real market data** from public providers,
and every desk rule enforced server-side. SQLite by default; point
`SPT_DATABASE_URL` at PostgreSQL (Neon) to run on a hosted database.

```bash
# from backend/
py -3.12 -m venv .venv
.venv/Scripts/python.exe -m pip install --index-url https://pypi.org/simple -r requirements.txt
.venv/Scripts/python.exe -m uvicorn app.main:app --reload --port 8000
```

* API: <http://127.0.0.1:8000/api/v1>
* Docs: <http://127.0.0.1:8000/docs>
* Health: <http://127.0.0.1:8000/api/v1/health>
* Demo login: **demo@desk.local / demo1234** (VIP, seeded with 30 days of record)

## Database

`SPT_DATABASE_URL` picks the database. Unset, it is the SQLite file
`data/desk.db`, created on first boot. For Neon / PostgreSQL:

```bash
# requirements.txt already carries psycopg[binary] for this
SPT_DATABASE_URL=postgresql+psycopg://USER:PASSWORD@ep-xxx.REGION.aws.neon.tech/neondb?sslmode=require
```

Then boot once to create the schema (`init_db`), and copy an existing SQLite
file across if you have one:

```bash
.venv/Scripts/python.exe scripts/migrate_sqlite_to_postgres.py            # copies data/desk.db
.venv/Scripts/python.exe scripts/migrate_sqlite_to_postgres.py --reset    # replaces what is in the target
```

Notes for PostgreSQL: `Integer` columns compile to `BIGINT` there (SQLite's
INTEGER is 64-bit and every epoch column holds milliseconds), `init_db` adds
missing columns through the SQLAlchemy inspector instead of SQLite's `PRAGMA`,
and the migration script resets each `SERIAL` sequence past the copied ids.
The tests always run on SQLite: `tests/conftest.py` overrides the URL.

### The Neon database

Everything that runs the desk reads **one Neon database**: the `main` branch of
project `sabay-analytics` (org `chheng`, region `aws-ap-southeast-1`, PG 18).
`backend/.env` carries it as `SPT_DATABASE_URL=postgresql+psycopg://…`, and the
repo is linked to it (`neon link`, git-ignored `.neon`). Local development and
a deployment therefore read and write the same data; nothing in the running app
falls back to SQLite. Only the test suite and `scripts/final_verification.py`
use their own throwaway SQLite files, because they create and drop tables.

The project also has a `dev` branch — a copy-on-write clone taken before the
switch and left untouched since. It is spare, not wired to anything. To use a
branch for a risky migration, cut one from `main`, point `SPT_DATABASE_URL` at
it while you work, then delete it:

```bash
neon checkout feat-x --create --no-env-pull
neon connection-string feat-x --ssl require     # → SPT_DATABASE_URL=postgresql+psycopg://…
neon branches delete feat-x                     # when the work is merged
```

A new branch inherits its parent's data at the moment it is created, so a
branch cut for schema work already has the desk's rows in it. `neon env pull`
is deliberately not used here: it writes `DATABASE_URL`, while this app reads
`SPT_DATABASE_URL`.

## Market data (real, key-free)

`app/services/feed.py` is the only place that routes provider data. Every
response is cached, so the desk is fast and never hammers a source:

| Desk symbol | Provider | Ticker | What the price actually is |
|---|---|---|---|
| XAUUSD | **Biquote** (live tick + SignalR) | `XAUUSD` | OTC gold mid, real time; labelled Yahoo/`GC=F` fallback when the adapter is down |
| BTCUSDT | Binance market-data mirror | `BTCUSDT` | Binance spot |
| ETHUSDT | Binance market-data mirror | `ETHUSDT` | Binance spot |
| EURUSD | Yahoo Finance | `EURUSD=X` | Cash FX |
| GBPUSD | Yahoo Finance | `GBPUSD=X` | Cash FX |
| NAS100 | Yahoo Finance | `^NDX` | Nasdaq-100 cash index |
| USO | Yahoo Finance | `CL=F` | WTI front month |

Rules the feed follows:

* **Never lie.** A provider failure returns `None`; the desk's deterministic tape
  is an explicit fallback, and the UI labels it `local tape` instead of showing a
  made-up number. When the feed is down the price cells read `—`.
* **Never hammer.** Candles are cached 45 s, quotes 8 s, and a failed provider
  backs off for 12 s. Forming bars are dropped, so every candle is a closed one.
* **Replays stay stable.** `candles(..., end_ts=<past>)` — grading and backtests —
  still use the deterministic series, because that is the only series that exists
  for the past. Live reads use the feed.

Endpoints (public, no session):

```
GET /api/v1/markets/quotes                      # every symbol + session change
GET /api/v1/markets/candles?symbol&timeframe    # real OHLC bars + source
GET /api/v1/markets/read?symbol&timeframe       # desk read from those bars
GET /api/v1/markets/status                      # provider health
```

`/markets/read` computes EMA(20/50), RSI(14) and ATR(14) on the fetched series and
returns direction, entry, stop, TP1/TP2 and the rule agreement. No seed, no stored
state — the same bars always produce the same read.

### Streaming market data (`app/smdi/`)

The feed above is a request/response fallback. The streaming layer next to it is
what charts, engines and agents should use: four provider adapters (Binance spot,
Alpaca IEX, Twelve Data, BiQuote), one canonical `Tick`/`Candle` contract, a
candle builder for 1m…1mo, a PostgreSQL store for closed bars, and a WebSocket
gateway at `/api/v1/market-data/ws`. It starts only with
`SPT_SMDI_AUTOSTART=1`, and a provider without credentials is reported as
`UNAVAILABLE` rather than simulated.

Status is per instrument and per provider (`LIVE`, `DELAYED`, `STALE`,
`OFFLINE`, `UNAVAILABLE`, `PARTIAL`); Alpaca is always `PARTIAL` because the free
plan is IEX, not the consolidated tape. Details, endpoint list and the exact
limitations: [`docs/MARKET_DATA_IMPLEMENTATION_PROGRESS.md`](docs/MARKET_DATA_IMPLEMENTATION_PROGRESS.md).


Run the suite:

```bash
.venv/Scripts/python.exe -m pytest          # 33 tests
```

### Biquote XAUUSD live feed (`app/services/biquote.py`)

Gold comes from the public Biquote API and its SignalR hub — one managed socket
for the whole process, no key required:

* `GET https://biquote.io/api/XAUUSD` — bid/ask/mid, spread, source, market state
* `GET https://biquote.io/api/XAUUSD/ohlc?interval=1m&limit=300` — history
* `wss://biquote.io/hubs/tick` — `Subscribe(['XAUUSD'])`, `ReceiveTick`,
  `ReceiveCandle`

The price used everywhere is `mid` (Biquote reports `last = 0` for FX/CFD). Ticks
are validated, de-duplicated and ordered; bars are validated (OHLC relationships,
bucket-aligned open times, no future bars) and gaps are counted, never filled.
`data_status` is measured from the provider timestamp: a connected socket with old
ticks shows `STALE`, a closed market shows `CLOSED`, and the Yahoo fallback is
labelled as itself rather than blended into the same series.

* `GET /api/v1/markets/biquote/status` — connection, market state, data status,
  last tick (and age), last candle, bid/ask/mid/spread, counters
* `GET /api/v1/markets/stream?symbol=XAUUSD&timeframe=1m` — SSE `status` / `tick` /
  `candle` events consumed by the terminal chart

Details: [`docs/engine/BIQUOTE_ADAPTER.md`](docs/engine/BIQUOTE_ADAPTER.md) ·
live run: [`docs/engine/BIQUOTE_LIVE_VALIDATION.md`](docs/engine/BIQUOTE_LIVE_VALIDATION.md).

## News (real headlines, real times)

`app/services/news.py` reads public newsroom feeds — no account, no key — and
tags each headline for the desk:

| Feed | Covers |
|---|---|
| Yahoo Finance headline RSS (`GC=F`, `SI=F`, `CL=F`, `BTC-USD`, `ETH-USD`, `EURUSD=X`, `GBPUSD=X`, `^NDX`) | instrument-specific coverage |
| MarketWatch top stories + market pulse (Dow Jones public feed) | broad market and macro |
| Google News topic searches (`gold price`, `oil prices`, `bitcoin price`, `dollar fed`, `federal reserve`, `US inflation data`, `nasdaq stocks`, `forex euro dollar`) | anything the instrument feeds miss |

Rules:

* **A headline without a parseable publication time is dropped.** Nothing can
  claim to be "now" because we happened to fetch it.
* **Relevance is enforced**: the title or summary must mention a term from its
  topic, so Google News results cannot smuggle in unrelated stories.
* **Deduplicated** by link and by normalised title (the earliest publication
  wins), and capped per topic so one prolific feed cannot bury the others.
* **Publishers and links are kept.** `source` is the newsroom, `url` is the
  article. Google News items credit the original publisher, not Google.
* **No machine translation.** `headline_kh` stays `null` unless a publisher
  supplies Khmer text.
* **Honest failure**: `available: false` when the feeds do not answer (or a
  `stale: true` snapshot from `data/news.json`), never a remembered headline
  presented as new.

Endpoints:

* `GET /api/v1/news?tag=Commodities&limit=40` — headlines with source, link,
  publication time, summary and `counts` per topic
* `GET /api/v1/news-signals` — the public economic calendar (TradingView feed)
  with real names, times, importance, forecast, previous and actual. The desk
  publishes **no directional lean** for a release; the old scripted leans and the
  manual "grade release" hook are gone.
* `GET /api/v1/pulse` — per-symbol trend read recomputed from real 1h closes
  (EMA20/50 + RSI), not a stored opinion
* `POST /api/v1/engines/research/news` — the same feed registered as the engine
  library's `NewsProvider`, tagged by symbol

The seeded demo rows (hand-written headlines, scripted event leans, a stored
bias) are deleted on boot by `_ensure_content()` so an old database cannot serve
them.

## Why this is not just "signals on a timer"

The product rules from the user guide are enforced here, not in the UI copy:

| Rule | Where it lives |
|---|---|
| One card per symbol + timeframe + candle | unique index `uq_card_candle` |
| A PLAN costs no daily signal; only LIVE BUY/SELL does | `services/usage.py` + `services/plans.py` |
| `PLAN → LIVE` requires a successful re-check | `plans.recheck()` state machine |
| Three automatic re-checks per card per day, then the desk stops | `CONFIG.rechecks_per_card_per_day` |
| Reward/Risk below 1:1.35 is refused, with a reason | `engine.analyze()` → `kind=REFUSED` |
| Stops never leave the desk band: 10–15 USD on gold, 10–15 pips on FX/oil, 60–120 points on NAS100, 0.25–0.45% of price on crypto | `engine.stop_band()` + `CONFIG.stop_min_pips` / `stop_max_pips` |
| Three stop-outs on a symbol in 2h pause new plans | `plans.recent_stop_outs()` |
| Entries pause 30 min before / 25 min after a release | `plans.active_news_event()` |
| Only filled **and** closed results count; TP1 alone is not a win | `services/grading.py` |
| A bar touching both stop and target counts as the stop | `grading.grade_signal()` |
| Every deduction commits with the thing it pays for | one session per request, no partial commits |

Re-check outcomes are the three the guide promises: `live`, `still`, and
`quota_exceeded` ("today's automatic re-checks are used up").

### Stops

Every card carries one stop, and its distance is held inside a band rather than
left to whatever ATR says:

| Symbol | Band | In price terms |
|---|---|---|
| XAUUSD | 100–150 pips (pip = 0.1) | 10.00–15.00 USD |
| EURUSD, GBPUSD | 10–15 pips | 0.0010–0.0015 |
| USO | 10–15 pips | 0.10–0.15 |
| NAS100 | 60–120 points | 60–120 index points |
| BTCUSDT, ETHUSDT | 0.25–0.45% of price | ≈118–213 at 47k |

The raw ATR-derived distance is clamped into the band, then TP1/TP2 are rebuilt
from the clamped stop, so the reward:risk the gate checks is the one that ships.
When the clamp bites the card says so (`Stop tightened to the desk cap of 15.00
(150 pips) — raw volatility wanted 31.31`), because a tighter stop is a real
trade-off, not a free improvement. A cached read inside the same candle
recomputes the levels and refreshes the stored card if the engine now disagrees
with them.

## Chart analyzer (image → engine card)

`POST /api/v1/chart-analyzer/analyze` accepts the screenshot itself
(`image_base64` + `image_mime`, ≤ 6 MB, PNG/JPEG/WEBP) and runs two steps:

1. **Read** — `app/engines/llm/vision.py` asks a vision-capable provider
   (`LLM_VISION_PROVIDERS`, default `blaze,xkiro`) for strict JSON: symbol,
   timeframe, last price, support/resistance, trend, bias, patterns, confidence.
   The screen is never stored, and a text-only provider is never sent an image.
2. **Publish** — symbol/timeframe resolve from the reading (the request's values
   are only a fallback) and the **deterministic engine** produces the card, with
   the stop inside the desk band. The vision bias is reported next to the card
   (`image.agrees`) but never overrides it.
3. **Trust checks** — the reading's last price is compared with the live price:
   more than 0.75 % away (0.25 % on FX) marks the screenshot `stale` and its
   levels are *not* used. When support/resistance is close enough to be the real
   invalidation line (0.3–2.5 × ATR), the stop is placed just beyond it and the
   card says so; if the band would override that level, the response says
   `levels_ignored` instead of pretending.

If no vision provider answers, the response says `image.read: false` and the card
is the engine's read of the requested symbol — it never pretends the image was
understood. Every read consumes one analyzer read from the plan.

## Desk assistant (general chat, pinned model)

`POST /api/v1/chat/ask` is a general-purpose assistant locked to Groq
`qwen/qwen3.8-27b` (no client-side model choice). It answers any question like
ChatGPT; the caller's live chart read, latest card, trades and rules are attached
as context so chart/desk questions use the real numbers
(`services/agent.py::answer_with_llm`). Multi-turn memory replays the newest
turns of the `thread_id` (bounded by a character budget so the provider's input
token cap is never hit), so follow-ups keep their context. The deterministic
rules engine is only a fallback when no provider answers, with `fallback_reason`
saying why. The response carries `source: "llm" | "rules"` and the provider, and
the chat screen prints that on each answer.

The assistant can also draw on the chart when asked: a hidden
`[DRAWINGS]{"drawings":[...]}[/DRAWINGS]` block is parsed and stripped from the
visible answer (`extract_drawings`) into structured items — `hline`,
`liq`/`bos`/`choch`/`mss` levels, `fvg`/`ob`/`rect`/`zone` boxes,
`trendline`/`ray`, `fib`, `label`, and long/short `position` setups. They are
returned as `drawings` on `/chat/ask` and rendered as SVG overlays on the
terminal chart; switching symbol/timeframe clears them.

## Alerts

An armed price alert is watched by a background sweep (`services/alerts.py`,
every 15 s) and by `GET /alerts`, so opening the page shows a level the market
has already reached as `fired` instead of waiting for the next tick. A hit is
marked once (`state=fired`, `fired_at`) and, when the account has a verified
Telegram chat and the bot token is set, the message is delivered immediately.

## Telegram delivery

Alerts go out through the Telegram Bot API (`app/services/notify.py`) and need
`SPT_TELEGRAM_BOT_TOKEN`. Linking a chat is verified with `getChat` before it is
stored, and `/telegram/test` only answers `delivered: true` when Telegram
accepted the message — otherwise the failure and its reason are returned. With
no token configured, linking returns `403` and nothing is saved, because a
"delivered" that never happened is worse than an honest refusal.

## Layout

```
app/
  main.py              FastAPI app, CORS, error envelope, startup seed
  models.py            one schema: users, cards, trades, signals, alerts, chat, billing
  schemas.py           pydantic request models (validation lives here)
  core/
    config.py          settings + plan limits + credit costs
    db.py              engine, session factory, init_db
    deps.py            current_user, usage row, rate limiter
    errors.py          ApiError -> {ok:false,error:{code,message,details}}
    security.py        scrypt hashing, opaque session tokens
    timeutil.py        GMT+7 day buckets, candle flooring
  services/
    market.py          deterministic quotes + candles (swap this for a provider)
    engine.py          the card engine: pure, replayable, refuses bad R:R
    plans.py           card lifecycle + gates + signals
    usage.py           quotas and credits, transactional
    grading.py         outcome replay + track record
    backtest.py        rule-based simulator
    agent.py           grounded assistant (LLM-ready context builder)
    seed.py            demo account + 30 days of record
  api/
    auth.py desk.py trading.py content.py account.py meta.py
tests/                 33 tests: engine determinism, lifecycle, grading, billing
```

## Money and safety decisions

* **Passwords**: scrypt (n=2¹⁴) with per-user salt, constant-time compare.
* **Sessions**: 32-byte opaque tokens, stored as SHA-256 only; HttpOnly cookie or
  `Authorization: Bearer`. Logout deletes the row.
* **Soft delete** with a 30-day window, as the guide promises; the anonymous public
  record keeps already-graded trades.
* **Rate limits** on register/login/analyze/chat, process-local (this app is one
  process by design).
* **No order execution anywhere.** There is no broker connection and no order
  ticket — the API ends where the decision begins.

## Determinism

`market.quote(symbol, ms)` is four bounded sine waves seeded per symbol, and
`engine.analyze()` is a pure function of (symbol, timeframe, settings, candle).
That means a card, a grade and a backtest can all be reproduced exactly — the
audit trail is real rather than decorative. Replacing `market.quote` with a live
provider is the only change needed to run against real prices.

## Connecting the Next.js frontend

The frontend already proxies `/api/desk/*` to this API (see `next.config.mjs`),
so the browser calls stay same-origin:

```ts
// frontend/src/lib/desk-api.ts
const res = await fetch("/api/desk/cards/analyze", {
  method: "POST",
  headers: { "content-type": "application/json" },
  body: JSON.stringify({ symbol: "XAUUSD", timeframe: "15m" }),
});
const { data } = await res.json();   // { ok: true, data: { card, cached } }
```

Set `SPT_API_URL` (defaults to `http://127.0.0.1:8000`) if the API runs elsewhere.

## Google sign-in

The `/login` and `/register` screens offer "Continue with Google" next to the
email form. It is the server-side authorization-code flow (`app/api/google.py`,
`app/services/google_oauth.py`), so the client secret never reaches the browser
and no Google JavaScript SDK is loaded.

It stays dark until credentials exist. To turn it on:

1. In the [Google Cloud console](https://console.cloud.google.com/apis/credentials),
   create an **OAuth client ID → Web application**.
2. Add the authorized redirect URI exactly as the app will send it. It is the
   **web app origin**, not the API port, because the flow runs through the Next
   proxy and the OAuth state cookie belongs to that origin:
   `http://localhost:3100/api/desk/auth/google/callback` for local work, or
   `https://<your-site>/api/desk/auth/google/callback` in production.
3. Put the pair in `backend/.env` and restart the API. Fastest way — the helper
   prompts for both values (the secret is hidden), rewrites only those two keys
   and prints the redirect URI to register:

   ```
   .venv/Scripts/python.exe scripts/set_google_oauth.py
   ```

   Or edit `backend/.env` by hand:

   ```
   SPT_GOOGLE_CLIENT_ID=....apps.googleusercontent.com
   SPT_GOOGLE_CLIENT_SECRET=...
   SPT_GOOGLE_REDIRECT_URI=http://localhost:3100/api/desk/auth/google/callback
   SPT_FRONTEND_URL=http://localhost:3100
   ```

   Leave `SPT_GOOGLE_REDIRECT_URI` empty to derive it from `SPT_FRONTEND_URL`.
   Open the site at the same host the URI names (`localhost`, not `127.0.0.1`).

How the flow works, and why it is shaped this way:

* `GET /auth/google/start` mints a random `state`, keeps it (with the `next`
  path and the browser origin) in an HttpOnly cookie on the whole site, and
  redirects to Google. The cookie cannot be scoped to the API route: the browser
  only ever sees the proxied `/api/desk/auth/google/*` path, so a narrower scope
  would never be sent back and every sign-in would fail with "the sign-in link
  expired".
* `GET /auth/google/callback` checks `state`, exchanges the code for an
  `id_token` over TLS, verifies `aud`/`iss`/`email_verified`, then links or
  creates the account and redirects to `SPT_FRONTEND_URL/login?handoff=…`.
* `POST /auth/google/exchange` swaps that single-use ticket (2 minutes, burned
  on first use) for a normal HttpOnly session cookie on the web origin. The API
  and the website can therefore live on different hosts without sharing cookie
  scope.
* An account created through Google stores `google-oauth$no-password-set` in
  `password_hash`, a value `verify_password` always rejects — so it can never be
  signed into with a password, only through Google.
* An existing email/password account with the same verified address is linked
  rather than duplicated.

Endpoints: `GET /auth/google/status`, `GET /auth/google/start`,
`GET /auth/google/callback`, `POST /auth/google/exchange`.

## SABAY Analytics engine library

A deterministic market-intelligence layer under `app/engines/`, exposed at
`/api/v1/engines/*`. 14 engines, 70 centrally configured parameters, 197 tests.

- Engine docs: `docs/engine/` (architecture, catalog, parameters, conventions,
  detection rules, output contracts, API, LLM tools, learning, testing, progress,
  limitations).
- Full verification: `.venv/Scripts/python.exe scripts/final_verification.py`
- Quality gates: `ruff check app/engines app/api/engines.py tests/engines` and
  `mypy app/engines app/api/engines.py`.

Key boundaries: engines never place orders, never fabricate market data, and
never let an LLM bypass `PublishGate`. External research providers (news,
calendar, macro) return `unavailable_data` until credentials are configured.

## LLM analyst panel (live)

`app/engines/llm/providers.py` wires OpenAI-compatible providers from `backend/.env`
(gitignored) into the multi-agent orchestrator. Failover order: Cloudflare Workers AI,
xKiro free models, NVIDIA NIM, BlazeAPI, Groq.

```bash
.venv/Scripts/python.exe scripts/llm_check.py        # live provider reachability
.venv/Scripts/python.exe scripts/live_analysis.py    # one real 11-agent panel run
.venv/Scripts/python.exe scripts/live_api_check.py   # same, through HTTP on :8000
```

Endpoints: `GET /api/v1/engines/llm/providers`, `GET /api/v1/engines/llm/health?probe=true`.
Keys are never exposed by an endpoint, log or error message. Every proposal still has
to pass `PublishGate` (schema + evidence + R:R + sizing) before it is accepted.
