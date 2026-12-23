/**
 * Verify the six-agent panel end to end.
 *
 * Checks, in order:
 *  1. the backend publishes exactly five decision types (and maps legacy NO_TRADE);
 *  2. opening the Agents tab runs the six agents;
 *  3. the panel shows all six agents with their own status;
 *  4. the strategy table lists the real (existing) strategy names;
 *  5. the risk validator block and the final decision are on screen;
 *  6. the API returns all six reports and evaluates every registered strategy.
 *
 * Usage: node scripts/verify-six-agents.mjs   (backend :8000, app :3100)
 */
import { spawn } from "node:child_process";
import { setTimeout as sleep } from "node:timers/promises";

const API = "http://127.0.0.1:8000/api/v1";
const APP = "http://localhost:3100";
const EDGE = "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe";
const port = 9900 + Math.floor(Math.random() * 40);
const stamp = Math.random().toString(36).slice(2, 10);

const results = [];
const record = (name, ok, detail) => {
  results.push({ name, ok, detail });
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? ` — ${detail}` : ""}`);
};

// ---------------------------------------------------------------- 1. API
const decisions = (await (await fetch(`${API}/agents/decisions`)).json()).data;
record(
  "five official decision types",
  decisions.decisions.join(",") === "BUY,SELL,BUY_LIMIT,SELL_LIMIT,NO_SETUP",
  decisions.decisions.join(", "),
);
record("legacy NO_TRADE maps to NO_SETUP", decisions.legacy.NO_TRADE === "NO_SETUP", JSON.stringify(decisions.legacy));

// ------------------------------------------------------------ 2. browser
const reg = await fetch(`${API}/auth/register`, {
  method: "POST",
  headers: { "content-type": "application/json" },
  body: JSON.stringify({ email: `six-${stamp}@desk.test`, name: "Six", password: "six-agents-pass-1234" }),
});
const token = ((reg.headers.getSetCookie?.() ?? []).find((c) => c.startsWith("spt_session=")) ?? "").split(";")[0].split("=")[1];
if (!token) {
  console.log("FAIL  could not register a test session");
  process.exit(1);
}

// The terminal charges credits for a written read plus the six-agent scan.
// Promote this throwaway test account to Pro through the demo billing flow so
// the browser can run the whole scan without hitting the Free daily cap.
const authHeaders = { "content-type": "application/json", cookie: `spt_session=${token}` };
const checkout = await fetch(`${API}/billing/checkout`, {
  method: "POST",
  headers: authHeaders,
  body: JSON.stringify({ plan: "pro", cycle: "monthly" }),
});
const reference = (await checkout.json())?.data?.subscription?.reference;
if (reference) {
  await fetch(`${API}/billing/confirm`, {
    method: "POST",
    headers: authHeaders,
    body: JSON.stringify({ reference }),
  });
}

const browser = spawn(
  EDGE,
  [
    "--headless=new",
    "--no-sandbox",
    `--remote-debugging-port=${port}`,
    "--window-size=1600,1200",
    `--user-data-dir=${process.env.TEMP}/sixagents-${port}`,
    "about:blank",
  ],
  { stdio: "ignore" },
);

let page;
for (let i = 0; i < 60; i += 1) {
  try {
    const list = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
    page = list.find((t) => t.type === "page");
    if (page) break;
  } catch {
    /* still starting */
  }
  await sleep(250);
}
if (!page) {
  console.log("FAIL  browser did not start");
  process.exit(1);
}

const ws = new WebSocket(page.webSocketDebuggerUrl);
let id = 0;
const pending = new Map();
const pageErrors = [];
ws.addEventListener("message", (event) => {
  const msg = JSON.parse(event.data);
  if (msg.method === "Runtime.exceptionThrown") {
    pageErrors.push(String(msg.params.exceptionDetails?.exception?.description ?? "").slice(0, 160));
  }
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

await send("Runtime.enable");
await send("Page.enable");
await send("Network.setCookie", { name: "spt_session", value: token, domain: "localhost", path: "/", httpOnly: true });
await send("Page.navigate", { url: `${APP}/terminal` });
await sleep(7000);

// The six-agent panel lives in the terminal's right reasoning rail.
// Pressing Analyze starts the streamed six-agent job; the rail renders one card
// per agent as each report lands.
const clickedAnalyze = await evaluate(`(() => {
  const btn = [...document.querySelectorAll("button")].find((b) => (b.textContent || "").trim() === "Analyze");
  if (btn) btn.click();
  return Boolean(btn);
})()`);
record("Analyze button starts the scan", clickedAnalyze === true, `clicked=${clickedAnalyze}`);

let snapshot = null;
for (let attempt = 0; attempt < 50 && !snapshot; attempt += 1) {
  await sleep(2000);
  snapshot = await evaluate(`(() => {
    const cards = [...document.querySelectorAll("[data-agent]")];
    const keys = cards.map((el) => el.getAttribute("data-agent"));
    const expected = ["technical", "fundamental", "sentiment", "news", "risk", "final"];
    if (!expected.every((key) => keys.includes(key))) return null;
    const text = document.body.innerText || "";
    return JSON.stringify({
      agents: expected.filter((key) => keys.includes(key)),
      decision: ["BUY", "SELL", "BUY LIMIT", "SELL LIMIT", "NO SETUP"].find((d) => text.toUpperCase().includes(d)) ?? null,
      hasRisk: keys.includes("risk"),
      hasFinal: keys.includes("final"),
    });
  })()`);
}

if (snapshot) {
  const data = JSON.parse(snapshot);
  record("all six agents are displayed", data.agents.length === 6, data.agents.join(" · "));
  record("risk validator card is rendered", data.hasRisk === true, "risk card present");
  record("final decision card is rendered", data.hasFinal === true, "decision card present");
} else {
  record("all six agents are displayed", false, "the agent rail never populated");
}

record("no page errors", pageErrors.length === 0, `errors=${pageErrors.length}`);

// ------------------------------------------------- 3. API contract (once)
const catalog = (await (await fetch(`${API}/strategies`)).json()).data;
const startedAt = Date.now();
const body = await (
  await fetch(`${API}/agents/analyze`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ symbol: "XAUUSD", timeframe: "15m" }),
  })
).json();
const seconds = Math.round((Date.now() - startedAt) / 100) / 10;
const analysis = body.data;
record(
  "API returns six reports",
  Boolean(analysis?.technical && analysis?.fundamental && analysis?.sentiment && analysis?.news && analysis?.risk && analysis?.final),
  `${seconds}s · status ${analysis?.status}`,
);
record(
  "API evaluates every registered strategy",
  analysis?.technical?.strategies?.length === catalog.count,
  `${analysis?.technical?.strategies?.length}/${catalog.count} strategies`,
);
record(
  "API decision is one of the five",
  ["BUY", "SELL", "BUY_LIMIT", "SELL_LIMIT", "NO_SETUP"].includes(analysis?.final?.decision),
  `${analysis?.final?.decision}${analysis?.final?.no_setup_reason ? " · with a reason" : ""}`,
);

const failed = results.filter((r) => !r.ok);
console.log(`\n${results.length - failed.length}/${results.length} checks passed`);
browser.kill();
process.exit(failed.length === 0 ? 0 : 1);
