# SovannaPhumTrade — Homepage + Zoqira-style Desk

A standalone Next 16 app with two surfaces:

1. **`/`** — the marketing homepage recovered from the original repo (git `HEAD`).
2. **11 desk modules** replicating the Zoqira user guide: cards, plans, re-checks, quotas,
   news signals, chart analyzer, alerts, backtest and billing.

   Removed at the product owner's request: best setup, indicators, market analysis,
   AI chat, track record, promo and telegram (routes deleted, sidebar trimmed, the
   backend endpoints are kept because other screens still read them).

Every page is backed by the FastAPI desk in `../backend`. There is no mock data module:
cards, signals, trades, news, record, quotas and billing all come from the API, and a page
with no data shows an empty state or an error with a retry instead of inventing rows.

```bash
npm install
npm run dev     # http://localhost:3100
npm run build   # production bundle in .next/
npm run serve   # build, then start the production server (recommended)
```

> **Why pages sometimes rendered with no CSS at all.** `next dev` and
> `next build` both used to write hashed chunk files into the same `.next/`
> directory. Starting a dev server (or a second build) while `next start` was
> serving the site replaced those chunks underneath the running server: the
> HTML still pointed at the old names, the requests 404'd, and every page came
> back as unstyled text with blue links until the process was restarted.
>
> That is now impossible — `next.config.mjs` sets `distDir` per mode, so dev
> writes `.next-dev/` and production keeps `.next/`. You can run both at once.
> Still restart `next start` after a fresh `next build`, or just use the
> `npm run serve` script, which builds and then starts in the right order.
>
> If another process (an editor task, a second agent, a CI preview) runs
> `next build` in this folder while a server is live, that server goes stale the
> same way. Build and serve from a private dist dir instead:
>
> ```bash
> SPT_DIST_DIR=.next-prod npm run build
> SPT_DIST_DIR=.next-prod npx next start -p 3100
> ```

## Desk routes

| Route | Module | What it does |
|---|---|---|
| `/dashboard` | Overview | signals left, win rate, live signals, credits, latest card, desk feed, newswire |
| `/terminal` | Terminal | symbol/timeframe + scan settings → Analyze → card → Details (Indicators / Smart-money / Structure); re-check simulation; "same analysis as a moment ago" state |
| `/signals` | Signals | desk feed with filters, conviction, cautions, outcomes incl. "not filled" |
| `/chart-analyzer` | Chart Analyzer | screenshot upload → Check/Engine A/Engine B/Verdict → aligned card, lot sizing, follow-ups |
| `/news-signals` | News Signals (Beta) | −10 min lean → print → Confirmed / Cancelled / No confirmation / New plan |
| `/news` | News | Khmer/English newswire toggle |
| `/alerts` | Alerts | list + arm/delete, caps per plan, watchlist |
| `/backtest` | Backtest | rule-set runner, metrics, per-symbol table, limits |
| `/subscription` | Subscription | 4 plans, monthly/yearly, KHQR sample, comparison table |
| `/settings` | Settings | profile, 4 notification switches, security, export, delete |

## Data flow

- `src/lib/desk-api.ts` — typed client for every endpoint the UI uses (`/api/desk/*`).
- `src/lib/use-api.ts` — `useApi(loader, deps, { pollMs })`, one loading/error/data state per screen.
- `src/components/app/async.tsx` — `<Async>` renders loading, error with retry, sign-in prompt and
  empty states; `<ActionError>` shows write failures (including `quota_exceeded` with the upgrade hint).
- `src/lib/desk-constants.ts` — display metadata only (symbol labels, digit counts, timeframes,
  playbooks). No prices, no cards, no history.
- `src/lib/market.ts` — live quotes for the header and tiles; when the feed is down the UI prints
  `—` and says the feed is down rather than showing a fabricated number.
- Chart candles come from `/api/desk/markets/candles`; if the feed does not answer the plot stays
  empty with "feed unavailable" instead of drawing a local tape.
- **Live gold**: `XAUUSD` is streamed from Biquote (SignalR → our backend → SSE). The chart applies
  ticks to the forming bar and confirmed closes to the series, patches only the bars that changed,
  and never re-fits the viewport on a tick. Provider, connection, market state, data status, last
  tick age and bid/ask/spread are shown next to the chart. Files: `src/lib/use-live-feed.ts`,
  `src/app/api/desk/markets/stream/route.ts` (streaming proxy — the rewrite path buffers gzipped
  SSE), `src/components/app/feed-status.tsx`.
- Indicator values (RSI, MACD, EMA, ATR) are computed server-side from the same bars and returned
  by `/api/desk/indicators`; pivot markers and their hit rate come from real swing points.
- `/news` and `/news-signals` read live feeds only: public newsroom RSS (publisher, article link,
  own publication time) and the public economic calendar. There is no embedded copy of headlines, no
  scripted event "lean" and no manual release grading — when a feed is down the page says so.

Rule semantics (PLAN costs no daily signal, re-press inside a candle returns the cached card,
limits reset 00:00 GMT+7, only filled+closed results count, TP1 alone is not a win, break-even at
R:R 1:1.35 ≈ 43%) are enforced by the backend, not by the UI.

## Design

Reuses the recovered marketing design system: `ink-*` / `gold-*` / `bull-*` / `bear-*` tokens,
instrument serif-free Sora display, Instrument Sans body, JetBrains Mono for numbers.

Screenshots live in `shots/` (dashboard, terminal, indicators, subscription).

## Backend (Python + FastAPI)

The desk runs against a real API in `../backend`: FastAPI + SQLAlchemy + SQLite,
52 paths / 56 operations, 33 tests. It owns the rules the UI only describes —
card lifecycle, re-check budget, quotas, grading and billing.

```bash
cd ../backend
./run.ps1            # or: .venv/Scripts/python.exe -m uvicorn app.main:app --port 8000
```

Next proxies the API so the browser stays same-origin (`SPT_API_URL` overrides):

```
/api/desk/*  →  http://127.0.0.1:8000/api/v1/*
```

* Sign in at **/login** — demo account: `demo@desk.local` / `demo1234` (VIP).
* The sidebar plan card, signal counter and credit counter read `/api/desk/me`. Without a
  session they show `—`; when the API is unreachable the header says `api offline`.
* **Terminal → Analyze** calls `/api/desk/cards/analyze`; signed out it falls back to the
  public `/api/desk/markets/read`, which is computed from the same real bars.
* **Terminal → Advanced → Playbook** is the engine registry, fetched from `/api/desk/strategies`:
  all 22 strategies, grouped by category. The chosen id is sent to
  `/markets/analysis?playbook=…`, the backend runs *that* engine over the same bars, and the
  reasoning panel shows its own status, bias and evidence. `Auto (AI picks best)` sends no id
  and the desk read stands alone. Verify: `node scripts/verify-playbook.mjs` (8 checks).
* `src/lib/desk-api.ts` is the typed client for every endpoint used above.

### What the backend enforces (not copy)

| Rule | Endpoint behaviour |
|---|---|
| PLAN costs no daily signal | `POST /cards/analyze` returns `usage.signals.used` unchanged |
| 3 re-checks per card per day, then stop | 4th call → `402 quota_exceeded` |
| Only LIVE cards become trades | `POST /trades` with an ARMED card → `409` |
| Stops on the losing side only | `POST /trades` with stop above a BUY entry → `400` |
| R:R floor 1:1.35 | card returns `kind: REFUSED` + `refusal_reason` |
| 3 stop-outs in 2h pause a symbol | analyze returns `REFUSED cooldown:…` |
| News blackout −30/+25 min | analyze returns `REFUSED news_blackout:…` (VIP+ keeps a pre-news read) |
| Track record honesty | unfilled entries are listed, never counted; a bar hitting stop and target is a stop |
| **Plan signals / day** (free 3, plus 10, pro 25, premium ∞) | `GET /markets/analysis` spends one only for a tradeable verdict; the same closed bar twice is free; at zero → `402 quota_exceeded` (`reason: signal_limit`) |
| **Plan AI credits / day** (25 / 150 / 1 000 / ∞) | every model call is charged before it runs (agent scan 25, panel 60, desk read 15, best-setup 20, news 12, event 8, zone narration 10, analyzer 40, chat 10/30); at zero → `402` |
| **Plan analyzer reads / day** | `pro` 3, `premium` unlimited, `free`/`plus` locked by `require_feature` |
| **Plan alerts** | `POST /alerts` past the plan cap → `402 quota_exceeded` |

Full table, including where each charge is made and how it was verified:
`docs/upgrade/PLAN-LIMITS.md`.

## Chart

`/terminal` renders a TradingView **Lightweight Charts v5** candlestick chart
(`src/components/app/candles-chart.tsx`, wrapped by `desk-chart.tsx`):

- the library is imported inside `useEffect`, so it never runs during SSR and no
  extra chunk is requested (plain `import` would break prerender; `next/dynamic`
  added a round-trip that left the panel stuck on "loading");
- candles come from `GET /api/v1/indicators` (public, no account needed) and fall
  back to a deterministic local tape when the API is down, with a badge saying which;
- the card's entry / stop / TP1 / TP2 are drawn as price lines, so the chart and
  the card can never disagree; refresh is manual or every 20s.

Verify it headlessly (no screenshots needed):

```bash
node scripts/verify-terminal.mjs         # canvases + painted pixels + card + badge
node scripts/shot.mjs <url> <out.png>    # CDP screenshot with a real wait
```

## Theme architecture (dark + light)

Both themes are first-class. Nothing branches on the theme inside a component:
components read semantic tokens, and the tokens swap under
`html[data-theme="light"]`.

Dark is the **Amber Dark** palette: zinc ground `#09090b`, card
`#101013`, raised `#17171b`, accent surface `#1c1c21`, ink `#fafafa` / `#d4d4d8`
/ `#a1a1aa` / `#71717a`, hairlines at white 8 / 14 / 22 %, and the amber accent
`#e3af35` with `#c2820a` dim. Its ring colour became our accent; the greys stayed
surfaces. Light stays the warm paper theme it always was.

| Layer | File | What it owns |
|---|---|---|
| Tokens | `src/styles/theme.css` | Surface ramp, text ramp, hairlines, accents, market semantics, chart colours, motion. Also the **overlay ramp** (`--overlay-rgb`, `--overlay-1..3`), the inverted-fill pair (`--ink-solid` / `--ink-solid-on`) and chrome tokens (`--chrome-bg`, `--lattice`, `--ground-bloom-*`). |
| Chrome | `src/styles/deck.css`, `globals.css` | The desk frame, panels, chips, tape, charts. These read the tokens above — a literal hex in here is a bug. |
| Legacy bridge | `src/styles/theme-light.generated.css` | Generated by `npm run gen:light`. Scoped `[data-theme="light"]` overrides for components still on literal palettes. Never edits dark. |
| Switch | `src/components/theme/theme-toggle.tsx` | Two-state button, mounted in the marketing header and the desk topbar. Writes `data-theme` + `localStorage["sabay-theme"]`; `THEME_SCRIPT` applies the stored value before first paint, so there is no flash. Falls back to `prefers-color-scheme` until the visitor chooses. |
| Canvas | `src/lib/chart-theme.ts` | `lightweight-charts` parses colours itself and cannot read `var(--token)`, so it is handed resolved values and re-applied through a `data-theme` MutationObserver. |

### Rules for new UI

1. Use `var(--text-N)`, `var(--surface-N)`, `var(--line-N)`, `var(--accent)`,
   `var(--bull)`, `var(--bear)`, `var(--warn)`, `var(--info)` — not `#0a0b0a`,
   `text-white` or `text-ink-300`.
2. An inverted pill is `bg-[var(--ink-solid)] text-[var(--ink-solid-on)]`, never
   `bg-white text-black`.
3. A tint over a surface is `rgba(var(--overlay-rgb), α)` so it flips from
   light-over-dark to ink-over-paper.
4. Charts (canvas or SVG drawn in JS) get colours from `chartTheme()`.
5. Changed a literal class anyway? Run `npm run gen:light` and commit the
   regenerated bridge. The auth screens are a deliberate paper island in both
   themes; the generator emits identity rules for them under `.auth-paper`.

### Verifying a theme change

```bash
npm run typecheck && npm run build
# contrast audit of every route in both themes (script lives in .audit/)
bash .audit/run.sh "/" "/dashboard" "/terminal" "/signals" "/pricing" "/login"
```

The audit resolves each node's real painted background (canvas, so `oklab()`
and `color-mix()` are handled), skips gradient-backed cards it cannot measure,
and lists every visible text node below 2.2:1. Current state: **0 findings on
every route, in both themes.**

### Desk chrome (rail + topbar)

The rail and topbar follow a standard dashboard-sidebar layout, on our tokens:

| Piece | Behaviour |
|---|---|
| Brand block | `public/brand/sabay-lockup-768.png` at 132 × 108. Static: it is an `<img>`, not a button, so it opens no menu and navigates nowhere. |
| Groups | Uppercase 11 px headings (`Trade`, `Read the market`, `Account`, + `Staff` for admins), 6 px rows at 13 px. |
| Research | Collapsible parent; opens itself when one of its children is the current route. `Chart analyzer`, `News signals` and `News` are label-only — no glyphs. |
| Count pill | The Signals row carries the remaining daily signals, and only when it is under 100: six figures of VIP headroom is noise, not a count. |
| Collapse | Desktop only, persisted in `localStorage["sabay-rail"]`; a phone gets a drawer instead. |
| Search | There is **no search row in the rail**. The command palette opens from the top-bar field or `⌘K` / `Ctrl-K`. |
| Focus | No focus outline anywhere. Fields lift their border, rail rows take a background tint, the palette moves its own cursor. |

## Deleting trades

`DELETE /trades/{id}` and `DELETE /trades` remove rows from the caller's **own
book**. They never touch signals: the public track record is built from graded
signals, so clearing a fat-fingered ticket cannot flatter it. Ownership is checked
(the route answers 404 for someone else's id, not 403 — a trade id should not
confirm that a record exists), and a repeat delete is a 404 rather than a silent
success. The UI asks twice: `Delete` → `Sure?`, and `Clear book` → `Delete all N`.

## Self-learning memory

`app/engines/llm/memory.py` is the only path by which the desk learns from itself.
It counts closed, non-seeded reads, upserts a few labelled lessons with their
sample size, and hands the same block to the desk read (`ai_read`) and the
six-agent final decision. Rules that must not be broken when touching it:

* every statement carries `n=`; `validated` needs **8** samples;
* `source = "seed"` rows are counted for display and **never taught**;
* no closed reads ⇒ `prompt_block()` returns `None`, never an empty promise;
* deriving is an upsert on `dedupe_key`, so a sweep updates numbers, not rows.

Endpoint: `GET /engines/learning/memory?symbol=&timeframe=&refresh=`.

The terminal shows the same numbers the model is given, in the LLM dock footer.

## Sign out

`src/lib/sign-out.ts` is the only path: `deskApi.logout()` → `clearPlanCache()` →
full navigation to `/login?signed_out=1`. It is wired to the account menu in the
app top bar, the rail/drawer, `/settings` → Security, and the marketing header.
Signing out must end the session **on the server** (the API deletes the row and
clears the HttpOnly cookie) — hiding the avatar is not signing out.

## Accessibility baseline

Measured per route with `.audit/a11y.js` (structure, names, labels, heading
order, target size, duplicate ids, focusable-inside-`aria-hidden`, decorative svg).

| Check | State |
|---|---|
| Accessible name on every link / button | clean, all routes |
| Label on every input / select / textarea | clean (the chart-analyzer file picker now carries `aria-label`) |
| Heading outline | one `h1` per page, no level jumps (the pricing plan names are `h2`, not `h3`) |
| Duplicate ids | none |
| Controls under the 24 px target floor | only inline text links, which WCAG 2.5.8 exempts; action buttons and filter chips were raised to `min-h-6` |
| Focus ring | one ring for the product: `2px solid var(--accent)` + 3px offset, unlayered so Tailwind's `outline-none` cannot suppress it, and theme-aware so it clears 3:1 on both grounds |

Known limits of the harness: headless Chrome here does not move focus on
synthetic `Tab`, so the ring was verified from the CSSOM (rule present, unlayered,
themed) rather than by walking the tab order. Colour-only meaning is still carried
in text for signals (`BUY` / `SELL` / `no setup`), so it does not rely on hue.

## Scroll motion on the landing page

Three systems, all CSS-first, all disabled under `prefers-reduced-motion`:

| System | Where | How |
|---|---|---|
| `[data-reveal]` | any block | Scroll-driven `view()` fade/rise, `--reveal-delay` per item |
| `[data-slide="up\|left\|right"]` | capability strip, feature cards, steps, plans, markets, limits | Same timeline, but directional and staggered by `--slide-i` |
| `#showcase` | "Three surfaces, one decision" | Tall section + sticky frame; `ScrollDepth` writes `--p` every frame, each panel derives its own `--t` from it and fans out of 3D depth |

The showcase is one property write per frame: `ScrollDepth` sets `--p` on the
section, custom properties inherit, and each panel's `transform` is a `calc()` of
`--t` — so the browser interpolates and composites it without layout. The centre
panel lands first (p 0.33 → 0.53), the flanks follow (0.42 → 0.58 / 0.46 → 0.61)
and settle side by side with ~10px gaps inside the stage, clear of the copy column
and of the viewport edges at 1440. The numbers are tuned so the reveal finishes
inside the pinned window (p 0.32 → 0.68 for a 210vh section) instead of half-way
through it.

Below 1200px the stage collapses: panels stack, transforms are dropped, the
section stops being tall, and the rail is hidden — a phone gets the content, not a
3D effect it cannot afford.

`html`/body keep `overflow-x: clip`; the marquee and the ±34px slide entrances
must not create a sideways scroll area. Verify with `.audit/overflow.js`, which
scrolls the page 200px to the right and asserts `scrollX` stays 0. (Do **not** add
`overflow-x: clip` to `<html>`: in Chrome that stops `position: sticky` working
and silently kills the pinned showcase.)

### Audit commands

Four checks, each exiting non-zero on failure, so they can gate a release:

```bash
npm run audit:contrast    # every route, both themes, text under 2.2:1
npm run audit:a11y        # names, labels, heading order, ids, aria-hidden
npm run audit:overflow    # can the page be scrolled sideways at 3 widths
npm run audit:focus       # walks the real tab order, every stop must paint a ring
```

Each script takes `<base-url> <session> <route…>`, so the same checks run against
dev (`:3100`) or a preview. Two implementation notes that cost real debugging:

- **Contrast** resolves colours through a canvas. Parsing `getComputedStyle`
  strings with a regex reads `oklab(...)` / `color-mix(...)` as garbage and
  reports false failures; painting the colour over black and over white recovers
  the real sRGB value and alpha. Gradient-backed cards cannot be measured this
  way, so they are skipped and counted separately (`skipped N` in the output).
- **Focus** only works after a click inside the document: without page focus,
  synthetic `Tab` leaves `activeElement` on `<body>` and every stop looks
  unringed. `tabwalk.sh` clicks a known control first, then walks the order.

Current state on the production build: contrast 0 across 24 route/theme pairs,
a11y 0 non-exempt findings on 16 routes, overflow pass at 1440/1024/390, focus
`0 without ring` on `/terminal`, `/dashboard`, `/settings`.
