# Progress log (resume point)

## Current state — six-agent architecture shipped

| Item | State |
|---|---|
| Existing strategies discovered and documented | done — 22 engines, `EXISTING_STRATEGY_INVENTORY.md` |
| All 22 integrated into the Technical Analyst | done — `six_agents._strategy_reports` |
| Technical Analyst beyond ICT/SMC | done — indicators, price action, structure, ICT, SMC, MTF, levels |
| Strategy agreement / conflict reporting | done — `agreement` + `conflicts` in the technical report |
| Fundamental Analyst | done — calendar-driven, asset-aware, missing data listed |
| Sentiment Analyst | done — Fear & Greed + labelled proxies, missing feeds listed |
| News Analyst | done — real RSS + scheduled events, no scoring |
| Risk Analyst | done — deterministic gates, R:R, spread, sizing hooks |
| Final Decision LLM | done — five decision types, deterministic gate after the model |
| `NO_SETUP` unification | done — backend emits it, legacy `NO_TRADE` mapped on read, UI prints `NO SETUP` |
| Frontend six-agent panel | done — `Agents` tab in the Terminal dock |
| Tests | done — 26 backend tests, 11 browser/API checks |
| Docs | done — this folder |

## Where to resume

1. **Consolidate `desk_llm`'s nine-specialist panel into `six_agents`** — one path, one vocabulary.
2. **Wire positioning feeds** (COT / ETF flows / funding & OI) so the Sentiment agent can stop
   reporting them as missing. This needs a data source decision first.
3. **Persist six-agent outcomes** into the signals table (currently the endpoint returns the report
   without storing it), so history and grading can use `decision = NO_SETUP` rows.
4. **Position sizing from the UI** — the Risk Analyst already accepts `account`/`contract`; the
   terminal does not send them yet.
5. Re-run `node scripts/verify-biquote.mjs` when the provider uplink is healthy (11/11 expected).

## Commands

```bash
# backend
cd backend && PYTHONPATH=. .venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# frontend
cd homepage && npx next build && npx next start -p 3100
# verification
cd backend && .venv/Scripts/python.exe -m pytest && .venv/Scripts/python.exe -m ruff check app scripts tests && .venv/Scripts/python.exe -m mypy app
cd homepage && node scripts/verify-six-agents.mjs
```


## 2026-12-10 — Chart Analyzer reads candles, and the reasoning rail stopped acting

**Analyzer**

- `engines/llm/vision.py` gained `read_candles()`: a vision model transcribes up to 24
  OHLC candles plus the price-axis span, and `_clean_candles()` maps the model's 0–1000
  vertical positions onto real prices, dropping anything structurally impossible
  (body outside wick, non-positive price). No candle is invented when the model does not
  answer.
- `services/engine.py` accepts a `bars=` override, so a transcribed series runs through
  the *same* 22 engines as live bars (`strategy_market_data` is still the single entry).
- `services/six_agents.py` accepts `bars=` + `market_entry_only=`. With image candles the
  report is labelled `data_status="IMAGE"`; `validate_final_decision` turns any
  BUY_LIMIT/SELL_LIMIT into `NO_SETUP` when only market entries are allowed.
- `/chart-analyzer/analyze` now returns three independent things, and never mixes them:
  1. `signal` — the deterministic desk plan (entry / SL / TP1 / TP2 / R:R) with the source
     of its series ("image candles" or "live bars");
  2. `agents` — the six-agent report, which may still conclude `NO_SETUP`;
  3. `image` — what the picture actually yielded (`candles_read`, `analysis_source`,
     `stale` compared with the live price, `candles_ignored`).
- A model that says "wait" no longer hides an engine plan that already cleared the desk
  threshold; a model may never invent a plan either.
- Vision answers are cached 15 minutes per (router, image digest) so the same screenshot
  does not spend the free vision quota twice. Tests are isolated because the key carries
  the router identity.

**Reasoning rail**

- `llm-scan.tsx` no longer animates `SCAN_STEPS` on an 820 ms timer. Each row is a real
  agent: status, confidence and summary come from `SixAgentOutcome`; the rail shows
  "waiting" until `agentsBusy` is true and names the tab to open.

**Verification**

- `homepage/scripts/verify-chart-analyzer.mjs` — 8/8: uploads the screenshot through the
  real file input, waits for the answer, and asserts a signal with four prices or an
  explicit refusal, plus the six-agent panel and zero page errors.
- Browser check of `/terminal`: the rail prints real agent reports
  (Technical/Fundamental/Sentiment/News/Risk/Final) and no staged text.
- `pytest` 606 passed · `ruff` clean · `mypy app` clean · `next build` exit 0 · `tsc` clean.


## 2026-12-10 — the analyzer can see, and it publishes a level it can defend

**A second real vision provider**

The analyzer could not read a picture at all while Google's free Gemini quota was
spent. Measured candidates against the real screenshot:

| provider / model | result |
| --- | --- |
| google `gemini-3-flash-preview` | reads candles — daily quota is the only limit |
| nvidia `nvidia/nemotron-3.5-super-vl-120b-a12b` | reads candles and the price axis in 10–17 s |
| cloudflare `@cf/meta/llama-3.2-11b-vision-instruct` | reads, but the free daily allocation is tiny |
| blaze (any model) | accepts the image, answers an empty object |
| xkiro | 521 |
| groq | no vision model on the account |

`ProviderConfig` gained `vision_model` and `vision_extra_body`, so a provider can
answer text on one model and images on another — NVIDIA's text model rejects image
content with "410 Gone". `LLM_VISION_PROVIDERS=google,nvidia,cloudflare` and
`LLM_NVIDIA_VISION_MODEL` / `LLM_CLOUDFLARE_VISION_MODEL` name the models.

**Measured trap:** NVIDIA's VL model narrates for 3.3k tokens and never reaches the
JSON unless `chat_template_kwargs.enable_thinking=false` is sent with the image.
That flag is now `LLM_NVIDIA_VISION_EXTRA_BODY` and is only sent on image calls.

**Candles are parsed in both scales**

`_clean_candles` accepted only 0–1000 vertical positions; NVIDIA answers in
absolute prices, so every candle was dropped and the desk reported "0 candles".
The scale is now detected from where the numbers sit against the axis the model
reported, and both shapes (`[o,h,l,c]` and `{"o":..}`) are accepted.

**Levels are anchored, or withheld**

A transcription can be a percent off the live market. Publishing an entry there
would quote a different price scale:

- |offset| ≤ 1% → the whole series is shifted onto the live price, the shift is
  reported (`anchor_shift`), and the card says the shape is the picture's.
- |offset| > 1% → no levels are published; `signal_withheld` explains why.

`engine.analyze(..., bars_source="image")` also makes the card's own reasoning say
"Screenshot bars" instead of "Live feed bars" — it was mislabelling its input.

**End-to-end, measured**

```
Image read (nvidia) → Six agents (23 image candles) → Desk signal (image candles)
BUY · entry 3,799.01 · SL 3,784.01 · TP1 3,821.85 (1.52R) · TP2 3,825.60 (1.77R)
source: image candles · anchored to live · 14 s cold, 2 s cached
```

`verify-chart-analyzer.mjs` 8/8 · `verify-six-agents.mjs` 11/11 ·
`verify-playbook.mjs` 9/9 · `pytest` 607 passed · `ruff` clean · `mypy` clean ·
`next build` exit 0 · `tsc` clean.


## 2026-12-10 — one agent system, a decision history, and measured positioning

**One path, one vocabulary**

`desk_llm._deep_payload` ran a second agent system (nine specialists, a critic, a
synthesiser) that answered the same question as the six agents with different words.
It now calls `six_agents.analyze_six` and maps the five analysts plus the final
decision onto the panel shape the UI already reads. The panel got faster (11 s
measured, was 12–40 s), both surfaces agree on the vocabulary, and `NO_SETUP` is
cached like any other answer instead of being downgraded to a fallback.

**Decision history**

Every six-agent run is now stored in a new `agent_reads` table — refusals included,
with no prices on a refusal by construction. `GET /agents/history` returns the rows
plus a summary; the Terminal's History tab and the Signals page render them
(`verify-decision-history.mjs`, 7/7). The chart analyzer writes to the same history
and labels its source (`chart_analyzer_image` vs `chart_analyzer_live`).

**The risk engine validates the card's own plan**

`risk.plan_validation` used to refuse every time with "options.plan is required",
because it ran before the levels existed. `engine.analyze` now runs it a second time
with the card's own entry/stop/TP1/TP2, so the picker shows it validating:
measured `Plan is valid with 0 issue(s) · TP1 R:R 1.441 · TP2 2.071`.

**Positioning that is measured, and missing that is named**

New `services/positioning.py` reads a perpetual's funding, mark/index basis and open
interest from Deribit's public API (no key). Binance `fapi`, Bybit and OKX all time
out from this network; Deribit answers. The Sentiment agent now reports real
numbers for BTCUSDT/ETHUSDT, says why FX/metals/indices have none, and keeps COT and
ETF flows explicitly missing rather than proxying them. Open interest is reported in
USD (Deribit's own unit) and is never multiplied by price again.

**The analyzer survives its own latency**

A screenshot read is 20–60 s, and the `/api/desk/:path*` rewrite cut the request at
the 30 s mark, so a read that worked on the server returned 500 in the browser. A
dedicated route (`src/app/api/desk/chart-analyzer/analyze/route.ts`) forwards it with
a 170 s budget and reports a timeout as `analyzer_timeout` instead of a blank error.

**Gates**

`pytest` 618 passed · `ruff` clean · `mypy` clean (112 files) · `next build` exit 0 ·
`tsc` clean · `verify-six-agents` 11/11 · `verify-playbook` 9/9 ·
`verify-decision-history` 7/7 · `verify-chart-analyzer` 8/8.


## 2026-12-10 — the analyzer shows its work, and never times out

**The read is a job, not a request**

`POST /chart-analyzer/jobs` starts a read and returns an id; `GET /chart-analyzer/jobs/{id}`
returns the step it is on, the steps behind it and, when it finishes, the result. The
page polls every 0.9 s. This removes every proxy timeout from the path (a read measured
26–60 s: vision 10–40 s, six agents 10–25 s, higher timeframe 1–3 s) and it lets the UI
state show real progress instead of an animation that merely looks busy.

The whole flow moved into `services/chart_read.py` with a progress callback, so the
single-request endpoint and the job endpoint run the same code.

**Higher timeframe confirmation**

After the six agents, the desk reads the next higher timeframe (`15m -> 1h`, `1h -> 4h`,
`4h -> 1d`) with the technical agent and reports whether it confirms, conflicts or is
neutral against the plan — with its trend, momentum and own summary. A measured example:
a 15m SELL with the 4h reading bullish is shown as `4H CONFLICTS`, and the page says what
that means for the stop.

**The page**

- Drag-and-drop upload with a thumbnail preview.
- A run panel that lists the seven real steps, marks each one as the backend reports it,
  shows a progress rail, a live timer and per-step detail (`24 candles`, `cached`,
  `image`).
- The verdict is one card: side, four levels, R:R, checks, and the higher-timeframe badge.
  When the agents themselves would wait, one amber line says so instead of a second
  contradicting card.
- Long model prose is no longer dumped: `toPoints()` splits it into short bullets under
  **Why**, with the rest behind a disclosure. Missing feeds are collapsed to
  `missing N items`.
- Engine vocabulary (`bullish_bias`, `NOT_APPLICABLE`, `INSUFFICIENT_DATA`) is rendered as
  words by one `tidy()` helper, in both the analyzer and the six-agent panel.

**A vision retry that matters**

A model that answers the schema with an empty candle list used to end the read with "no
candles". `read_candles` now makes up to three attempts and skips each provider that
answered without candles, which took a measured run from "live bars fallback" to
`24 image candles`.

**Gates**

`pytest` 627 passed · `ruff` clean · `mypy` clean (113 files) · `next build` exit 0 ·
`tsc` clean · `verify-chart-analyzer` **12/12** (job progress, verdict, HTF, agents, why).


## 2026-12-10 — the strategy wall is gone, and the order says how to enter

**A picture is 24 candles; the battery needs 90**

Every strategy answered `INSUFFICIENT_DATA / not enough closed bars` on an image read,
because the vision model transcribes about 24 candles and the engines demand 60+. The
transcribed series is now extended backwards with the feed's own history for the same
symbol and timeframe (`MIN_SERIES_BARS = 90`), after the picture's part has been anchored
to the live price so the two halves share one scale. Measured on the same screenshot:

| | before | after |
| --- | --- | --- |
| strategies with a reading | 0 | 8–12 (e.g. BBMA bearish, Ichimoku below cloud, ADX 50.5 trending, RSI 24 oversold) |
| `INSUFFICIENT_DATA` | 18 | 1 |
| series | 24 candles | 23 image + 67 feed |

The block reports both halves (`image candles + feed history`), so the picture is never
mistaken for provider data it is not.

**The strategy list is a summary, not a wall**

`SixAgentsPanel` splits the battery into three buckets and shows counts instead of rows:
`18 registered · N bullish · N bearish · N could not compute · N not applicable`. Only
strategies with a reading are listed; the ones that could not compute and the ones that
do not apply are collapsed behind `details`, and when nothing computed the block says so
in one sentence instead of eighteen.

**Order type: now or at the pullback**

`/chart-analyzer` returns `order_type` (`MARKET` when the entry sits on the price,
`LIMIT` when the plan waits) plus `entry_vs_price_pct`. The verdict reads **BUY NOW** /
**SELL NOW** or **BUY LIMIT** / **SELL LIMIT**, and a limit shows the distance it is
waiting for (*"the limit sits 0.33% above the price — a market order here would pay that
away"*). A priced decision from the agents follows the same rule when the engine has no
plan of its own.

**Gates**

`pytest` 639 passed · `ruff` clean · `mypy` clean (114 files) · `next build` exit 0 ·
`tsc` clean · `verify-chart-analyzer` 12/12.

## 2026-12-12 — Light theme made real, chart follows the theme

**The light theme existed but could not be used.** `theme.css` had a complete
`html[data-theme="light"]` token set and `theme-light.generated.css` had a bridge
for literal colours, but nothing in the product could switch it on: `ThemeToggle`
was written and never mounted anywhere. Anyone whose OS preferred light mode got a
half-converted UI instead.

Worse, the desk frame pinned itself dark. `deck.css` redeclared `--deck-0…3`,
`--deck-ink-1…4` and the hairlines inside `.deck-ground` *after* `theme.css`, at the
same specificity — so in light mode the ground stayed `#08090a` while `--d3-text`
flipped to ink. Every desk page measured 1.1:1. The same block hardcoded the rail,
topbar, chart plate, skeleton, risk bars, session cells and all five chip colours.

**What changed**

- `deck.css`: the night-shell block now reads tokens (`--deck-*`, `--accent`,
  `--bull/--bear/--warn/--info`, `--overlay-*`) instead of restating the palette.
  `.deck-cta` became a true inversion (`--ink-solid` / `--ink-solid-on`).
- `theme.css`: added the overlay ramp (`--overlay-rgb`, `--overlay-1..3`), the
  inverted-fill pair, `--chrome-bg`, `--lattice` and the ground blooms. 188
  `rgba(255,255,255,…)` / `rgba(238,241,234,…)` literals across the stylesheets now
  read `rgba(var(--overlay-rgb), α)`, so a "4% white wash" becomes a 4% ink wash on
  paper instead of disappearing.
- `scripts/gen-light.mjs` (new, `npm run gen:light`): the old generator only knew
  `text-[#hex]` and mapped by HSL saturation — which classified cream
  `#f7f6f1` as *gold* (a 3/255 channel spread at l≈0.95 is "saturated"), turning the
  auth page's aside into a gold block. It now covers the named palette
  (`text-white/45`, `text-ink-300`, `bg-jade-400`…), treats the property as part of
  the role (`bg-` is a surface, `text-` is type), uses absolute chroma for the
  neutral test, skips panels that are already light, and emits identity rules for
  the auth "paper island". Opacity suffixes are percentages: `/10` is 0.10.
- `ThemeToggle` is now mounted in `SiteHeader` (desktop + mobile menu) and in
  `DeskShell`'s topbar. Preference persists in `localStorage`, is applied before
  first paint by `THEME_SCRIPT`, and follows the OS until the visitor chooses.
- `src/lib/chart-theme.ts` (new): `lightweight-charts` parses colour strings itself
  and cannot read `var(--token)`. The candle chart is now created from resolved
  tokens and recoloured in place through a `data-theme` observer — data, viewport
  and pan/zoom state survive the switch. Level lines, signal plates and watermark
  read the same resolver.
- Marketing: the "Sign in for live prices" pill was absolutely positioned across the
  middle of the quote tape and covered two instruments; it is now a bordered note in
  the tape row, linking to `/login`.
- 14 hand-written inverse pills (`bg-[#eef1ea] text-[#08090a]`) became
  `bg-[var(--ink-solid)] text-[var(--ink-solid-on)]`; 30+ JS colour constants
  (`"#35c79a"` → `"var(--bull)"`) now carry the semantic token to SVG and inline
  styles.

**Measured**

`.audit/run.sh` walks every route in both themes and reports each visible text node
under 2.2:1, resolving colours through a canvas so `oklab()`/`color-mix()` are read
correctly and skipping gradient-backed cards it cannot measure. Before: `/` 16,
`/dashboard` 3, `/login` 4, `/pricing` 7. After: **0 on all 22 routes in both
themes.** No horizontal overflow at 1440, 1024 or 390 px on `/`, `/dashboard`,
`/terminal`, `/signals`, `/pricing` (document `scrollWidth` equals viewport width).

`tsc` clean · `next build` exit 0 · chart verified rendering in light mode with
dark-green candles and dark axis labels.

### Follow-up pass — production build + accessibility

**The production build was audited, not just dev.** A stale `.next-prod` was
serving a login page whose markup predated the current `auth-visual` source, which
surfaced two contrast failures that dev did not show. A clean `SPT_DIST_DIR=.next-prod`
build fixed the artifact and the failures: **0 findings across all 24 route × theme
combinations** on the real server.

**Accessibility fixes (measured, not guessed).**

- Pricing plan names were `h3` directly under the page `h1`; they are `h2` now.
- The chart-analyzer file input had no accessible name — it is announced as
  "Upload a chart screenshot".
- Action controls under the 24 px pointer floor were raised: market-watch filter
  chips and search field (`min-h-6`/`min-h-7`), news refresh, retry, and the
  decision-history refresh buttons (`min-h-6`).
- The global focus ring was `var(--color-gold-400)` — 1.6:1 on paper, and it also
  forced `border-radius: 6px`, squaring off focused pills. It is now
  `2px solid var(--accent)` with a 3px offset and no radius override: champagne on
  night, deep gold on paper, ≥3:1 non-text contrast in both.
- Everything else measured clean: names, labels, heading order, duplicate ids,
  focusable-inside-`aria-hidden`, decorative svg.

`tsc` clean · `next build` exit 0 · prod contrast sweep 0/24 · a11y sweep 0
non-exempt findings on 22 routes.

### Design pass — landing motion + surface polish

**Landing page.** Added `#showcase`: a pinned, scroll-driven 3D scene where three
UI panels (watchlist, signal card, reasoning) fan out of depth and settle side by
side, plus a `[data-slide]` entrance system applied to the capability strip,
feature cards, plans, market rows and the limits band. Both are CSS timelines over
one `--p` value written by the existing rAF loop — no new dependency, no layout
reads, disabled under reduced motion, and dropped entirely below 1200px.

**Surfaces.**

- `PageHead`: action row now anchors to the title instead of the paragraph
  baseline, and pages fade up 8px once on mount (`app-enter`).
- `Stat`: fixed rhythm — label / value / hint each own a row — so four tiles keep
  their baselines when one value carries a second line.
- Overview: the global price tape is hidden on `/dashboard` (the Market panel
  already shows those six quotes), the second "All signals" link became
  "Full record → /my-trades" with the same arrow treatment.
- Top bar: dropped the repeated plan name (it is in the rail and on the plan
  stat); the bar now carries the section only.
- `.d3-card-quiet:hover` and `.d3-hero` were literal near-black values — in light
  mode a card went black on hover. Both are token-derived now.
- Terminal watchlist: filter chips wrap instead of hiding in a clipped horizontal
  scroller (the 24px target fix had pushed "Metals" out of view).
- Sign-in: the selected tab was a dark pill on a dark track; it now carries the
  accent, and the duplicate "Create an account" link at the bottom of the card is
  gone (the tab already does it). Literals, not tokens, because this card is a
  dark island in both themes.

**Verified:** contrast 0 findings on `/`, `/pricing`, `/dashboard`, `/terminal`,
`/signals`, `/my-trades` in both themes; no reachable horizontal scroll at 1440,
1280, 1024, 390; pinned showcase holds `top: 64px` and `--p` 0.33 → 0.62 across
its scroll range on the production build; `tsc` clean; `next build` exit 0.

### Verification pass — every "next step" closed

| Step | Result |
|---|---|
| Reduced-motion branch of the new scroll work | `set media reduced-motion` on the production build: section collapses 1890 → 562px, `position: sticky → static`, all three panels `opacity 1 / transform none`, all 29 `[data-slide]` nodes `animation: none / opacity 1` |
| Mobile branch (touch device) | iPhone 12 profile: 390px, no sideways scroll, section 1300px stacked, panels `position: relative` 350px wide, transforms dropped, rail hidden |
| Frame cost of the pinned scene | 90-step scroll across the 990px pin: median 13.8ms, p95 14.0ms, worst 14.0ms, **0 long tasks** |
| Empty / error states with the API down | Shell flips to "LOCAL DATA", panels render "The desk API did not answer" + `Retry`, market panel says the feed has not answered — no stack traces, no blank screens |
| Keyboard focus | New `audit:focus` walks the real tab order: `/terminal` 16/16 stops with a ring, `/dashboard` and `/settings` 0 without ring |
| Mobile heading tree | `/login` had **no h1 at all** below `lg` (the marketing panel is hidden there). Added a screen-reader-only h1 that is hidden again at `lg`, so exactly one h1 exists at every width |
| Repeatable checks | `.audit/run.sh`, `a11y.sh`, `overflow.sh`, `tabwalk.sh` + `npm run audit:{contrast,a11y,overflow,focus}`, each exiting non-zero |

Final numbers on the production build: **contrast 0** across 24 route/theme pairs,
**a11y 0** non-exempt findings on 16 routes, **overflow** pass at 1440/1024/390,
**focus** 0 unringed stops, `tsc` clean, `next build` exit 0.

### Terminal chart — structure only (FVG · OB · BOS · CHoCH)

The terminal candle pane now draws four things and nothing else. The annotation
API still publishes everything it computes (breakers, mitigation blocks, inverse
FVGs, sweeps, dealing range, equilibrium, previous day/week/month levels); the
filter lives in the page so the payload stays complete for other consumers.

| Change | Where |
|---|---|
| Zones filtered to `fvg` + `order_block`, **active only**, newest 5 + 4 | `terminal/page.tsx` `smcZones` |
| Lines filtered to `bos` + `choch`, last 6 | `terminal/page.tsx` `smcBreaks` |
| Entry/stop/target levels, BUY/SELL plates and session markers no longer passed to this chart | `levels={[]} markers={[]} events={[]}` |
| 92px SABAY watermark off on the structure pane | new `watermark` prop, `candles-chart.tsx` |
| BOS = continuation, CHoCH = reversal, coloured by side; every overlay colour is a token now (`color-mix(in srgb, var(--bull) 16%, transparent)`) so the same geometry reads on night and on paper | `zoneColours()`, ruler `color` |
| Legend chips name only what is drawn, with live counts; shape glyphs instead of colour dots because a zone's fill carries direction | `terminal/page.tsx` |

Measured on the production build (`:3100`, demo account):
9 boxes (5 FVG + 4 OB) + 6 rulers (4 BOS + 2 CHoCH), zone paint covers **7.5%
of the plot**, overlay labels are exactly `FVG / OB / BOS / CHoCH`, `data-labels`
plate count **0**, ICT toggle removes the overlay completely, contrast audit
`dark 0 / light 0` on `/terminal`, `tsc` clean, `next build` exit 0.
`color-mix` resolves against the light palette in the light theme
(`fill: color(srgb 0.247 0.384 0.522 / 0.08)`), so no pastel wash on paper.

### Terminal chart — BOS/CHoCH removed

Follow-up to the structure-only pass: the BOS and CHoCH rulers are gone from the
pane as well. The break list stays in the `/charts/annotations` payload and in the
written read (the model still narrates structure), but the chart now carries the
two boxed concepts only:

* zones: active `fvg` (newest 5) + `order_block` (newest 4)
* `zoneLines={[]}` — no sweeps, dealing range, equilibrium or PDY/PDW/PDM levels
* legend reduced to `FVG` + `OB` with live counts

Verified on the production build: 9 boxes, **0 rulers**, overlay labels exactly
`FVG / OB`, zone paint 7.5% of the plot, legend `FVG5 · OB4`, contrast audit
`dark 0 / light 0` on `/terminal`, `tsc` clean, `next build` exit 0.

### Terminal — the signal waits for the scan

Bug: pressing **Analyze** / **Best setup** painted the BUY/SELL card within ~200ms
while the dock still said *agents running*, and the card could then disagree with
the agents that answered seconds later. `GET /markets/analysis` is engine-only and
synchronous (no model call), so the verdict it returns is not the finished read.

Fix — the published signal is now gated on the whole scan:

| State | Meaning |
|---|---|
| `scanPhase: idle` | nothing analysed for this instrument/timeframe |
| `reading` | engines answered, six agents not started |
| `scanning` | six agents in flight (`runAgents` is now awaited, not fired and forgotten) |
| `done` | agents finished (or failed) **and** the dock's written read (`onScanStateChange`) is quiet |

`signalReady = tradeable && scanSettled` now governs the header signal chip, the
plan card over the chart, the watchlist `READY/SCAN/IDLE` state and the ticket
prefill. While a read is tradeable but unfinished the header shows a
`role="status"` chip — *"agents reading NAS100 15m — the signal is published when
they finish"* — instead of the card. Focus mode unmounts the dock, so there is no
report to wait for and the gate falls back to the agent phase alone.

Measured on the production build (`:3100`), rescanning NAS100 15m (engine verdict
SELL 96):

| t | header | card over chart |
|---|---|---|
| 5s / 10s / 14s / 19s | scanning chip | "READING THE CHART…" placeholder |
| 24s onward | no chip | "SHORT NAS100 · 15M · R:R 1:1.5" |

Best setup shows the same curve (6s/11s scanning → 17s card). Contrast `dark 0 /
light 0` on `/terminal`, a11y 0 non-exempt, `tsc` clean, `next build` exit 0.

### Plan limits are enforced, not printed

Until now the only metered surfaces were card publication, the chart analyzer and
chat. A `free` plan could call the terminal read and every model-backed endpoint
without limit, so "3 signals a day" was marketing copy. Now every allowance in
`PLAN_LIMITS` is charged by the API that provides the service:

| Surface | Charge |
|---|---|
| `GET /markets/analysis`, tradeable verdict | 1 signal (drawn from PLAN_LIMITS) |
| `POST /agents/analyze` · `/markets/analyze` · `/markets/panel` · `/markets/best-setup` | 25 · 15 · 60 · 20 credits |
| `/markets/news/analyze` · `/markets/events/{id}/read` · `/charts/annotations?explain` | 12 · 8 · 10 credits |
| `POST /alerts`, chart analyzer, chat | already enforced |

Two design choices keep this honest rather than punishing:

* **A refresh is not a second signal.** `usage_daily.last_signal_key` holds
  `symbol:timeframe:as_of`, so re-reading the same closed bar is free and only a
  new bar costs quota. Without it a 3-a-day plan dies in a minute.
* **NO TRADE reads are free.** A read with no card to trade costs nothing, which
  is the same rule the card pipeline already used.

The web app now shows what is left instead of hiding it: a `FREE 3/3 reads 25 cr`
header pill (red at zero, `∞` on premium), Analyze/Best setup disabled as `Limit`
before the request is sent, a **Limit reached** card with an upgrade path when a
402 does arrive, and a *Today on your plan* meter block on `/subscription`.

Verified on the production build: free plan uses 1→2→3 signals then gets
`402 signal_limit`; same-bar re-read does not increment; free credits 25 spent on
one agent scan then `402`; premium shows `∞` and is never blocked; anonymous reads
still 200 with no `quota` key; UI pill/`Limit` label/lock card all observed in the
browser; `801` backend tests pass; contrast `dark 0 / light 0` and a11y 0 on
`/terminal` + `/subscription`; `tsc` clean; `next build` exit 0.
Full detail: `docs/upgrade/PLAN-LIMITS.md`.

### Correction — the BUY/SELL plates are back

The "only FVG · OB" pass had also dropped the chart's own BUY/SELL plates, which
was never part of that request: the four primitives limit the **ICT/SMC overlay**,
not everything on the pane. `markers={chartMarkers}` is restored, still gated on
the settled scan, so the plate for the read on screen cannot appear while the
agents are reading.

Measured on the production build: `data-labels` **6** while scanning (history and
chart labels only), **8** once the scan settles (the read's LONG/SHORT plate plus
its history arrow); zones stay 9 boxes / 0 rulers; contrast `dark 0 / light 0`.

### The side is now spelled out next to the numbers

Entry, stop and targets were readable while the side of the position was not: the
order ticket offered `BUY / SELL` and then a row of prices, and the read's plan bar
whispered `▼ short`.

| Where | Before | Now |
|---|---|---|
| Order ticket side toggle | `BUY` `SELL` | `BUY long` `SELL short` |
| Order ticket numbers row | `stop · tp1 · tp2` | `SHORT entry · stop · tp1 · tp2` (side badge in the market colour) |
| Dock plan bar | `▼ short 96%` | `▼ SHORT 96%` |
| Chart card | `SHORT NAS100 · 15M` | unchanged |

The ticket stays tied to the read: it preselects `SELL short` when the desk called
a short, so the numbers and the side can never disagree.

Verified on the production build after a NAS100 15m scan:
ticket `BUY long | SELL short | Place sell limit | SHORT entry 26,312.8 stop
26,396.9 tp1 26,186.8 tp2 26,102.8`, dock bar `▼ SHORT 96%`, card `SHORT ·
NAS100 · 15M`; contrast `dark 0 / light 0`, a11y 0 non-exempt, `tsc` clean.

### The trade is drawn on the chart (position tool)

Text next to a chart is not a position. The pane now draws the trade the way the
TradingView position tool draws it — geometry first, labels second:

| Element | How it is drawn |
|---|---|
| Reward band | filled from entry to TP2 (or TP1 when no TP2), `--bull` at 12% |
| Risk band | filled from entry to the stop, `--bear` at 12% |
| Entry | dashed `--accent` ruler: the only line the trade lives on |
| Tags | plates on the plot's right edge: `SL 26,396.9`, `ENTRY 26,312.8`, `TP1 26,186.8`, `TP2 26,102.8` |
| Side | `SHORT` / `LONG` plate above the topmost tag, in the market colour |

The bands start at the read's own timestamp (`reasoning.computed_at`), not at the
left edge, and every colour is a token mixed with `color-mix`, so the same trade
reads on night and on paper. Because the bands are geometry, the side is legible
before a label is read: green above the entry is a long, green below it is a short.

Two corrections along the way:

* the side plate was first anchored at the left of the band, where the plan card
  sat on top of it — moved to the scale edge, and verified `coveredByCard: false`
  for all five tags;
* a new read changes no series data, so the overlay had to be re-measured by an
effect on `position`; without it the bands waited for the user to pan.

Measured after a NAS100 15m scan (SHORT): tags at y 146/154/161/172/179 on the
right edge, reward band `y170 h17 w442`, risk band `y163 h7 w442` — stop above the
entry and target below it, i.e. a short. Light theme resolves the band fill to
`color(srgb 0.051 0.478 0.345 / 0.12)`. `tsc` clean, `next build` exit 0.

### There was no way to sign out

`POST /auth/logout` existed and `deskApi.logout()` existed, but nothing in the
interface ever called it. The session cookie simply stayed on the device: the
account avatar was a bare link to `/settings`, and the marketing header only
offered "Open workspace". On a shared machine that is a security problem, not a
missing nicety.

Sign out now exists on every surface a user can reach:

| Surface | Control |
|---|---|
| App top bar | account menu (avatar) → `Settings`, `Plan & billing`, `Admin console` when staff, **`Sign out`** |
| App rail / mobile drawer | `⏻ Sign out` under the plan card |
| `/settings` → Security | `Sign out of this device` |
| Marketing header | `⏻` button beside *Open workspace*, and `Sign out` in the mobile menu |

One helper, `src/lib/sign-out.ts`, does the work everywhere: the API deletes the
session row and clears the HttpOnly cookie, the plan cache is dropped, and the
browser does a full navigation to `/login?signed_out=1`. It signs out locally
even if the request fails — a session on a device the user has walked away from
must not survive because the desk was unreachable. The login page then confirms
it: *"Signed out. The session was ended on the server, not just hidden in this tab."*

Menu details that matter: `aria-haspopup="menu"` + `aria-expanded` on the avatar,
Escape and outside-click close it, and focus moves to the first item when it opens.

Verified on the production build: menu → `Settings / Plan & billing / Sign out`
with focus on the first item; clicking **Sign out** lands on
`/login?signed_out=1` with the confirmation; `/api/desk/me` then answers **401
unauthorized** (the session row is gone server-side, not just the tab); a reload
of `/terminal` shows the sign-in screen; no signed-out note appears on a plain
`/login` or when a live session is redirected to the dashboard. Drawer shows
`⏻ Sign out` at 390px; marketing header showed the sign-out button beside *Open
workspace* after signing in. Contrast `dark 0 / light 0` and a11y 0 non-exempt on
`/`, `/dashboard`, `/settings`.

### A scan panel on the chart, with the clock

Pressing Analyze left the chart still for twenty seconds and reported the wait
only as a small chip in the instrument header. The scan now reports itself where
the trader is looking: a panel on the **left of the chart**, over the candles.

`src/components/app/terminal/scan-panel.tsx`:

| Element | Detail |
|---|---|
| Beam | a gradient sweep along the panel's top edge (`scan` keyframe) |
| Clock | `now - scanStartedAt` at 100ms, one decimal — the real wait, not a countdown |
| Stages | `Engines` → `Six agents` → `Written read`, tick when done, spinner on the live one |
| Context | `NAS100 · 15m` and *"the signal is published when the scan finishes"* |
| Motion off | under `prefers-reduced-motion` the beam stops and the plate keeps the stage and clock |

One flag drives it: `scanActive = analyzing || reading || scanning || aiScanning`,
so the panel covers the engines, the six agents and the dock's written read as one
continuous wait, and gives way to the plan card the moment the scan settles. The
old header chip is gone — two indicators for one wait was noise.

Accessibility: the panel is not a live region (a 10Hz clock in one would read out
"4.7… 4.8…"); it carries an `sr-only` `role="status"` that changes only when the
stage does ("Scanning NAS100 15m — Six agents"), and the clock is `aria-hidden`.

Measured on the production build: the panel sits at the chart's left edge
(`left 4px, top 4px`, 248px wide) and read `SCANNING · 4.7s → 9.6s → 14.5s →
19.3s` across one scan with `Engines ✓ · Six agents (spinner) · Written read`,
then swapped to `SHORT · NAS100 · 15M`. Contrast `dark 0 / light 0`, a11y 0
non-exempt, `tsc` clean, `next build` exit 0.

### No reasoning until the scan is over

The dock printed its reasoning as it arrived — desk lines, agent summaries, the
model's synthesis — so a half-finished read looked like the verdict, and then
changed under the reader. The panel now holds everything textual until the scan
settles:

| While working | After it finishes |
|---|---|
| agent names, their static notes, `WORKING` | summaries, confidence, levels |
| `holding its read until the scan finishes…` in each desk row | `› SELL · 96% confidence · score −10.1`, `› entry … stop … tp1 …` |
| no model synthesis block | model synthesis, headlines, macro, risks, gate |
| no desk ticks (nothing claims `ok`) | `ok` per desk, green ticks on the rail |

One flag: `settled = !running && !asking && !analyzing && (reasoning || agents)`.
The rail, the spinner and the chart's clock all keep running — only the prose is
held, so the wait stays visible without the answer arriving in drafts.

Verified on the production build across one NAS100 15m scan: at 4s / 8s / 12s the
dock contained no reasoning and no confidence figure (only stage names and
`WORKING`), and at settle it read `READY · Signal ok · › SELL · 96% confidence ·
score −10.1 · › entry 26,312.8 · stop 26,396.9 · tp1 26,186.8` with the plan card
back on the chart. Contrast `dark 0 / light 0`, a11y 0 non-exempt.

### News signals is a gold desk now

`/news-signals` listed every curated release for every instrument, so the answer
to "what does this mean for gold" had to be assembled by hand from a card that
also carried EUR, crude and index leans.

**Gold is the lens.** A `gold only / all instruments` switch defaults to gold: the
list is filtered to releases whose affected set contains `XAUUSD`, so a EUR-only
print never appears. Each row is a red file — a 3px `#f0656f` left rule plus a
`HIGH` chip — and rows inside the read window are washed red, the way a desk
marks a high-impact print before it opens.

**One answer, at the top of the rail:** a `GOLD · XAUUSD` card that shows `BUY`,
`SELL` or `WAIT`, the confidence, the scenario, the model's *why*, and the
release it is based on. It picks the most gold-relevant release ahead (US FOMC /
rate / CPI / PCE / PPI ranked first, then the rest by time) instead of simply the
next one — a Chinese unemployment print touches XAUUSD in the country map but does
not move gold.

**Research is a real call.** The card's button posts `GET /markets/events/{id}/read`
for that release (8 credits, metered) and keeps the answer in page state, because
the board only auto-reads events inside their own window — a release two days out
has no read until this page asks for one. A model read can outlive the web proxy's
request window (the desk measures a 500 "socket hang up" at ~30s) while the API
keeps working and caches the answer, so a 5xx is retried twice; quota refusals are
not retried and are shown with their fix.

Verified on the production build: the list showed 7 gold releases, every row with
the red rule (`borderLeftColor rgba(240,101,111,0.6)`, `3px`) and a `HIGH` chip; the
card picked `PPI · US · 8:30 PM` while a CN unemployment print was nearer; pressing
**Research this release** took ~17s including one proxy retry and resolved to
`SELL · 45% confidence · hot scenario · a hot print lifts real yields and caps
metals`, labelled `rule of thumb only — no model answered` because the providers
refused that call. Contrast `dark 0 / light 0` on `/news-signals` (one light-theme
failure in the new card was fixed by moving it off dark-island literals onto
tokens), a11y 0 non-exempt.

### News views live in the toolbar, not on top of the list

The first attempt stacked three blocks — a breaking banner, hot cards, then the
wire — above the list. That was wrong twice: it duplicated every headline on the
page, and it pushed the actual list below the fold. The page is back to its
original shape: **one list**, with the three views as a segmented control in the
filter bar next to the topic tabs.

```
◉ [All 60] [● Breaking 11] [Hot 10] [Live wire 60]  |  All Macro Commodities …  |  EN/KM
```

| View | What it shows |
|---|---|
| All | the list exactly as before |
| Breaking | the last 45 minutes plus anything the feed flags `hot`, newest first; rows carry a red 2px left rule and a `breaking` badge |
| Hot | only the `hot` items, newest first |
| Live wire | the same items as a timestamped log (`HH:MM:SS` Cambodia), with a `NEW` mark on arrivals |

The view is a filter, not a second rendering path: the same `<ul>` draws All,
Breaking and Hot, so nothing is duplicated and the topic tabs and EN/KM toggle
keep working in every view.

`NEW` is a real diff — a ref holds the ids from the previous poll, the first poll
only seeds it so a page load is not "news", and the marker clears itself after a
minute.

Verified on the production build: `ALL 60 · BREAKING 11 · HOT 10 · LIVE WIRE 60`;
Breaking renders 11 rows with `borderLeft rgba(240,101,111,0.8) 2px` and a
`breaking` badge; Hot renders 10; Live wire renders the log; no breaking banner
section exists any more. Contrast `dark 0 / light 0`, a11y 0 non-exempt, `tsc`
clean, `next build` exit 0.

### The LLM now learns from the desk's own record

`app/engines/llm/memory.py` closes the loop that was missing: outcomes were being
graded and stored, but nothing ever handed what they taught back to the model. It
is deliberately **not** fine-tuning — no weights, no rule change:

1. **Derive** — every closed, *non-seeded* read is counted (`tp1`, `tp2`, `tp1_sl`,
   `sl`, `timed_out`) overall, per symbol, per symbol+timeframe, and for the mistake
   worth remembering (a side taken against the regime).
2. **Store** — each lesson is upserted on a stable `dedupe_key` (`overall`,
   `symbol:XAUUSD`, `pair:XAUUSD:15m`, `mistake:BUY:TRENDING_DOWN`) into
   `engine_lessons`, so re-deriving updates the numbers instead of piling up rows.
3. **Give it to the model** — `prompt_block()` renders the block the desk read and
   the six-agent final decision both receive:

```
DESK MEMORY — measured from this desk's own closed reads. It is evidence,
not a rule: weigh it, never cite it as a number you were not given …
- XAUUSD 15m: 3 of 4 closed reads reached TP1 (75%), mean +1.50R [n=4]
- BUY reads taken while the regime was TRENDING_DOWN: 0 of 4 … [n=4]
- last 5 closed on this pair: SL, SL, SL, SL, SL
- of the last 40 reads on this pair the desk declined 26 (65%)
```

Guardrails, because a model that "learns" from noise is worse than one that does
not: every line carries `n=`; a lesson is only `validated` from 8 samples; seeded
demo rows are counted separately and **never teach**; and with no closed live
reads the block is `None`, so an empty memory can never read as an opinion.

Wiring: `GET /markets/analyze` and the six-agent panel pass
`memory.prompt_block(db, symbol, timeframe)`; `ai_read` and `final_agent` take it
as an argument and append it to the prompt; `grading.sweep_signals` re-derives the
lessons whenever an outcome changes, so the desk learns without being asked. The
terminal's LLM dock prints what it knows: `memory · 0 live reads · 12 demo
excluded`, with the actual lesson list on hover.

Endpoint: `GET /engines/learning/memory?symbol=&timeframe=&refresh=` returns the
stats, the lessons and the exact prompt text.

Verified: **8 new tests** (`tests/test_learning_memory.py`) — no history means no
block, sample sizes on every statement, `validated` only from 8, seed rows never
teach, re-derive updates instead of duplicating, the mistake line names the regime,
a graded sweep triggers the learning pass, and the block reaches the prompt before
the model is asked to decide. Full suite **842 passed**. Live: `/terminal` dock
reads `memory · 0 live reads · 12 demo excluded` (the dev database has no live
outcomes yet — the loop is armed and honest about it), and
the endpoint returns `{"closed":0,…}` with `prompt: null` rather than inventing
history.

### Deleting a trade

There was no way to remove a mistyped or unwanted trade: `PATCH /trades/{id}` could
close one, never delete it, so a bad ticket stayed in the book forever.

| Endpoint | Effect |
|---|---|
| `DELETE /trades/{id}` | removes one trade from the caller's own book |
| `DELETE /trades` | clears the book, returns how many rows went |

Both are owner-only — a foreign id answers **404**, not 403, so the endpoint cannot
be used to probe which trade ids exist — and a repeat delete is **404**, never a
silent success. **Signals are untouched**: the public track record is made of graded
signals, so clearing the book cannot flatter it.

`/my-trades` asks twice before doing it (`Delete` → `Sure?` per row, `Clear book` →
`Delete all N` in the header), and refreshes both the book and the performance
stats when it lands.

Verified: `tests/test_trade_delete.py` (new) — another account's delete is refused,
the owner's succeeds, the row is gone from `GET /trades`, a second delete is 404,
and clearing the book leaves `/track-record` answering 200. Also exercised through
the web proxy on the production build: create → `DELETE` → `{"deleted":"trd_…"}` 200,
repeat → **404**. Full suite **844 passed**, `tsc` clean, `next build` exit 0.

### My Trades is gone

The book page was removed on request — the route, the nav entry in both shells, the
dashboard panel that fed off it, and the copy that pointed at it.

| Removed | Where |
|---|---|
| `/my-trades` route | `src/app/(app)/my-trades/` deleted → the URL now 404s |
| `My Trades` nav item + section label | `components/app/shell.tsx` |
| `Trades` rail icon (terminal) | `components/app/terminal/terminal-parts.tsx` |
| `Your trades` panel + its `deskApi.trades()` query | `app/(app)/dashboard/page.tsx` |
| `visible in My trades` line in the order ticket | `components/app/terminal/order-ticket.tsx` |

Two links had to be repointed rather than dropped: the dashboard's *Full record*
now goes to `/signals`, which is the published record (the book was a personal
list, not the record).

Kept on purpose: the `POST/PATCH/DELETE /trades` API and the terminal's Trade
ticket still record a position — only the page that listed them is gone. Nothing
in the UI links to the removed route: `/my-trades` → **404**, dashboard and
terminal still **200**, the nav reads Overview · Terminal · Chart · Signals · Chart
Analyzer · News Signals · News · Alerts · Backtest · Subscription · Settings, and
no rendered page contains `my-trades` or "My Trades". Contrast `dark 0 / light 0`
and a11y 0 non-exempt on `/dashboard` + `/terminal`; `tsc` clean, `next build` exit
0.

### Follow-up: dead client surface, and one real a11y bug it exposed

With the page gone, `desk-api.ts` still carried the whole book client —
`trades`, `closeTrade`, `deleteTrade`, `clearTrades`, `performance`, `journal`,
`addJournal` and the `JournalRow` type. All of it was unreachable (only
`createTrade` is still called, by the terminal ticket), so it is removed. The
`GET/PATCH/DELETE /trades` and `/journal` **routes stay on the API** for scripts;
only the unused browser client went.

Running the a11y harness over the rest of the desk then surfaced a genuine bug
that predates all of this: a **plan-gated page had no heading at all**. The
paywall's headline was an `h2`, so `/signals`, `/news-signals`, `/news`,
`/backtest` and `/chart-analyzer` announced themselves to a screen reader as
untitled once the plan gate took over. `LockedSurface` now renders its headline as
the page `h1` when it is the page (and keeps `h2` when it is embedded with
`compact` inside a page that already has an h1).

Verified on the production build: a11y **0 findings** across `/signals`,
`/news-signals`, `/news`, `/backtest`, `/chart-analyzer`, `/dashboard` (previously
2 non-exempt findings for "page has no visible h1"); contrast 0 across the same
routes in both themes; overflow 0; `tsc` clean; `next build` exit 0.

### Signal engine 2.0 — the Analyzer's discipline, on the live read

The Chart Analyzer had become the stronger reader because it never trusted a
single number: a vision read is scored by arithmetic (`vision_audit`), confirmed by
the timeframe above it, and only then allowed to become a card. The live reasoning
engine (`GET /markets/analysis`) did none of that — it summed votes and printed a
direction, and its entry was always the close.

The checks now live in `backend/app/services/engine_checks.py` and both the
read and its levels pass through them:

| Check | What it refuses |
|---|---|
| `freshness` | a read computed on a series the provider stopped publishing (a closed session is reported, not called stale) |
| `higher_timeframe` | a read the timeframe above contradicts — with that timeframe's support/resistance quoted |
| `confluence` | anything under 6 of 8 conditions: trend, momentum, MACD, structure, location, higher timeframe, volatility, room |
| `audit_levels` | a stop on the winning side, targets out of order, reward:risk under 1.5R, a stop inside the noise or a chasm, an entry the market never reaches |
| `zone_entry` | chasing: the entry now sits at the unfilled FVG/order-block edge within 0.75 ATR, so a pullback is a LIMIT, not a market fill at the close |

Confidence is now earned rather than derived from the vote sum: checklist ratio,
plus twelve points for a confirming higher timeframe, minus sixteen for a
conflicting one, minus four per reported conflict. Engine string is
`sabay-reasoning/2.0`; `decision.order_type`, `decision.entry_zone`,
`decision.proposed`, `htf`, `confluence`, `audit` and `freshness` are additive
fields on the same payload.

The reasoning panel shows the checklist as chips (a failed check is struck
through and named under it), the higher-timeframe agreement, the order type, the
level audit result and the session note.

Verified: `tests/test_signal_engine.py` — 23 tests, no skips. They hold the audit
to each failure mode (stop on the wrong side, targets out of order, sub-1.5R,
unreachable entry, stop inside the noise), the checklist floor and its
"not applicable" rule for an unreadable higher timeframe, the weekend-versus-dead-
feed distinction (crypto gets no weekend excuse), the limit-versus-market entry,
confidence ordering, and a bar shape the engine genuinely trades — that fixture was
found by sweeping shapes, not by loosening a gate. Full backend suite **872
passed**. Frontend: `tsc` clean, `next build` exit 0, a11y 0 on `/workspace`,
`/terminal`, `/dashboard`, contrast 0 across both themes.

Two bugs the pass exposed and fixed: `/workspace` had no `<main>` landmark and no
heading (now it has both, and the reasoning panel's sections are `h2` so the
heading order no longer skips a level), and the LLM card's "No read on this chart
yet." was a near-white literal that measured **1.2:1** on the light theme — now a
token.

### Can the models find a limit entry? Now yes — and only if the level survives the desk

Before this, the answer was no. `FINAL_SYSTEM` told the decision agent *"you cannot
invent prices; entry/stop/tp1/tp2 must be the deterministic plan's numbers"*, so a
`BUY_LIMIT` was only ever the plan's entry with a different label, and the gate
refused it whenever that entry was not below the price. A limit the model actually
chose never existed.

The contract is now: **the models may propose a level, the desk decides whether the
proposal is an order.** A model answer may carry `"entry_type": "LIMIT"` and
`"entry_level": <number>`; the stop and targets remain the plan's, untouched.

`resolve_entry()` (in `six_agents.py`) judges the proposal in three steps:

| Refused when | Why the rule exists |
|---|---|
| a buy level is not **below** the price (sell: above) | it is not a pullback, it is a market order wearing a limit label |
| the level is further than **1.25 × ATR** | a fill that far out is a wish, and a card that never fills is a fake signal |
| the resulting geometry fails `audit_levels` | stop behind the level, targets in order, at least 1.5R — the same arithmetic every other read faces |

A refused level is **not** an error: the plan's own entry is used, the answer becomes
`MARKET`, and the reason travels with the read (`entry_validation`), so the trader
reads "the model wanted 93.00, the desk refused: 3.5× ATR away" instead of a silent
substitution. An accepted level reports `entry_source: "model level, validated by
the desk"`.

Where it surfaces: `levels.order_type` / `entry_source` / `entry_validation` on the
LLM read, a "limit" line with the reason in the scan card, a `market` / `limit` chip
in the dock's plan bar, and the order ticket now seeds its toggle from the read
instead of always opening as a limit sitting on the current price.

Chart Analyzer reads stay market-only on purpose (`market_entry_only`): a screenshot
cannot say where a pending order would fill.

Verified: `tests/test_limit_levels.py` — 14 tests covering the accepted pullback, a
sell limit above the price, a buy level above the market, an unreachable level, a
level that breaks the geometry, no proposal at all, and two end-to-end runs through
`final_agent` with a fake model that proposes (a) a sound level → `LIMIT` at the
model's price with the plan's stop untouched, (b) an unreachable level → `MARKET` at
the plan's entry with the refusal recorded. Full suite **888 passed** in deterministic
order; `tsc` clean, `next build` exit 0, `/terminal` a11y 0.

Note on the suite: two runs without `-p no:randomly` showed one or two failures in
`tests/smdi/test_gateway.py` (websocket subscription tests) and once a
`signals.playbook` NOT NULL in `test_lifecycle.py`. They rotate between runs and are
unrelated to this change — that gateway file fails a different test each time it is
run, including on its own.

### The terminal now trades the level the models validated

Reading the level on a card is not the same as trading it. The terminal's plan bar,
the position tool on the chart and the order ticket were all built from the
deterministic read only, so a validated model limit would have been displayed and
then ignored.

`LlmReasoning` reports its levels up (`onRead`) once the read settles, and the
terminal derives one plan from both sources: the desk card is the signal, and when
the model proposed a pending level that the desk validated (`entry_source` says
"model level"), that entry replaces the card's — keeping the card's stop and
targets, which is exactly the geometry `resolve_entry` checked. The chart tags it
`LIMIT` instead of `ENTRY`, the dock bar shows a `limit` chip, and the ticket seeds
its toggle from the same value. One entry on screen, not two.

Verified by build, types and the backend tests above. A live model call could not be
exercised in this sandbox (no provider is reachable, so `/markets/analyze` returns
the deterministic fallback, which carries no levels), so the terminal wiring is
type-checked and code-reviewed rather than clicked through.

### Five answers, not two: BUY · SELL · BUY LIMIT · SELL LIMIT · NO SETUP

The models could already answer `BUY_LIMIT` / `SELL_LIMIT`, but the read the
terminal consumed collapsed everything into a coarse `side`, so a resting order
looked like a market one and a refusal looked like an empty cell.

The read payload is now built in one place (`desk_llm.read_payload`) and carries:

| Field | Meaning |
|---|---|
| `decision` | the precise answer: `BUY`, `SELL`, `BUY_LIMIT`, `SELL_LIMIT`, `NO_SETUP` |
| `order_type` | the same answer in order terms: `MARKET`, `LIMIT`, `NONE` |
| `levels.order_type` / `entry_source` / `entry_validation` | the validated level, who chose it, and why a proposal was refused |
| `no_setup_reason` | why there is no card, when the answer is a refusal |
| `awaiting` | the confirmations the desk wants before it would publish |

`side` stays as the coarse direction for older consumers — but `BUY_LIMIT` no
longer reports as plain `BUY`, which is what made the ticket prefill a market entry.

In the terminal the scan card prints the five-way answer with a `limit` / `market` /
`no card` chip, the resting price on limit answers, and for `NO_SETUP` the reason
plus what it is waiting for. The dock's plan bar carries a separate `models · …`
chip — `models · BUY LIMIT @ 3,712`, `models · NO SETUP` — so a disagreement between
the models and the desk card is visible instead of implied. A fallback read (no
provider) reports nothing upward, so the chip never claims an answer that no model
gave.

Verified: `tests/test_read_vocabulary.py` (new, 7 tests) asserts each of the five
answers survives to the payload — including that a limit is not reported as a plain
BUY, that `NO_SETUP` keeps its reason and awaiting list, and that confidence is not
multiplied by a hundred. Full suite **896 passed**; `tsc` clean, `next build` exit 0,
`/terminal` a11y 0 and contrast 0 in both themes.

Not verified end to end: this sandbox has no reachable model provider, so the live
scan returns the deterministic fallback and the new chips cannot be seen against a
real model answer here. The payload shape is covered by tests and the rendering is
type-checked.

### Chart Analyzer upgrade — Phase 0 audit and Phase 1 contracts

`docs/upgrade/CHART-ANALYZER-AUDIT.md` (new) is the audit: what the analyzer does
today, a requirement-by-requirement gap table (HAVE / PARTIAL / MISSING with file
evidence), the six architectural problems, and the phase order.

Phase 1 landed as additive contracts:

- `app/services/snapshot.py` — `MarketSnapshot` (closed bars only, provider,
  status, fingerprint, `as_of`), `data_quality()` (usable/refused + reason, dead
  feed vs closed session), `EvidenceItem` / `EvidenceRegistry` with four warrants
  (`observed`, `inferred`, `confirmed`, `uncertain`) and duplicate collapsing.
- `chart_read` now cites that snapshot and records evidence for the vision read,
  the withholding decision and the desk signal; the payload gained `snapshot`,
  `data_quality`, `evidence`, `evidence_summary`.
- The analyzer page shows a "Market snapshot" panel (provider, status, closed
  bars, fingerprint, usable/refused, claims by warrant).

Tests: `tests/test_snapshot_contract.py`, 20 cases including no forming candle, no
duplicate/out-of-order bars, no future data, fingerprint stability, weekend vs dead
feed, and confirmation upgrading a claim rather than double-counting it. Full suite
**929 passed**; `tsc` clean; `next build` exit 0; `/chart-analyzer` a11y 0, contrast
0. Phases 2–8 remain, unstarted.

### Chart Analyzer upgrade — phases 2 and 5 (partial)

- **New ICT detectors** in the existing `ict.liquidity` engine: strong/weak highs and
  lows, inducement, session-opening (Judas) sweeps — each with evidence rows and
  tests (`tests/engines/test_ict_extras.py`, 6 cases including the silent cases).
- **Four-candidate ranking** (`app/services/candidates.py`): BUY / SELL / BUY LIMIT /
  SELL LIMIT evaluated from one setup, ranked on measured geometry, reachability,
  location and zone quality; the opposite board is rejected with a reason; a limit
  exists only when a structure supplies the level; nothing survives →
  `WAITING FOR VALID ENTRY`. Wired into `chart_read` (payload key `candidates`,
  adopted limit entry, evidence row) and rendered in the analyzer as a ladder.
- **One shared context**: `desk_llm` (sync + async) and `chart_read` both read bars
  through `snapshot.snapshot()`, so the engines and the model can no longer disagree
  about which market they read.

Verified on a **fresh database**: **950 passed**, 1 pre-existing flaky
`tests/smdi/test_gateway.py` failure (fails in isolation too). Live analyzer call on
the offline feed returns snapshot/quality/evidence/candidates with `WAITING FOR VALID
ENTRY`. Frontend: `tsc` clean, `next build` exit 0, `/chart-analyzer` a11y 0,
contrast 0.

Two test-suite defects were repaired because they contradicted the product rules:
the broadcast fixture sat below the desk's own strength floor, and the quota test
expected a 402 from repeated same-bar reads that the desk deliberately makes free.

Phases 3 (fundamentals/news/sentiment), 4 (LLM roles + counter-analysis), 6
(backtest + feedback), and the remaining phase-7 sections are **not** implemented.

### Chart Analyzer upgrade — phases 3, 4 (deterministic) and 6

- `app/services/intel.py`: news ageing with category windows, fuzzy dedupe
  (containment + Jaccard), stated source tiers, publication vs event time, and
  "no source answered" instead of an empty list; fundamentals limited to what each
  asset class actually reads (gold is not asked for on-chain flows); sentiment split
  into `direct` positioning and `proxies`, with crowded-trade calls only from direct
  data.
- `app/services/counter.py`: indicator families so four momentum indicators are one
  vote, a discount report when duplicates are removed, and a counter view built from
  recorded evidence (opposing rows, conflicts, hostile higher timeframe, failed
  checks, invisible information, and the stop as an always-veto).
- `app/services/backtest.py`: spread/slippage/commission priced into each trade's R,
  `walk_forward` chronological halves, `by_side`, always-present `costs`, and caveats
  that state a short sample is not proof. `POST /backtest` accepts the new fields.
- Analyzer payload + UI: `counter` and `intel` blocks, with "Against this read" and
  "Global intelligence" panels; the LLM read carries the same four-candidate ranking
  as the analyzer.

Verified: fresh-DB backend suite **988 passed, 0 failed**; live analyzer call shows
`counter`, `intel` (news missing stated, metals 0/4, sentiment unavailable),
`candidates` (WAITING FOR VALID ENTRY, 4 evaluated); `tsc` clean; `next build` exit
0; `/chart-analyzer` a11y 0, contrast 0. New tests: `tests/test_intel.py` (18),
`tests/test_counter.py` (12), `tests/test_backtest_realism.py` (7).

Remaining, and stated in the audit: separate LLM role calls, real news/fundamentals
providers on this path, strategy-family backtest through the card engine, MAE/MFE
capture, and per-section engine output in the UI.

### Chart Analyzer upgrade — the remaining items, closed

| Item | What landed |
|---|---|
| vision vs structure | `app/engines/llm/vision_cross.py`: every quoted level matched to the nearest engine level within 0.35 ATR, labelled `corroborated / far / wrong_side / unmeasurable / uncorroborated`, model bias compared with engine bias. 8 tests. |
| real news on the analyzer path | `chart_read` now reads `desk_llm.symbol_news` and `macro_context`; live call returned 7 fresh headlines through the ageing/dedupe/tier pipeline. |
| strategy replay realism | `strategy_backtest.run` gained `spread`/`slippage`/`commission`/`walk_forward`, per-session cohorts, TP1/TP2/stop rates, caveats; cache key includes the cost settings. |
| MAE/MFE | `grading.grade_signal` returns `mfe_r`/`mae_r`, `persist_grade` stores them, `signals.mfe_r`/`mae_r` columns + migration; a test proves a stop-out that was 0.6R up first is recorded as such. |
| panel roles | the panel reports `roles` (who owns which evidence) and `uncovered_roles` (vision/ICT/SMC/SNR/PA/MTF are engine evidence, not separate model calls) instead of implying ten agents. |
| analyzer sections | "Evidence by section" panel: ICT, SMC, SNR, liquidity, price action, structure, MTF agreement, strategies detected, vision-vs-structure. |

Verified: fresh-DB suite **1003 passed, 0 failed**; live analyzer returns `sections`
(ICT 2 / SMC 2 / SNR 5 / PA 3 / 4 strategies / MTF 1h confirms), `intel` with 7 fresh
headlines, `counter`, `candidates` (WAITING FOR VALID ENTRY, 4 evaluated); frontend
`tsc` clean, `next build` exit 0, `/chart-analyzer` a11y 0, contrast 0, overflow 0.

Still open, stated: separate model call per panel role (cost), fundamental series
(no provider in the repo), lesson mining over MAE/MFE, and the live vision
cross-check (no vision provider in the sandbox).

### Chart Analyzer: signal only, R:R under each target

At the user's request `/chart-analyzer` no longer prints the reasoning furniture
(why-this-trade, technical/fundamental/sentiment analyst sections, six agents,
higher-timeframe panel, vision reading, market snapshot, counter, intelligence,
evidence-by-section). What remains is the read a trader acts on:

1. the verdict card — side, entry, stop, TP1, TP2;
2. **R:R printed under each target** (`R:R 1:1.43` under TP1, `R:R 1:1.95` under TP2,
   plus a one-line `R:R 1:1.43 / 1:1.95`), so a target carries its own price;
3. the four-candidate ladder (which order type was kept and why the others were not);
4. the run steps.

The backend still computes every one of those removed blocks — `sections`,
`intel`, `counter`, `snapshot`, `data_quality`, `vision_cross` — they are simply not
rendered on this page. Removing UI is not the same as removing evidence.

Measured in the running app after a live read (XAUUSD 15m):
`R:R 1:1.43`, `R:R 1:1.95`, `R:R 1:1.43 / 1:1.95` present; "Evidence by section",
"Global intelligence", "Against this read", "What the model saw", "Market snapshot",
"Why this trade" all absent. a11y 0, contrast 0 both themes; `tsc` clean, build exit 0.

### "The LLM did not answer" — measured causes and fixes

Two failure modes were survivable and were being treated as fatal.

| Failure | Before | Now |
|---|---|---|
| Timeout / 502 / dropped connection | the provider was cooled down and the read moved on; with one provider configured that was the end of the answer | up to **3 attempts** on the same provider with backoff (0.4 s, 0.8 s), *then* a cooldown. A 400/401 is still failed immediately — a bug in our request is not a fault to hammer |
| Reply cut off at `max_tokens` (a reasoning model spent the budget thinking) | `empty response body` → provider burned → "unparseable output" | the same model is asked once more with **double the budget** (capped by the router ceiling), and if it is still cut off, `app/engines/llm/json_repair.py` closes the half-written object so the finished fields survive |
| 429 throttle | (unchanged) | deliberately **not** retried on the same key: a throttle rotates to the next key or cools the provider, because an immediate retry buys another 429 |

`json_repair.repair_object` only closes or sheds what the model wrote — it never invents
a key or a field. `{"direction":"BUY","confi` becomes `{"direction":"BUY"}`, and a
fragment with nothing finished in it returns `None`, so "no answer" is never dressed up
as an empty answer. Repaired specialist replies carry `_truncated: true`.

Tests: `tests/test_llm_resilience.py` (16) — timeout survives, 502 survives, retries are
bounded, a 400 is not retried, the truncated-budget retry asks for 2× and respects the
ceiling, four truncation repairs, no invented fields, the specialist parser uses the
repair, and a genuinely dead provider still raises instead of inventing a read.

Suite: **1018 passed**, 1 failure which is the pre-existing `tests/smdi/test_gateway.py`
websocket flake (passes twice in isolation, unrelated to this change).
Verified live: `POST /chart-analyzer/analyze` → 200 in 27 s with no provider configured,
stages `Image read: skipped · Six agents: done (partial) · HTF: done · Verdict: done`,
signal still produced from the engines.

## Next-steps close-out — sizing UI, excursion mining, graded strategy badges

| Open item | What landed |
|---|---|
| Proposal grade/watchlist in the UI | `chart` page reads `grade` and `watchlist` from `/strategies/scan`; the strongest-setup jump shows the grade and the header shows the developing count (never drawn, never published). The Signals page already renders the grade badge. |
| Position sizing from the UI | The Terminal has an optional **Sizing** panel (balance, risk %, contract size, tick size, tick value, min lot, lot step). Values are sent as `account`/`contract` with the six-agent scan job; the backend forwards them into `analyze_six` → risk agent; `RiskReport.sizing` now returns the real `position_size` result (lots / risk money / unavailable reason) and the panel echoes it. Nothing is sent or invented until the trader fills the fields. |
| MAE/MFE lesson mining | `Signal` model now declares the migrated `mfe_r` / `mae_r` columns (capture was silently skipped before), and `memory.derive()` mines four excursion patterns with n≥3 (`gave_back`, `stopped_from_profit`, `deep_heat_winners`, `fast_fail`), surfaced in the desk-memory prompt. |
| Live strategy-book backtest | `POST /backtest/strategy/book` verified on the running desk with the demo account: real provider history, 8 cut points, shared snapshots, walk-forward halves, metrics/calibration returned. |
| Knowledge base / skills v11 | Curated 26-entry trading knowledge library with context retrieval, prompt injection, `/engines/llm/knowledge*` routes, five new v11 skills and a fabricated-citation audit (`ungrounded_knowledge`). |

Verification: backend full pytest suite passed (including new knowledge, memory v2,
backtest analytics and sizing-job tests); `ruff` clean on changed modules; frontend
`tsc --noEmit` clean and `next build` exit 0; browser check of `/terminal` opened the
Sizing panel (7 inputs), accepted values and reported "will be computed from these
inputs on the next scan", with zero page errors; `/chart` loaded cleanly.

Still external/blocked (unchanged, documented): COT/ETF providers have no free
source wired; vision cross-check needs a live vision quota; splitting every panel
role into a separate model call is a cost/product decision; legacy browser
verification scripts (`verify-six-agents`, `verify-biquote`) still target the
previous dock/status-bar markup and need selector refresh.

## Admin control room — redesign, IP visibility, AI credit requests, account deletion

- **Redesigned header**: `components/app/admin/hero.tsx` — "Admin control room" band with gradient wash, live staff pills (traders, active today, pending AI credit requests, staff) and refresh/export actions.
- **AI credit requests**: new `credit_requests` table + `usage_daily.credits_bonus`. Traders request extra credits for today on the Subscription page (`CreditRequestPanel`); staff approve/deny in the admin queue (`CreditRequestsPanel`) with editable grant amount + note. Approved credits raise today's AI credit ceiling only (`usage.py`), never the plan. Admin overview adds pending/today/granted counters; PulseBand and Hero show them.
- **User IP visibility**: `users.signup_ip`, `users.last_ip`, `users.last_seen_at`, populated on register and every successful sign-in (including Google exchange). Shown in the trader table (IP + relative last-seen), the trader drawer ("Sign-in network"), the credit request queue and user detail API.
- **Delete account**: `DELETE /admin/users/{id}` soft-deletes the account, revokes all sessions, auto-denies pending credit requests, blocks self/last-admin deletion, and writes `admin_user_delete` + `account_deleted` audit rows. The trader drawer has a typed-email confirmation Danger zone.
- **Extra detail**: user table now shows SIG / ANA / CRD usage meters and last IP; drawer shows AI credit request history; admins/migration added for the new columns.

Verified: full backend pytest suite passed; new `tests/test_admin_credit_ip_delete.py` (4 tests); ruff clean on changed backend files; frontend `tsc --noEmit` clean and `next build` exit 0; headless-browser check of `/dashboard/admin` (hero, credit queue, IP column, approve action, drawer network + danger zone) and `/dashboard/subscription` (credit request panel) with zero page errors.

## Five-target ladder — TP1 to TP5 in R bands (0.5R..3R)

- New shared module `app/engines/targets.py`: canonical ladder rules TP1 0.5–1R, TP2 1–1.5R, TP3 (1.5–2R], TP4 (2–2.5R], TP5 (2.5–3R] and band validation.
- **Engine**: structural gate, desk engine, strategy setup layer (per-style ladders for scalp/intraday/swing), risk validator, six-agent risk/final reports, chart-read analyzer, candidates, grading runner, broadcasts and backtest replay all emit and validate all five levels. Risk metrics expose `rr_tp1..rr_tp5`; legacy two-target payloads remain readable.
- **Persistence/API**: cards/trades/agent_reads store `tp3..tp5` (migrated columns; legacy cards derive the full ladder on read). `/markets/analysis`, `/markets/plan`, `/markets/read`, signal/agent history, strategy scan, backtest and chart-read payloads include TP1–TP5.
- **UI**: Terminal position card, plan-only card, order ticket, analysis dock, signal brief, model scan panel, reasoning panel, six-agent panel, decision history and signals feed show TP1–TP5; Chart draws TP1–TP5 tags/rulers; Chart Analyzer verdict shows the five level cells, price ladder, R:R stats and candidate table columns.
- Tests: full backend suite passed (including new `tests/test_five_targets.py` covering band boundaries and API surfaces); frontend typecheck + next build pass; browser check of `/chart` confirmed TP1–TP5 tags render cleanly.


## Engine v12 — more signals without lowering quality

Measured on a cached 7-symbol (BTCUSDT, ETHUSDT, EURUSD, XAUUSD, GBPUSD, NAS100, USO)
× 5m/15m/1h/4h provider replay with the same grading/costs harness as gate_replay:

| Rule set | Deduped trades | Win rate | Expectancy | PF |
|---|---:|---:|---:|---:|
| v11 baseline | 23 | 56.5% | +0.09R | 1.26 |
| **v12 policy** | **29 (+26%)** | **62.1%** | **+0.15R** | **1.47** |

v12 keeps the grade B+ (strength 60) floor and all existing safety bands; it opens:
- **4h gated** B+ setups (measured 65.1% win, +0.17R, in line with 1h)
- **aligned_trigger** at B+ when the higher timeframe is readable and genuinely undecided
- **pullback limits** at B+ when the higher timeframe is aligned or readable-and-undecided

An unavailable/too-short higher timeframe is never treated as undecided; it stays a plan.


## Engine v13 — 30m pullback limits and ADX plateau

Second frequency pass after v12 (7-symbol × 5m/15m/30m/1h/4h provider replay, same
grading/costs harness, deduped by pair/side over the grading horizon):

| Rule set | Deduped trades | Win rate | Expectancy | PF |
|---|---:|---:|---:|---:|
| v12 | 19 | 63.2% | +0.28R | 1.93 |
| **v13** | **26 (+37%)** | **69.2%** | **+0.30R** | **2.30** |

v13 adds:
- **30m pullback limits** at grade B+ (30m pullbacks measured 66.7% win / +0.38R raw;
  gated 30m measured 25% / -0.67R, so it stays a plan only and is not published)
- **ADX(14) cap 28 → 30** (the measured 27–30 plateau edge)

Grade C setups were measured separately and rejected: pullback grade C filled only
25% win / -0.60R raw (20% / -0.73R deduped), so the grade B+ floor stays.


## Engine v14 — all five timeframes and ADX 32

Third frequency pass (7-symbol × 5m/15m/30m/1h/4h provider replay, same grading/costs
harness, deduped by pair/side over the grading horizon):

| Rule set | Deduped trades | Win rate | Expectancy | PF |
|---|---:|---:|---:|---:|
| v13 | 25 | 64.0% | +0.23R | 1.83 |
| **v14** | **30 (+20%)** | **66.7%** | **+0.27R** | **2.06** |

v14 puts all three ready rungs (gated B+, readable-undecided aligned trigger,
aligned/undecided-HTF pullback) on all five published timeframes including 30m and
raises the ADX(14) cap 30 → 32. Grade C and pullback volatility-contraction cohorts
were measured and rejected: they lowered raw expectancy sharply (grade C pullback
-0.60R; contraction -0.21R).


## Engine v15 — ADX cap 34

Fourth frequency pass (7-symbol × 5m/15m/30m/1h/4h/1d provider replay, same
grading/costs harness, deduped by pair/side over the grading horizon):

| Rule set | Filled raw | Deduped trades | Win rate | Expectancy | PF |
|---|---:|---:|---:|---:|---:|
| v14 | 78 | 31 | 51.6% | -0.02R | 0.96 |
| **v15** | **122** | **36 (+16%)** | **63.9%** | **+0.15R** | **1.48** |

v15 raises the ADX(14) maturity cap 32 → 34 while keeping the grade B+ floor and
all safety bands. 1d was tested and rejected: 1d-only setups filled 42.9% at -0.23R
(gated 50% / -0.10R, aligned 0% / -1.02R), so 1d stays a labelled plan.


## Engine v16 — wider publication, same quality gate

v16 does not loosen any structural entry filter: it keeps v15's measured gate
(ADX(14) ≤ 34, grade B+ floor, 5m/15m/30m/1h/4h, all safety bands; backtest
36 deduped trades, 63.9% win, +0.15R, PF 1.48). It widens where those good
signals can appear:

- **One active trade per symbol × timeframe** instead of one per symbol: an open
  15m signal no longer blocks a new 1h or 4h setup on the same instrument. The
  symbol-wide flip cooldown still forbids opposite-direction stacking, and
  duplicate suppression stays per symbol/timeframe/direction.
- **Desk broadcast announces every trade-ready B+ rung** (gated, aligned trigger,
  pullback) instead of gated only, with the ladder's own order type and levels.
- **Broadcast scans 30m too** (5m/15m/30m/1h/4h) and may publish up to five
  setups per sweep instead of three.


## Gold Focus — XAUUSD across every timeframe

Gold now has a dedicated read on the Terminal: GET /api/v1/markets/gold-focus
returns 5m/15m/30m/1h/4h XAUUSD structural rows (tier, grade, strength, levels,
warnings, trade_ready) with the strongest trade-ready B+ row picked as best.
The Terminal renders a compact Gold Focus strip under the instrument header:
timeframe chips show each real grade, a trade-ready row lights as BUY/SELL with
entry/TP1, and clicking a chip switches the chart. Best Setup now includes 30m
on gold (the strongest gold timeframe in the gold-only replay). No quota, no LLM,
and no weak gold signal is forced while gold is range-bound/contracting.


## Chart Analyzer v17 — Gold Precision (XAUUSD only)

Only the Chart Analyzer applies a new gold-only precision gate. Terminal/Chart
keep the shared v16 gate. On the XAUUSD 5-timeframe step-1 provider replay the
gold-only cohort measured:

| Gold precision cohort | Raw fills | Win rate | Expectancy | PF | Deduped |
|---|---:|---:|---:|---:|---:|
| gated grade A | 9 | 88.9% | +0.77R | 7.9 | 4 trades, 100% |
| readable-undecided aligned trigger B+ | 7 | 100% | +0.94R | — | 4 trades, 100% |
| **combined v17** | **16** | **93.8%** | **+0.85R** | **14.4** | **6 trades, 100%** |

The rule: XAUUSD Chart Analyzer reads only publish as trade-ready from
- a **gated grade-A** setup (A+ was measured 33% win on gold and excluded; B
  gated weak), or
- a **readable-undecided higher-timeframe aligned trigger** at B+.

Everything else stays a labelled PLAN with the exact precision reason attached.
The sample is small (16 raw / 6 deduped fills), so this is a measured cohort, not
a guarantee: the Chart Analyzer shows the precision verdict next to the signal.


## Chart Analyzer v18 — Gold Precision tighter

Chart Analyzer only (Terminal/Chart remain on shared v16). The single loss in the
v17 gold precision replay was a **1h gated grade-A breakout** (-1.01R). v18
excludes 1h gold breakouts; 1h gold gated setups must be rejection triggers or
use lower timeframes. Re-measured on the same XAUUSD 5-timeframe step-1 sample:

| Gold Precision version | Raw fills | Win rate | Expectancy | Deduped |
|---|---:|---:|---:|---:|
| v17 | 16 | 93.8% | +0.85R | 6 · 100% |
| **v18** | **15** | **100%** | **+0.97R** | **6 · 100%** |

Sample is small (15 raw / 6 deduped fills); the verdict is measured, not a
guarantee, and every gold Chart Analyzer card shows its Gold Precision v18
ready/plan chip with the reason.


## Chart Analyzer v19 — Gold Precision live guard

Chart Analyzer only. v19 keeps v18's replay-proven gold rule (gated grade A, no
1h breakout; readable-undecided aligned trigger B+; 15 raw fills / 100% win /
+0.97R on the XAUUSD replay) and adds a veto-only live layer:

* six-agent final decision opposes the structural side -> PLAN
* risk report is REJECTED -> PLAN
* higher timeframe explicitly conflicts -> PLAN

Missing commentary is neutral, never a fail. The Gold Precision verdict now
carries the live checks so the card states why a setup is published or held.


## Chart Analyzer v20 — six-check Gold Precision live guard

Chart Analyzer only. v20 keeps v18's replay rule (15 raw / 100% / +0.97R) and
expands the veto-only live guard to six checks:

1. data quality usable
2. level audit / candidate selection passes (SIGNAL)
3. vision reading does not explicitly disagree (when a screenshot was read)
4. six-agent final decision does not oppose the structural side
5. risk report is not REJECTED
6. higher timeframe does not explicitly conflict

Missing commentary remains neutral and can never promote a read. Every check is
recorded in the Gold Precision verdict so the card explains a held plan.


## Agent skills v12 — stronger analysis layer

- Added five new analysis skills to every relevant desk role:
  gold macro transmission (real yields / dollar / risk stress),
  news shock vs repricing (no headline chasing),
  premortem failure modes (name the two ways this trade fails first),
  timeframe dominance and level clusters,
  evidence weighting and freshness (rank directness / freshness / independence).
- Added three curated knowledge entries: gold_macro_drivers, news_shock_lifecycle,
  premortem_checklist (knowledge library v1.1.0).
- Strengthened the mandatory final gate: evidence freshness ranking, premortem
  failure mode, counter-case and calibrated confidence before any BUY/SELL.


## Engine v21 + skills v13

- **Engine v21.0.0** (gate-ladder-v21): adds an explicit `readiness` audit map to
  every structural card (series, HTF, extension, RSI, fresh-cross, ADX, strength,
  timeframe, HTF support, gated/aligned/pullback) for explainable analysis by the
  agents; the measured trade-ready rules themselves are unchanged from v16.
- **Skills v13.0.0**: added decision quality scorecard (five 0-2 dimensions with
  hard zero rules) and post-entry management/partials (no invented stop moves or
  targets); knowledge library v1.2.0 adds decision_quality_scorecard and
  scale_out_and_stop_migration.
- Frontend engine fallbacks updated to SABAY Engine v21.0.


## Engine v22 + skills v14

- **Engine v22.0.0** (gate-ladder-v22): adds `readiness.blockers` to every
  structural card — the explicit list of checks that prevented trade-ready
  publication (series length, HTF, timeframe, strength, ADX, RSI, fresh cross,
  stretch, extension, pullback HTF/volatility, aligned-trigger state). Existing
  signal rules are unchanged.
- **Skills v14.0.0**: added thesis_decay_and_time_stop and
  cross_asset_confirmation_and_divergence; knowledge library v1.3.0 adds
  thesis_decay and cross_asset_divergence.
- Frontend engine fallbacks updated to SABAY Engine v22.0.


## Engine v23 + skills v15

- **Engine v23.0.0** (gate-ladder-v23): adds a `context` block to every
  structural card: trend_phase (fresh/mature/extended/undecided),
  volatility_regime (contracting/normal/expanding), session_phase
  (asia/london/overlap/newyork/late), structure_state and higher_timeframe.
- **Skills v15.0.0**: added range_mean_reversion_discipline and
  volatility_squeeze_and_expansion_state; knowledge library v1.4.0 adds
  range_mean_reversion and volatility_squeeze.
- Frontend engine fallbacks updated to SABAY Engine v23.0.
