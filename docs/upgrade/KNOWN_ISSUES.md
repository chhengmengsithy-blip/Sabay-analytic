# Known issues and honest gaps

## Agent coverage

| Area | State | Why |
|---|---|---|
| COT / futures positioning (commercials, asset managers, leveraged funds) | **not configured** | no free source is wired; the Sentiment agent says so instead of scoring a proxy |
| ETF flows, funding rates, open interest, liquidations | **not configured** | same |
| Real yields / DXY / Treasury yields | **not configured** | no provider wired; the Fundamental agent lists this as missing |
| Central-bank gold demand, ETF holdings | **not configured** | not available from a configured source |
| News sentiment scoring | **deliberately absent** | headlines are reported with source and time; a directional score would be an invention |
| Economic calendar directional "lean" | **deliberately absent** | removed earlier: a lean would be an invented prediction |

## Data limitations

- **Biquote intraday archive depth** (M1 300 / M5 288 / M15·M30 192 / H1 168 / H4 180 / D1 500 bars)
  means `technical.moving_averages` (SMA200) cannot run on intraday gold. The engine reports
  `INSUFFICIENT_DATA` with required vs available bars.
- **No volume on CFD/OTC feeds** → `technical.volume`, `orderflow.pressure`, `volume.profile` are
  reported `NOT_APPLICABLE` rather than computed from zeros.
- **Provider uplink instability** was observed during this work (`NegotiationFailure`,
  `quote: ConnectTimeout`). The desk degrades to `DISCONNECTED` and never labels stale data LIVE.

## Behaviour that looks like a bug but is intended

- `NO_SETUP` is the most common answer. It carries no prices by design.
- The Final Decision agent can return `NO_SETUP` purely because the model timed out; the reason is
  reported verbatim and `missing_agents` lists the failing report.
- Partial outcomes (`status: "partial"`) are normal when one feed is down.

## Technical debt

- `app/services/desk_llm.py` delegates its deep panel to `six_agents.analyze_six`; the older
  nine-specialist implementation is gone. The synchronous endpoint remains for compatibility, and
  both surfaces share one decision vocabulary.
- The verify scripts for live provider data (`verify-biquote.mjs`) are environment-dependent: they
  need the provider to be reachable, and a degraded uplink produces failures that are not code
  regressions (documented in `backend/docs/engine/BIQUOTE_LIVE_VALIDATION.md`).
- The SMDI websocket test suite has a ~1-in-3 teardown flake (different test each run, passes in
  isolation).


## 2026-12-10 — open, with the reason

| Issue | Effect | Why it is still open |
| --- | --- | --- |
| Vision quota is a hard daily limit | With every vision provider spent, the analyzer says so and analyses live bars instead | Three providers are configured (google, nvidia, cloudflare). Blaze accepts images but answers empty fields and xkiro returns 521, so neither is in the vision list |
| Screenshot candles are approximate | Level shapes come from a rendering, not ticks | The series is anchored to the live price and `anchor_shift` is reported; beyond 1% no levels are published at all (`signal_withheld`) |
| Image bars carry no volume | Volume-based strategies report `INSUFFICIENT_DATA` on a screenshot read | The picture has no volume pane; filling it with zeros would be a fabrication, so the strategies refuse and the card says so |
| Final decision often returns `NO_SETUP` | Users looking for a trade see a refusal | By design: the risk gate and the model both refuse when evidence is thin. The deterministic desk signal is returned separately so a valid plan is never hidden |
| COT and ETF-flow feeds are not wired | The Sentiment agent reports them as missing | Both need a paid licence; the desk reports the gap rather than proxying it |
| Exchange APIs are partly unreachable from this host | Binance `fapi`, Bybit and OKX time out; Deribit answers | Only measured-reachable venues are used, so funding/OI exists for BTC/ETH and not elsewhere |
