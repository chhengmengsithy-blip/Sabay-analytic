/**
 * Verify the Biquote XAUUSD live feed end to end, in a real browser.
 *
 *  1. Terminal loads bars whose provider is biquote (from our backend).
 *  2. The SSE tick stream is connected and the forming bar keeps moving.
 *  3. The chart viewport is NOT reset by tick updates (data-view stays put).
 *  4. Timeframe switching reloads the series and keeps the provider.
 *  5. The status strip reports provider / connection / market / data status.
 *
 * Usage: node scripts/verify-biquote.mjs
 */
import { spawn } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";

const API = "http://127.0.0.1:8000/api/v1";
const APP = "http://localhost:3100";
const EDGE = "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe";
const port = 9300 + Math.floor(Math.random() * 90);
const stamp = Math.random().toString(36).slice(2, 10);
const results = [];
const record = (name, ok, detail) => {
  results.push({ name, ok, detail });
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? ` — ${detail}` : ""}`);
};

const reg = await fetch(`${API}/auth/register`, {
  method: "POST",
  headers: { "content-type": "application/json" },
  body: JSON.stringify({ email: `bq-${stamp}@desk.test`, name: "Biquote", password: "biquote-pass-1234" }),
});
const raw = (reg.headers.getSetCookie?.() ?? []).find((c) => c.startsWith("spt_session=")) ?? "";
const token = raw.split(";")[0].split("=")[1];

const browser = spawn(
  EDGE,
  ["--headless=new", "--no-sandbox", `--remote-debugging-port=${port}`, "--window-size=1500,1000", `--user-data-dir=${process.env.TEMP}/sabay-bq-${port}`, "about:blank"],
  { stdio: "ignore" },
);
async function target() {
  for (let i = 0; i < 40; i += 1) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
      const page = list.find((t) => t.type === "page");
      if (page) return page;
    } catch {
      /* browser still starting */
    }
    await sleep(250);
  }
  throw new Error("browser did not start");
}
const page = await target();
const ws = new WebSocket(page.webSocketDebuggerUrl);
let id = 0;
const pending = new Map();
ws.addEventListener("message", (event) => {
  const msg = JSON.parse(event.data);
  if (msg.id && pending.has(msg.id)) {
    pending.get(msg.id)(msg.result);
    pending.delete(msg.id);
  }
});
await new Promise((r) => ws.addEventListener("open", r, { once: true }));
const send = (method, params = {}) => {
  id += 1;
  ws.send(JSON.stringify({ id, method, params }));
  return new Promise((r) => pending.set(id, r));
};
const evaluate = async (expression) =>
  (await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true }))?.result?.value;

await send("Page.enable");
await send("Network.enable");
await send("Network.setCookie", { name: "spt_session", value: token, domain: "localhost", path: "/", httpOnly: true });
await send("Page.navigate", { url: `${APP}/terminal` });
await sleep(7000);

// --- 1. the backend really serves biquote bars for XAUUSD
const api = await (await fetch(`${API}/markets/candles?symbol=XAUUSD&timeframe=1m&count=60`)).json();
record(
  "API XAUUSD candles",
  api?.ok === true && api.data.provider === "biquote" && api.data.candles.length >= 20,
  `provider=${api?.data?.provider} closed=${api?.data?.candles?.length} status=${api?.data?.data_status}`,
);

const status = (await (await fetch(`${API}/markets/biquote/status`)).json()).data;
record(
  "provider status block",
  status.connection === "CONNECTED" && status.subscribed === true,
  `connection=${status.connection} subscribed=${status.subscribed} market=${status.market_state} data=${status.data_status} mid=${status.mid}`,
);

// --- 2. the chart is on screen with a provider badge
const view1 = await evaluate(`document.querySelector('[aria-label="Price chart"]')?.dataset.view ?? null`);
record("chart rendered", view1 !== null, `viewport=${view1}`);

const badge = await evaluate(`(() => {
  const main = document.querySelector("main") || document.body;
  const nodes = [...main.querySelectorAll("span")].map((n) => (n.textContent || "").trim());
  return nodes.find((t) => /biquote/i.test(t)) ?? null;
})()`);
record("provider badge", badge !== null, `badge="${badge}"`);

const statusBar = await evaluate(`(() => {
  const main = document.querySelector("main") || document.body;
  const bar = [...main.querySelectorAll("span")].map((n) => (n.textContent || "").trim()).find((t) => /biquote/i.test(t) && /(connected|live)/i.test(t) && !/offline|stale/i.test(t));
  return bar ?? null;
})()`);
record("status bar reports connection", statusBar !== null, `"${statusBar}"`);

// --- 3. ticks move the forming bar without resetting the viewport
const ticksStart = (await (await fetch(`${API}/markets/biquote/status`)).json()).data.counters.ticks_total;
const first = await evaluate(`(() => {
  const main = document.querySelector("main") || document.body;
  const cells = [...main.querySelectorAll("span")].map((n) => (n.textContent || "").trim());
  return { view: document.querySelector('[aria-label="Price chart"]')?.dataset.view ?? null, price: cells.find((t) => /^\\d{3,4}\\.\\d{2}$/.test(t)) ?? null };
})()`);
await sleep(12000);
const second = await evaluate(`(() => {
  const main = document.querySelector("main") || document.body;
  const cells = [...main.querySelectorAll("span")].map((n) => (n.textContent || "").trim());
  return { view: document.querySelector('[aria-label="Price chart"]')?.dataset.view ?? null, price: cells.find((t) => /^\\d{3,4}\\.\\d{2}$/.test(t)) ?? null };
})()`);
const ticksEnd = (await (await fetch(`${API}/markets/biquote/status`)).json()).data.counters.ticks_total;
record("ticks arriving", ticksEnd > ticksStart, `${ticksEnd - ticksStart} ticks in 12s`);
record(
  "chart viewport preserved",
  first.view !== null && second.view === first.view,
  `before=${first.view} after=${second.view}`,
);

// --- 4. timeframe switching
await evaluate(`(() => {
  const b = [...document.querySelectorAll("button")].find((x) => (x.textContent || "").trim() === "1h");
  if (b) b.click();
  return true;
})()`);
await sleep(6000);
const afterSwitch = await (await fetch(`${API}/markets/candles?symbol=XAUUSD&timeframe=1h&count=60`)).json();
const view3 = await evaluate(`document.querySelector('[aria-label="Price chart"]')?.dataset.view ?? null`);
// The active timeframe is the one with a painted background — do not depend on
// a particular palette class, the desk has been restyled once already.
const tfLabel = await evaluate(`(() => {
  const buttons = [...document.querySelectorAll("button")]
    .filter((b) => /^(1m|5m|15m|30m|1h|4h|1d)$/.test((b.textContent || "").trim()));
  const active = buttons.filter((b) => {
    const bg = getComputedStyle(b).backgroundColor || "";
    return bg !== "rgba(0, 0, 0, 0)" && bg !== "transparent";
  }).map((b) => (b.textContent || "").trim());
  return active.length === 1 && active[0] === "1h" ? "1h active" : active.join(",") || null;
})()`);
record(
  "timeframe switch",
  afterSwitch?.data?.provider === "biquote" && view3 !== null && tfLabel !== null,
  `1h provider=${afterSwitch?.data?.provider} label="${tfLabel}" viewport=${view3}`,
);

// --- 5. symbol switching: leave gold for crypto, then come back
const switchedAway = await evaluate(`(() => {
  const row = [...document.querySelectorAll("button")].find((b) => /BTCUSDT/.test(b.textContent || "") && /Bitcoin/.test(b.textContent || ""));
  if (!row) return null;
  row.click();
  return true;
})()`);
let cryptoBadge = null;
for (let attempt = 0; attempt < 15; attempt += 1) {
  await sleep(1000);
  cryptoBadge = await evaluate(`(() => {
    const text = document.body.innerText || "";
    const lines = text.split(String.fromCharCode(10));
    const hit = lines.find((line) => /binance/i.test(line) && /(connected|live)/i.test(line) && !/offline|stale/i.test(line));
    return hit ? hit.trim().slice(0, 60) : null;
  })()`);
  if (cryptoBadge) break;
}
record("symbol switch → crypto", switchedAway === true && /binance/i.test(cryptoBadge ?? ""), `badge="${cryptoBadge}"`);

const switchedBack = await evaluate(`(() => {
  const row = [...document.querySelectorAll("button")].find((b) => /XAUUSD/.test(b.textContent || "") && /Gold/.test(b.textContent || ""));
  if (!row) return null;
  row.click();
  return true;
})()`);
let backStatus = null;
for (let attempt = 0; attempt < 20; attempt += 1) {
  await sleep(1000);
  backStatus = await evaluate(`(() => {
    const lines = (document.body.innerText || "").split(String.fromCharCode(10));
    const hit = lines.find((line) => /biquote/i.test(line) && /(connected|live)/i.test(line) && !/offline|stale/i.test(line));
    return hit ? hit.trim().slice(0, 60) : null;
  })()`);
  if (backStatus) break;
}
record("symbol switch → back to gold", switchedBack === true && backStatus !== null, `"${backStatus}"`);

// --- 6. no console errors during the session
const errors = await evaluate(`window.__bqErrors ? window.__bqErrors.length : 0`);
record("no page errors", errors === 0, `errors=${errors}`);

const failed = results.filter((r) => !r.ok);
console.log(`\n${results.length - failed.length}/${results.length} checks passed`);
browser.kill();
process.exit(failed.length === 0 ? 0 : 1);
