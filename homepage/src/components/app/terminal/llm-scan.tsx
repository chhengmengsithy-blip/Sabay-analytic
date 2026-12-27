"use client";

/**
 * Right rail: the LLM reasoning scanner, structured the way an analyst team works.
 *
 * Five desks report in order — Signal, Technical, Fundamentals, Sentiment, News —
 * each revealed one at a time with a real 820 ms beat, then the model writes the
 * synthesis. The numbers in every desk come from the same payloads the rest of the
 * terminal uses: nothing here is invented, and a desk with no data says so.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  Brain,
  Check,
  Clock,
  Globe2,
  Layers,
  LineChart,
  Loader2,
  Minus,
  Newspaper,
  Radar,
  ShieldCheck,
  Sparkles,
  Target,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { SignalBrief } from "@/components/app/terminal/signal-brief";
import s from "./llm-scan.module.css";
import { fmtPrice } from "@/lib/market";
import { isNoSetup } from "@/lib/analysis-types";
import type { AgentReport, AiRead, EconEvent, Reasoning, SixAgentOutcome } from "@/lib/analysis-types";

export type SentimentDesk = {
  fear_greed: { available: boolean; value: number | null; label: string; stale: boolean };
  volatility: { available: boolean; state: string; atr_pct: number | null };
  regime: { available: boolean; state: string };
  crypto_24h: { BTCUSDT: number | null; ETHUSDT: number | null };
};

type DeskKey =
  | "signal"
  | "technical"
  | "fundamentals"
  | "sentiment"
  | "news"
  | "structure"
  | "session"
  | "regime";


/** The UTC session bucket, the same one the market strip prints. */
function utcSession(ms: number): { label: string } {
  const hour = new Date(ms).getUTCHours();
  if (hour < 7) return { label: "Asia" };
  if (hour < 12) return { label: "London" };
  if (hour < 21) return { label: "New York" };
  return { label: "Late" };
}

function utcClock(ms: number): string {
  const d = new Date(ms);
  return `${String(d.getUTCHours()).padStart(2, "0")}:${String(d.getUTCMinutes()).padStart(2, "0")}`;
}

/** Keeps data pairs together: a separator or a price ratio never dangles. */
function tidyLine(line: string) {
  return line.replace(/ \/ /g, "\u00a0/\u00a0").replace(/ · /g, ", ");
}

/** A report line cut at a word boundary, never mid-word. */
function shortSummary(text: string, max = 150) {
  const clean = text.replace(/\s+/g, " ").trim();
  if (clean.length <= max) return clean;
  const cut = clean.slice(0, max);
  const at = cut.lastIndexOf(" ");
  return `${(at > max * 0.55 ? cut.slice(0, at) : cut).replace(/[,.;:]+$/, "")}…`;
}

const DESKS: {
  key: DeskKey;
  label: string;
  short: string;
  blurb: string;
  icon: typeof Brain;
  hue: string;
}[] = [
  { key: "signal", label: "Signal", short: "Signal", blurb: "desk decision · confidence · levels", icon: Target , hue: "#f0b90b" },
  { key: "technical", label: "Technical desk", short: "Technical", blurb: "trend · momentum · MACD · ATR · ICT", icon: LineChart , hue: "#4a9dff" },
  { key: "fundamentals", label: "Fundamentals desk", short: "Fundamentals", blurb: "macro · regime · dollar backdrop", icon: Globe2 , hue: "#8b6cf6" },
  { key: "sentiment", label: "Sentiment desk", short: "Sentiment", blurb: "fear & greed · crypto flows", icon: Radar , hue: "#ec5fa8" },
  { key: "news", label: "News desk", short: "News", blurb: "high-impact releases ahead", icon: Newspaper , hue: "#f97316" },
  { key: "structure", label: "Structure desk", short: "Structure", blurb: "BOS · CHoCH · zones · FVG", icon: Layers , hue: "#12b8b0" },
  { key: "session", label: "Session desk", short: "Session", blurb: "trading session · data freshness", icon: Clock , hue: "#f59e0b" },
  { key: "regime", label: "Regime desk", short: "Regime", blurb: "market regime · volatility · MTF", icon: Activity , hue: "#22c55e" },
];

/** Board order: the desks report in the order a trader reads them. */
const BOARD_ORDER: DeskKey[] = [
  "technical",
  "fundamentals",
  "structure",
  "session",
  "regime",
  "sentiment",
  "news",
  "signal",
];
const BOARD_DESKS = BOARD_ORDER.map((key) => DESKS.find((desk) => desk.key === key)!);

const REAL_AGENTS: { key: string; label: string; short: string; note: string; icon: typeof Brain }[] = [
  { key: "technical", label: "Technical analyst", short: "Technical", note: "22 strategies · structure · ICT/SMC", icon: LineChart },
  { key: "fundamental", label: "Fundamental analyst", short: "Fundamental", note: "calendar · macro regime", icon: Globe2 },
  { key: "sentiment", label: "Sentiment analyst", short: "Sentiment", note: "fear & greed · participation proxies", icon: Radar },
  { key: "news", label: "News analyst", short: "News", note: "headlines · scheduled releases", icon: Newspaper },
  { key: "risk", label: "Risk analyst", short: "Risk", note: "entry · stop · TP1/TP2 · R:R", icon: ShieldCheck },
  { key: "final", label: "Final decision", short: "Decision", note: "one of BUY / SELL / NO_SETUP", icon: Sparkles },
];

const STAGE_MS = 900;

/**
 * A model failure is an operational event, not a payload to parse: a JSON parse
 * error or a bare "Internal Server Error" is meaningful to an engineer only.
 * The rail states what happened in one plain sentence and keeps the raw detail
 * for the tooltip instead of wrapping it across the card.
 */
function friendlyModelError(message: string): { text: string; detail: string | null } {
  if (/unexpected token|is not valid json|internal server|socket hang up|failed to fetch|networkerror/i.test(message)) {
    return {
      text: "The model service did not return a valid answer. Run Analyze again to try once more.",
      detail: message,
    };
  }
  return { text: message, detail: null };
}

type Verdict = {
  text: string;
  meta: string;
  engine: "llm" | "fallback";
  /** Raw technical detail of a failure — shown on hover, never wrapped in the card. */
  detail?: string | null;
};

function until(ts: number, now: number) {
  const minutes = Math.round((ts - now) / 60_000);
  if (minutes <= 0) return "released";
  if (minutes < 60) return `in ${minutes}m`;
  const hours = Math.floor(minutes / 60);
  return hours < 24 ? `in ${hours}h ${minutes % 60}m` : `in ${Math.floor(hours / 24)}d ${hours % 24}h`;
}

/**
 * The model's answer in the desk's own vocabulary, reported up once it settles.
 *
 * The terminal needs all of it, not only the levels: a NO_SETUP has no levels but
 * is still an answer the trader must see, and a limit is only a limit when the
 * desk validated the level.
 */
export type AiVerdict = {
  decision: AiRead["decision"] | null;
  side: AiRead["side"] | null;
  order_type: AiRead["order_type"] | null;
  levels: AiRead["levels"];
  no_setup_reason?: string | null;
  awaiting?: string[];
};

export function LlmReasoning({
  symbol,
  timeframe,
  digits,
  reasoning,
  agents,
  agentsBusy,
  agentProgress,
  analyzing,
  scanToken,
  risk,
  sentiment,
  events,
  now,
  onAnalyze,
  onScanStateChange,
  onRead,
  memory,
  plan,
  wide,
}: {
  symbol: string;
  timeframe: string;
  digits: number;
  reasoning: Reasoning | null;
  agents: SixAgentOutcome | null;
  agentsBusy: boolean;
  /** Reports the server has already sent for this scan (one per agent). */
  agentProgress?: Partial<Record<"technical" | "fundamental" | "sentiment" | "news" | "risk" | "final", AgentReport>> | null;
  analyzing: boolean;
  scanToken: number;
  risk: string;
  sentiment: SentimentDesk | null;
  events: EconEvent[];
  now: number;
  onAnalyze: () => void;
  /**
   * Reports whether a model call is still in flight. The desk holds the published
   * signal until the whole scan — engines, agents and the written read — has
   * actually finished, and that flag lives here.
   */
  onScanStateChange?: (scanning: boolean) => void;
  /**
   * The model's own levels once the read has settled. A pending level the desk
   * validated is a real order, so the terminal needs it — not just the card.
   */
  onRead?: (verdict: AiVerdict | null) => void;
  /** Below the chart the read is a full-width board; beside it, a rail. */
  wide?: boolean;
  /** The read's plan: side, order type, levels. Rendered here, not under the chart. */
  plan?: {
    direction: string;
    entry: number;
    stop: number;
    tp1: number;
    tp2: number;
    tp3?: number | null;
    tp4?: number | null;
    tp5?: number | null;
    rr: number;
    confidence: number;
    order_type?: "MARKET" | "LIMIT" | "NONE";
    spot?: number | null;
  } | null;
  /** What the desk has measured about itself — shown, because the model reads it. */
  memory?: {
    stats: { closed: number; hits: number; hit_rate: number | null };
    demo: { closed: number };
    lessons: { statement: string; sample_size: number; validated: boolean }[];
  } | null;
}) {
  const [verdict, setVerdict] = useState<Verdict | null>(null);
  const [ai, setAi] = useState<AiRead | null>(null);
  const [asking, setAsking] = useState(false);
  const [briefOpen, setBriefOpen] = useState(false);
  // Off by default: the six-agent panel takes 12-30 s on free-tier models, the
  // single synthesis takes ~2 s. The trader chooses which wait to pay for.
  const [deep] = useState(false);
  const timers = useRef<number[]>([]);
  const askedFor = useRef("");
  const liveKey = useRef("");
  const inFlight = useRef<AbortController | null>(null);

  useEffect(() => () => inFlight.current?.abort(), []);

  // The read is reported upward only once it has settled — the same rule the card
  // follows. A level published mid-scan could be replaced a second later.
  const settledForRead = Boolean(ai?.available && ai.levels) && !asking;
  useEffect(() => {
    if (!onRead) return;
    onRead(
      settledForRead && ai
        ? {
            decision: ai.decision ?? null,
            side: ai.side ?? null,
            order_type: ai.order_type ?? ai.levels?.order_type ?? null,
            levels: ai.levels ?? null,
            no_setup_reason: ai.no_setup_reason ?? null,
            awaiting: ai.awaiting ?? [],
          }
        : null,
    );
  }, [ai, asking, settledForRead, onRead]);

  const clearTimers = useCallback(() => {
    timers.current.forEach((id) => window.clearTimeout(id));
    timers.current = [];
  }, []);

  // The rail reports what actually ran. Agents turn green as their own report
  // lands — never on a timer — so a slow model looks slow and a failed desk
  // shows its failure instead of pretending to be busy.
  const running = agentsBusy;

  // Changing chart cancels whatever the rail was doing: no stale animation, no
  // stale verdict, no answer from another instrument landing here late.
  useEffect(() => {
    liveKey.current = "";
    inFlight.current?.abort();
    setAsking(false);
    setAi(null);
    setVerdict(null);
    clearTimers();
  }, [symbol, timeframe, clearTimers]);

  const askTheModel = useCallback(
    async (read: Reasoning) => {
      const key = `${symbol}:${timeframe}:${read.computed_at}:${risk}:${deep ? "deep" : "fast"}`;
      liveKey.current = key;
      inFlight.current?.abort();
      const controller = new AbortController();
      inFlight.current = controller;
      setAsking(true);
      try {
        // The deep panel takes 12-40 s, longer than the web proxy keeps a request
        // open (measured: a 500 "socket hang up" at 30 s), so it runs as a job and
        // this poll is what makes the panel reachable from the browser at all.
        let body: { ok?: boolean; data?: unknown; error?: { message?: string } };
        if (deep) {
          const started = await fetch("/api/desk/markets/panel", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ symbol, timeframe, risk }),
            signal: controller.signal,
          });
          const start = await started.json();
          if (!start?.ok) throw new Error(start?.error?.message ?? "the panel did not start");
          const jobId = start.data.job_id as string;
          body = { ok: false };
          for (let attempt = 0; attempt < 90; attempt += 1) {
            await new Promise((resolve) => window.setTimeout(resolve, 1500));
            if (controller.signal.aborted) return;
            const polled = await fetch(`/api/desk/markets/panel/${jobId}`, { signal: controller.signal });
            const state = await polled.json();
            if (!state?.ok) throw new Error(state?.error?.message ?? "the panel job was lost");
            if (state.data.status === "failed") throw new Error(state.data.error ?? "the panel failed");
            if (state.data.status === "done") {
              body = { ok: true, data: { ai: state.data.ai } };
              break;
            }
          }
          if (!body.ok) throw new Error("the panel did not answer in 135s");
        } else {
          // One real desk read: 18 engines + macro + real headlines, then a model
          // call the backend gates. `/markets/ask` only answers questions; this
          // endpoint is the one that produces the read, so the news and macro
          // panels below are the model's own inputs, not a template.
          const response = await fetch("/api/desk/markets/analyze", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ symbol, timeframe, risk }),
            signal: controller.signal,
          });
          body = await response.json();
        }
        // The chart may have moved while the model was writing: drop the answer
        // rather than printing another instrument's verdict here.
        if (liveKey.current !== key) return;
        if (!body?.ok) throw new Error(body?.error?.message ?? "model unavailable");
        const data = body.data as { read?: Reasoning; ai: AiRead };
        setAi(data.ai);
        if (!data.ai.available) {
          setVerdict({
            text: data.ai.reason ?? "no AI read for this window",
            meta: "no model answer",
            engine: "fallback",
          });
        } else {
          setVerdict({
            text: data.ai.thesis,
            meta:
              data.ai.engine === "llm"
                ? `${data.ai.provider} · ${data.ai.model} · ${data.ai.elapsed_ms}ms · ${data.ai.context.engines_run} engines`
                : "deterministic fallback · model providers unavailable",
            engine: data.ai.engine,
          });
        }
      } catch (error) {
        if (controller.signal.aborted) return;
        if (liveKey.current !== key) return;
        const raw = error instanceof Error ? error.message : "The model did not answer.";
        const friendly = friendlyModelError(raw);
        setVerdict({
          text: friendly.text,
          meta: "request failed",
          detail: friendly.detail,
          engine: "fallback",
        });
      } finally {
        if (liveKey.current === key) setAsking(false);
      }
    },
    [symbol, timeframe, risk, deep],
  );

  useEffect(() => {
    if (!reasoning) {
      setAi(null);
      setVerdict(null);
      setAsking(false);
      return;
    }
    const key = `${symbol}:${timeframe}:${reasoning.computed_at}:${risk}:${deep ? "deep" : "fast"}`;
    if (askedFor.current === key) return;
    askedFor.current = key;
    void askTheModel(reasoning);
  }, [reasoning, symbol, timeframe, risk, deep, askTheModel]);

  const scanning = running || asking;
  // Nothing the model has written is shown while it is still working. A reasoning
  // line that lands mid-flight is a draft, and a reader sees it as the verdict —
  // the panel keeps its rail and its clock until the scan is actually over.
  const settled = !scanning && !analyzing && (Boolean(reasoning) || Boolean(agents));

  // Kept in sync with the rail so the chart can hide the card while this panel
  // still says "working".
  useEffect(() => {
    onScanStateChange?.(scanning);
    // Cleared on unmount: a panel closed mid-scan must not leave the desk waiting
    // for a report that can no longer arrive.
    return () => onScanStateChange?.(false);
  }, [scanning, onScanStateChange]);

  const decision = reasoning?.decision;
  const noTrade = !decision || isNoSetup(decision.direction);
  // The scan failed when it settled without a model answer: a request error or a
  // deterministic fallback. The header pill and the progress bar must say so —
  // a green "ready" over a failed synthesis read as "everything is fine".
  const scanFailed = settled && Boolean(verdict) && !ai?.available;
  // Real progress: the server reports each agent the moment it lands, so the
  // count and the bar follow reports that actually arrived — never a timer.
  const liveAgents = agentProgress ?? {};
  const analystKeys = ["technical", "fundamental", "sentiment", "news"] as const;
  const reportsLanded = REAL_AGENTS.filter((step) => {
    const key = step.key as "technical" | "fundamental" | "sentiment" | "news" | "risk" | "final";
    return Boolean(liveAgents[key] ?? agents?.[key]?.agent);
  }).length;
  const analystsAnswered = analystKeys.every((key) => Boolean(liveAgents[key] ?? agents?.[key]?.agent));
  const riskAnswered = Boolean(liveAgents.risk ?? agents?.risk?.agent);
  const barPercent =
    settled || scanFailed
      ? 100
      : running
        ? Math.round(8 + (reportsLanded / REAL_AGENTS.length) * 88)
        : asking
          ? 96
          : reasoning
            ? 100
            : 0;
  // The verdict leads the panel once the scan has settled: the model's side when
  // it answered, otherwise the engine's. One card, no hunting through desk rows.
  const rawSide = ai?.available ? ai.side : (decision?.direction ?? null);
  const verdictSide = rawSide ? rawSide.replace("_", " ").toUpperCase() : null;
  const verdictIsBuy = verdictSide === "BUY" || verdictSide === "LONG";
  const verdictIsSell = verdictSide === "SELL" || verdictSide === "SHORT";
  const verdictConfidence = ai?.available ? ai.confidence : decision ? decision.confidence / 100 : null;
  // A 0-45% read is a warning, not a green light: colour follows conviction.
  const weakVerdict = verdictConfidence != null && verdictConfidence < 0.45;
  // One tone for the whole verdict card, the same way the analyzer summary does
  // it: jade long, coral short, gold when the read is too weak to act on.
  const verdictTone = weakVerdict
    ? "var(--accent)"
    : verdictIsBuy
      ? "var(--d3-jade)"
      : verdictIsSell
        ? "var(--d3-coral)"
        : "var(--d3-text-3)";
  const verdictSoft = weakVerdict
    ? "var(--accent-soft)"
    : verdictIsBuy
      ? "var(--d3-jade-soft)"
      : verdictIsSell
        ? "var(--d3-coral-soft)"
        : "var(--d3-surface)";
  // The engine's own reason — trigger, higher-timeframe agreement, stop distance —
  // moved here from the strip under the chart so the whole read lives in one rail.
  const setupWhy = reasoning?.setup
    ? reasoning.setup.available
      ? [
          { label: "trigger", value: reasoning.setup.trigger ?? "structural" },
          ...(reasoning.setup.trigger_note
            ? [{ label: "note", value: reasoning.setup.trigger_note }]
            : []),
          ...(reasoning.setup.htf_trend ? [{ label: "htf", value: reasoning.setup.htf_trend }] : []),
          ...(reasoning.setup.stop_atr
            ? [{ label: "stop", value: `${reasoning.setup.stop_atr}×ATR` }]
            : []),
        ]
      : [{ label: "reason", value: reasoning.setup.reason ?? "no gated setup on this bar" }]
    : null;
  const setupOk = Boolean(reasoning?.setup?.available);
  // The real reasoning behind the read: the desk engine's own `main_reasons`
  // (why this trade or why none) plus the model's thesis when it answered. These
  // are the backend's actual sentences — nothing is generated in the browser.
  const engineReasons = (reasoning?.main_reasons ?? [])
    .map((line) => line.trim())
    .filter(Boolean)
    .slice(0, 6);
  const modelThesis = ai?.available && ai.engine === "llm" ? ai.thesis.trim() || null : null;
  const noSetupNote = ai?.available ? (ai.no_setup_reason ?? "").trim() || null : null;
  const awaiting = ai?.available
    ? (ai.awaiting ?? []).map((line) => line.trim()).filter(Boolean).slice(0, 6)
    : [];
  const caveats = Array.from(
    new Set(
      [...(decision?.warnings ?? []), ...(reasoning?.conflicts ?? [])]
        .map((line) => line.trim())
        .filter(Boolean),
    ),
  ).slice(0, 4);
  // the calendar feed can repeat a release across countries; one line each
  const nextEvents = (now ? events.filter((event) => event.ts > now) : [])
    .sort((a, b) => a.ts - b.ts)
    .filter(
      (event, index, all) =>
        all.findIndex((other) => (other.short || other.title) === (event.short || event.title)) === index,
    )
    .slice(0, 3);
  const fear = sentiment?.fear_greed;

  const newsLines = nextEvents.length
    ? nextEvents.map((event) => `${event.country} ${event.short || event.title} ${until(event.ts, now)}`)
    : ["no high-impact release in the window"];

  // When the six-agent report exists it is the source of truth for these desks;
  // the cheaper reasoning payload fills the gap while it is still running.
  const agentLine = (key: "technical" | "fundamental" | "sentiment" | "news" | "risk" | "final"): string[] => {
    const report = agents?.[key]?.agent;
    if (!report) return [];
    const head = report.status === "ok" ? report.summary : `${report.status}: ${report.error ?? "no report"}`;
    return head ? [head] : [];
  };
  const strategyNames = agents
    ? agents.technical.strategies
        .filter((row) => row.status === "CONFIRMED" || row.status === "DETECTED")
        .slice(0, 3)
        .map((row) => `${row.name} ${row.direction === "NEUTRAL" ? "" : row.direction.toLowerCase()} (${row.status.toLowerCase()})`)
    : [];

  // The model's own reads of the non-technical desks come first when it answered:
  // its news_read/macro_read are the LLM's reasoning about those desks. The feed
  // lines stay as the fallback, so a desk never shows a blank.
  const modelRead = ai?.available && ai.engine === "llm" ? ai : null;
  const deskLines: Record<DeskKey, string[]> = {
    signal: decision
      ? [
          `${decision.direction} · ${decision.confidence}% confidence · score ${decision.score > 0 ? "+" : ""}${decision.score.toFixed(1)}`,
          noTrade
            ? "no card: evidence under threshold"
            : `entry ${fmtPrice(decision.entry, digits)} · stop ${fmtPrice(decision.stop, digits)} · tp1 ${fmtPrice(decision.tp1, digits)} · tp2 ${fmtPrice(decision.tp2, digits)}${decision.tp3 != null ? ` · tp3 ${fmtPrice(decision.tp3, digits)}` : ""}${decision.tp4 != null ? ` · tp4 ${fmtPrice(decision.tp4, digits)}` : ""}${decision.tp5 != null ? ` · tp5 ${fmtPrice(decision.tp5, digits)}` : ""}`,
        ]
      : ["waiting for a read"],
    technical: [
      ...agentLine("technical"),
      ...(strategyNames.length ? strategyNames : []),
      ...(reasoning
        ? [
            ...reasoning.technical.slice(0, 3).map((item) => `${item.label}: ${item.value}`),
            ...reasoning.ict.summary.slice(0, 1).map((item) => `${item.label}: ${item.value}`),
          ]
        : agents
          ? []
          : ["waiting for bars"]),
    ],
    fundamentals: modelRead?.macro_read
      ? [modelRead.macro_read]
      : agentLine("fundamental").length
        ? agentLine("fundamental")
        : sentiment
          ? [
              `regime ${sentiment.regime.state.toLowerCase()} · volatility ${sentiment.volatility.state.toLowerCase()}`,
              sentiment.volatility.atr_pct != null
                ? `ATR ${sentiment.volatility.atr_pct.toFixed(2)}% of price`
                : "ATR unavailable",
            ]
          : ["macro feed unavailable"],
    sentiment: agentLine("sentiment").length
      ? agentLine("sentiment")
      : fear
        ? [
            fear.available ? `crypto fear & greed ${fear.value} · ${fear.label.toLowerCase()}` : "fear & greed unavailable",
            `BTC 24h ${sentiment?.crypto_24h.BTCUSDT?.toFixed(2) ?? "—"}% · ETH ${sentiment?.crypto_24h.ETHUSDT?.toFixed(2) ?? "—"}%`,
          ]
        : ["sentiment feed unavailable"],
    news: modelRead?.news_read
      ? [modelRead.news_read]
      : agentLine("news").length
        ? agentLine("news")
        : newsLines,
    structure: reasoning?.ict
      ? [
          ...reasoning.ict.summary.slice(0, 2).map((item) => `${item.label}: ${item.value}`),
          ...(reasoning.ict.raw.bos ? [`break of structure ${reasoning.ict.raw.bos}`] : []),
          ...(reasoning.ict.raw.choch ? [`change of character ${reasoning.ict.raw.choch}`] : []),
          ...(reasoning.ict.raw.zone ? [`price is in the ${reasoning.ict.raw.zone}`] : []),
          ...(typeof reasoning.ict.raw.range_position === "number"
            ? [`${Math.round(reasoning.ict.raw.range_position * 100)}% of the recent range`]
            : []),
          ...(reasoning.ict.raw.order_block
            ? [
                `${reasoning.ict.raw.order_block.kind.toLowerCase()} block ${fmtPrice(
                  reasoning.ict.raw.order_block.bottom,
                  digits,
                )} – ${fmtPrice(reasoning.ict.raw.order_block.top, digits)}${
                  reasoning.ict.raw.order_block.mitigated ? " · mitigated" : ""
                }`,
              ]
            : []),
          ...(reasoning.ict.raw.fvgs?.length ? [`${reasoning.ict.raw.fvgs.length} fair value gaps on the leg`] : []),
          ...(reasoning.ict.raw.liquidity_sweep ? [`liquidity sweep ${reasoning.ict.raw.liquidity_sweep}`] : []),
          ...(typeof reasoning.ict.raw.swing_high === "number" && typeof reasoning.ict.raw.swing_low === "number"
            ? [
                `swing range ${fmtPrice(reasoning.ict.raw.swing_low, digits)} – ${fmtPrice(
                  reasoning.ict.raw.swing_high,
                  digits,
                )}`,
              ]
            : []),
        ]
      : ["structures need a settled read"],
    session: [
      `${utcSession(now).label} session · ${utcClock(now)} UTC`,
      ...(reasoning?.freshness?.available
        ? [
            reasoning.freshness.market_closed
              ? "market closed"
              : `data ${reasoning.freshness.age_bars ?? 0} bars old${reasoning.freshness.stale ? " · stale" : ""}`,
          ]
        : []),
      ...(reasoning?.mtf?.length
        ? [reasoning.mtf.slice(0, 3).map((row) => `${row.timeframe} ${row.state}`).join(" · ")]
        : []),
    ],
    regime: sentiment
      ? [
          `regime ${sentiment.regime.state.toLowerCase()} · volatility ${sentiment.volatility.state.toLowerCase()}`,
          sentiment.volatility.atr_pct != null
            ? `ATR ${sentiment.volatility.atr_pct.toFixed(2)}% of price`
            : "ATR unavailable",
          ...(reasoning?.mtf_bias ? [`multi-timeframe bias ${reasoning.mtf_bias}`] : []),
        ]
      : ["regime feed unavailable"],
  };

  // Each desk card carries its own stance: the six agents report a direction,
  // the engine decision covers the signal desk, and a desk with no report yet
  // stays neutral rather than pretending to have an opinion.
  const agentDir = (key: "technical" | "fundamental" | "sentiment" | "news"): "BULLISH" | "BEARISH" | "NEUTRAL" | null => {
    return agents?.[key]?.agent?.direction ?? agents?.[key]?.bias ?? null;
  };
  const deskDirections: Record<DeskKey, "BULLISH" | "BEARISH" | "NEUTRAL" | null> = {
    signal: decision
      ? decision.direction === "BUY"
        ? "BULLISH"
        : decision.direction === "SELL"
          ? "BEARISH"
          : "NEUTRAL"
      : null,
    technical: agentDir("technical"),
    fundamentals: agentDir("fundamental"),
    sentiment: agentDir("sentiment"),
    news: agentDir("news"),
    structure: null,
    session: null,
    regime: null,
  };

  // How the stances split, so the header reads as a consensus at a glance.
  const deskTally = BOARD_DESKS.reduce(
    (acc, desk) => {
      const dir = deskDirections[desk.key];
      if (dir === "BULLISH") acc.bull += 1;
      else if (dir === "BEARISH") acc.bear += 1;
      else if (dir === "NEUTRAL") acc.flat += 1;
      return acc;
    },
    { bull: 0, bear: 0, flat: 0 },
  );

  return (
    <aside
      className={cn(
        "reason-rail app-enter relative flex w-full flex-col border-t border-[var(--d3-line)] bg-[var(--d3-surface)]",
        wide
          ? "flex-none pb-4 max-md:order-[9]"
          : "deck-scroll min-h-0 overflow-y-auto pb-1.5 md:h-full md:w-[330px] md:shrink-0 md:border-t-0 md:border-l lg:w-[352px] xl:w-[388px] 2xl:w-[416px]",
      )}
    >
      {/* ── header ─────────────────────────────────────────────── */}
      <header className="flex items-center gap-2.5 border-b border-[var(--d3-line)] px-3.5 py-3">
        <span
          className={cn(
            "relative grid h-8 w-8 shrink-0 place-items-center rounded-[10px] border border-[color-mix(in_srgb,var(--accent)_28%,transparent)] bg-[var(--accent-soft)] text-[var(--accent)]",
            (running || asking) && s.brainLive,
          )}
        >
          <Brain className="h-[16px] w-[16px]" strokeWidth={1.9} />
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="font-display text-[13.5px] leading-none font-semibold tracking-[-0.005em] text-[var(--d3-text)]">
            Desk reason
          </h2>
          <p className="mt-1.5 truncate font-mono text-[11px] tracking-[0.12em] text-[var(--d3-text-3)] uppercase">
            {running || asking
              ? "six desks · live"
              : scanFailed
                ? "model unavailable"
                : settled
                  ? "real reasons · levels · desks"
                  : "press analyze to start"}
          </p>
        </div>
        {running || asking || scanFailed || settled ? (
          <span
            className={cn(
              "flex shrink-0 items-center gap-1.5 rounded-full border px-2 py-[3px] font-mono text-[11px] tracking-[0.08em] whitespace-nowrap uppercase",
              running || asking
                ? "border-[color-mix(in_srgb,var(--accent)_40%,transparent)] bg-[var(--accent-soft)] text-[var(--accent)]"
                : scanFailed
                  ? "border-[color-mix(in_srgb,var(--bear)_40%,transparent)] bg-[var(--bear-soft)] text-[var(--bear)]"
                  : settled
                    ? "border-[color-mix(in_srgb,var(--bull)_32%,transparent)] bg-[var(--bull-soft)] text-[var(--bull)]"
                    : "border-[var(--d3-line-2)] text-[var(--d3-text-3)]",
            )}
          >
            <span className={cn("h-1.5 w-1.5 rounded-full bg-current", (running || asking) && s.pulseDot)} />
            {running ? "reading" : asking ? "writing" : scanFailed ? "failed" : "ready"}
          </span>
        ) : null}
      </header>

      {/* ── progress hairline ──────────────────────────────────── */}
      <div className={cn(s.track, "relative h-[3px] w-full shrink-0 overflow-hidden")}>
        <div
          className={cn(
            s.trackFill,
            "relative h-full transition-[width] duration-500 ease-out",
            scanFailed ? "bg-[var(--bear)]" : "bg-[var(--accent)]",
          )}
          style={{ width: `${barPercent}%` }}
        >
          {(running || asking) && !scanFailed ? <span aria-hidden className={s.progressSheen} /> : null}
        </div>
      </div>

      {/* ── context strip ──────────────────────────────────────── */}
      <div className="flex items-center gap-1.5 border-b border-[var(--d3-line)] px-3.5 py-2">
        <span className="font-mono text-[11px] tracking-[0.14em] text-[var(--d3-text-3)] uppercase">reading</span>
        <span className="rounded-md border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-1.5 py-[1px] font-mono text-[11px] text-[var(--d3-text)]">
          {symbol}
        </span>
        <span className="rounded-md border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-1.5 py-[1px] font-mono text-[11px] text-[var(--d3-text)]">
          {timeframe}
        </span>
        <span className="ml-auto inline-flex items-center gap-1 rounded-full border border-[var(--d3-line)] px-2 py-[2px] font-mono text-[11px] tracking-[0.08em] text-[var(--d3-text-3)] uppercase">
          <span className="h-1 w-1 rounded-full bg-current opacity-70" />
          {risk} risk
        </span>
      </div>

      {scanning ? (
        /* ── analyzing: a calm, ordered desk timeline ─────────── */
        <div className="px-3.5 pt-4 pb-5" role="status" aria-live="polite">
          {reasoning?.decision ? (
            <div className="mb-4 flex items-center gap-2.5 rounded-xl border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-3 py-2.5">
              <span className="grid h-7 w-7 shrink-0 place-items-center rounded-lg bg-[var(--accent-soft)] text-[var(--accent)]" aria-hidden>
                <Target className="h-[14px] w-[14px]" />
              </span>
              <div className="min-w-0 flex-1">
                <p className="font-mono text-[11px] tracking-[0.14em] text-[var(--d3-text-3)] uppercase">
                  engine read
                </p>
                <p className="mt-0.5 font-mono text-[11.5px] leading-snug text-[var(--d3-text)]">
                  <span
                    className={
                      reasoning.decision.direction === "BUY"
                        ? "text-[var(--bull)]"
                        : reasoning.decision.direction === "SELL"
                          ? "text-[var(--bear)]"
                          : "text-[var(--d3-text-2)]"
                    }
                  >
                    {reasoning.decision.direction === "BUY"
                      ? "▲ BUY"
                      : reasoning.decision.direction === "SELL"
                        ? "▼ SELL"
                        : "• NO TRADE"}
                  </span>{" "}
                  · {reasoning.decision.confidence}% confidence
                </p>
              </div>
            </div>
          ) : null}

          <div className="flex items-center gap-3">
            <span className={cn(s.scanPulse, "relative grid h-11 w-11 shrink-0 place-items-center")} aria-hidden>
              <span className="absolute inset-0 rounded-full border border-[color-mix(in_srgb,var(--accent)_30%,transparent)]" />
              <span className="absolute inset-[5px] rounded-full border border-[color-mix(in_srgb,var(--accent)_18%,transparent)]" />
              <Loader2 className="relative h-4 w-4 animate-spin text-[var(--accent)]" strokeWidth={2} />
            </span>
            <div className="min-w-0">
              <p className="font-display text-[16px] leading-tight font-semibold tracking-[-0.01em] text-[var(--d3-text)]">
                Analyzing {symbol}
              </p>
              <p className="mt-1 text-[12px] leading-relaxed text-[var(--d3-text-3)]">
                {reportsLanded} of {REAL_AGENTS.length} desks reported ·{" "}
                {agents ? "writing the verdict" : asking ? "synthesizing" : "live results"}
              </p>
            </div>
          </div>

          <ol className="mt-4 space-y-1">
            {REAL_AGENTS.map((step) => {
              const key = step.key as "technical" | "fundamental" | "sentiment" | "news" | "risk" | "final";
              const report = (liveAgents[key] ?? agents?.[key]?.agent) ?? null;
              const analyst = key === "technical" || key === "fundamental" || key === "sentiment" || key === "news";
              const active =
                !report &&
                running &&
                (analyst || (key === "risk" && analystsAnswered) || (key === "final" && riskAnswered));
              const ok = report?.status === "ok";
              const state = report ? (ok ? "done" : "failed") : active ? "active" : "queued";
              const Icon = step.icon;
              return (
                <li
                  key={step.key}
                  data-agent={step.key}
                  data-state={state}
                  className={cn(
                    "flex items-start gap-2.5 rounded-xl border px-2.5 py-2 transition-colors",
                    state === "active"
                      ? "border-[color-mix(in_srgb,var(--accent)_30%,transparent)] bg-[var(--accent-soft)]"
                      : "border-transparent",
                  )}
                >
                  <span
                    className={cn(
                      "mt-[1px] grid h-6 w-6 shrink-0 place-items-center rounded-lg border",
                      state === "done"
                        ? "border-[color-mix(in_srgb,var(--bull)_30%,transparent)] bg-[var(--bull-soft)] text-[var(--bull)]"
                        : state === "failed"
                          ? "border-[color-mix(in_srgb,var(--bear)_30%,transparent)] bg-[var(--bear-soft)] text-[var(--bear)]"
                          : state === "active"
                            ? "border-[color-mix(in_srgb,var(--accent)_35%,transparent)] bg-[var(--d3-surface)] text-[var(--accent)]"
                            : "border-[var(--d3-line)] text-[var(--d3-text-3)]",
                    )}
                    aria-hidden
                  >
                    {state === "done" ? (
                      <Check className="h-3 w-3" strokeWidth={2.6} />
                    ) : state === "active" ? (
                      <Loader2 className="h-3 w-3 animate-spin" strokeWidth={2.2} />
                    ) : state === "failed" ? (
                      <XIcon />
                    ) : (
                      <Icon className="h-3 w-3" strokeWidth={1.9} />
                    )}
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <p
                        className={cn(
                          "min-w-0 flex-1 truncate text-[12.5px] font-medium",
                          state === "queued" ? "text-[var(--d3-text-3)]" : "text-[var(--d3-text)]",
                        )}
                      >
                        {step.label}
                      </p>
                      {report ? (
                        <span
                          className={cn(
                            "shrink-0 font-mono text-[11px] tabular-nums",
                            ok
                              ? report.direction === "BULLISH"
                                ? "text-[var(--bull)]"
                                : report.direction === "BEARISH"
                                  ? "text-[var(--bear)]"
                                  : "text-[var(--d3-text-3)]"
                              : "text-[var(--bear)]",
                          )}
                        >
                          {ok
                            ? `${report.direction === "BULLISH" ? "▲" : report.direction === "BEARISH" ? "▼" : "•"} ${Math.round(report.confidence * 100)}%`
                            : report.status}
                        </span>
                      ) : active ? (
                        <span className="shrink-0 font-mono text-[11px] text-[var(--accent)]">working</span>
                      ) : (
                        <span className="shrink-0 font-mono text-[11px] text-[var(--d3-text-3)]">queued</span>
                      )}
                    </div>
                    <p className="mt-0.5 text-[11.5px] leading-snug text-[var(--d3-text-3)]">
                      {report?.summary ? shortSummary(report.summary, 120) : step.note}
                    </p>
                    {active ? <span aria-hidden className={cn(s.skel, "mt-2 block")} /> : null}
                  </div>
                </li>
              );
            })}
          </ol>
          <p className="mt-3 text-[11px] leading-relaxed text-[var(--d3-text-3)]">
            The desk waits for every read before it publishes a verdict.
          </p>
        </div>
      ) : (
        <div className={cn("shrink-0 pt-3 pb-4", wide ? "px-4" : "px-3.5")}>
          <div
            className="contents"
          >
          {settled && verdictSide ? (
            <div
              className="rounded-xl border p-3.5"
              style={{
                borderColor: `color-mix(in srgb, ${verdictTone} 26%, var(--d3-line))`,
                background: `linear-gradient(180deg, color-mix(in srgb, ${verdictTone} 7%, transparent), transparent 140px), var(--d3-surface-2)`,
              }}
            >
              <div className="flex items-start gap-3">
                <span
                  className="grid h-11 w-11 shrink-0 place-items-center rounded-xl"
                  style={{ background: verdictSoft, color: verdictTone }}
                  aria-hidden
                >
                  {verdictIsBuy ? (
                    <TrendingUp className="h-5 w-5" />
                  ) : verdictIsSell ? (
                    <TrendingDown className="h-5 w-5" />
                  ) : (
                    <Minus className="h-5 w-5" />
                  )}
                </span>

                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span
                      className="rounded-md px-2 py-1 font-mono text-[11px] font-semibold tracking-[0.08em] uppercase"
                      style={{ background: verdictSoft, color: verdictTone }}
                    >
                      {verdictIsBuy ? "▲ " : verdictIsSell ? "▼ " : "• "}
                      {verdictSide}
                    </span>
                    <span className="rounded-md border border-[var(--d3-line-2)] px-2 py-1 font-mono text-[11px] tracking-[0.06em] text-[var(--d3-text-2)] uppercase">
                      {ai?.available ? "model verdict" : "engine verdict"}
                    </span>
                    {weakVerdict ? (
                      <span className="rounded-md border border-[color-mix(in_srgb,var(--accent)_35%,transparent)] bg-[var(--accent-soft)] px-2 py-1 font-mono text-[11px] tracking-[0.06em] text-[var(--accent)] uppercase">
                        low conviction
                      </span>
                    ) : null}
                  </div>
                  <h3 className="mt-2.5 text-[19px] leading-tight font-semibold tracking-[-0.02em] text-[var(--d3-text)]">
                    {noTrade
                      ? "No trade-ready setup"
                      : weakVerdict
                        ? `${verdictSide} plan — waiting for confirmation`
                        : `${verdictSide} setup is trade-ready`}
                  </h3>
                </div>

                {verdictConfidence != null ? (
                  <div className="w-[64px] shrink-0 text-right">
                    <p className="font-mono text-[11px] tracking-[0.08em] text-[var(--d3-text-3)] uppercase">
                      conf.
                    </p>
                    <p className="mt-1 font-mono text-[18px] leading-none font-semibold tabular-nums text-[var(--d3-text)]">
                      {Math.round(verdictConfidence * 100)}%
                    </p>
                    <div className="mt-1.5 h-1 w-full overflow-hidden rounded-full bg-[var(--d3-line)]">
                      <div
                        className="h-full rounded-full"
                        style={{
                          width: `${Math.max(2, Math.min(100, Math.round(verdictConfidence * 100)))}%`,
                          background: verdictTone,
                          opacity: 0.8,
                        }}
                      />
                    </div>
                  </div>
                ) : null}
              </div>

              {decision && !ai?.available && !noTrade ? (
                <div className="mt-3 grid grid-cols-3 gap-px overflow-hidden rounded-lg border border-[var(--d3-line)] bg-[var(--d3-line)]">
                  {([
                    ["entry", decision.entry],
                    ["stop", decision.stop],
                    ["tp1", decision.tp1],
                    ["tp2", decision.tp2],
                    ...(decision.tp3 != null ? [["tp3", decision.tp3] as const] : []),
                    ...(decision.tp4 != null ? [["tp4", decision.tp4] as const] : []),
                    ...(decision.tp5 != null ? [["tp5", decision.tp5] as const] : []),
                  ] as const).map(([label, value]) => (
                    <div key={label} className="bg-[var(--d3-surface)] px-2 py-2">
                      <p className="font-mono text-[11px] tracking-[0.1em] text-[var(--d3-text-3)] uppercase">
                        {label}
                      </p>
                      <p
                        className={cn(
                          "mt-1 font-mono text-[13px] font-semibold tabular-nums",
                          label === "stop"
                            ? "text-[var(--d3-coral)]"
                            : label.startsWith("tp")
                              ? "text-[var(--d3-jade)]"
                              : "text-[var(--d3-text)]",
                        )}
                      >
                        {value ? fmtPrice(value, digits) : "—"}
                      </p>
                    </div>
                  ))}
                </div>
              ) : null}
            </div>
          ) : null}

          {settled && plan ? (
            <div className="mt-2.5 rounded-xl border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-3.5 py-3">
              <div className="flex flex-wrap items-center gap-1.5">
                <span
                  className={cn(
                    "flex items-center gap-1.5 rounded-md px-2 py-1 font-mono text-[11px] tracking-[0.1em] uppercase",
                    plan.direction === "BUY"
                      ? "bg-[var(--d3-jade-soft)] text-[var(--d3-jade)]"
                      : "bg-[var(--d3-coral-soft)] text-[var(--d3-coral)]",
                  )}
                >
                  {plan.direction === "BUY" ? "▲" : "▼"}{" "}
                  {plan.direction === "BUY" ? "LONG" : "SHORT"}
                  <span className="text-[var(--d3-text-3)]">{plan.confidence}%</span>
                </span>
                <span className="rounded border border-[var(--d3-line)] px-1.5 py-[2px] font-mono text-[11px] tracking-[0.08em] text-[var(--d3-text-3)] uppercase">
                  {plan.order_type === "LIMIT" ? "limit" : "market"}
                </span>
                {reasoning?.decision?.quality ? (
                  <span
                    className="rounded border px-1.5 py-[2px] font-mono text-[11px] tracking-[0.06em] uppercase"
                    style={{
                      color:
                        reasoning.decision.quality === "high"
                          ? "var(--d3-jade)"
                          : reasoning.decision.quality === "medium"
                            ? "var(--accent)"
                            : "var(--d3-coral)",
                      borderColor: "var(--d3-line)",
                    }}
                    title={reasoning.decision.tier_label ?? undefined}
                  >
                    {reasoning.decision.quality === "high"
                      ? "full gate"
                      : reasoning.decision.quality === "medium"
                        ? "partial gate"
                        : "weak gate"}
                  </span>
                ) : null}
                {reasoning?.decision?.grade || typeof reasoning?.decision?.strength === "number" ? (
                  <span className="rounded border border-[var(--d3-line)] px-1.5 py-[2px] font-mono text-[11px] text-[var(--d3-text-2)]">
                    {reasoning?.decision?.grade ? `grade ${reasoning.decision.grade}` : ""}
                    {typeof reasoning?.decision?.strength === "number"
                      ? `${reasoning?.decision?.grade ? " · " : ""}${Math.round(reasoning.decision.strength * 100)}/100`
                      : ""}
                  </span>
                ) : null}
                {reasoning?.htf?.available ? (
                  <span
                    className="rounded border border-[var(--d3-line)] px-1.5 py-[2px] font-mono text-[11px] tracking-[0.06em] uppercase"
                    style={{
                      color:
                        reasoning.htf.agreement === "confirms"
                          ? "var(--d3-jade)"
                          : reasoning.htf.agreement === "conflicts"
                            ? "var(--d3-coral)"
                            : "var(--d3-text-3)",
                    }}
                    title={reasoning.htf.summary ?? undefined}
                  >
                    {reasoning.htf.timeframe} {reasoning.htf.agreement}
                  </span>
                ) : null}
                {plan.order_type === "LIMIT" && typeof plan.spot === "number" && plan.spot > 0 ? (
                  <span
                    className="font-mono text-[11px] tabular-nums text-[var(--accent)]"
                    title={`Last price ${fmtPrice(plan.spot, digits)} — the limit fills when price trades back to the entry`}
                  >
                    wait {Math.abs(((plan.entry - plan.spot) / plan.spot) * 100).toFixed(2)}%
                  </span>
                ) : null}
              </div>
              <dl className="mt-2.5 grid grid-cols-2 gap-x-3 gap-y-1.5">
                {(
                  [
                    ["entry", plan.entry],
                    ["stop", plan.stop],
                    ["tp1", plan.tp1],
                    ["tp2", plan.tp2],
                    ...(plan.tp3 != null ? [["tp3", plan.tp3]] : []),
                    ...(plan.tp4 != null ? [["tp4", plan.tp4]] : []),
                    ...(plan.tp5 != null ? [["tp5", plan.tp5]] : []),
                  ] as [string, number][]
                ).map(([label, value]) => (
                  <div key={label} className="flex items-baseline justify-between gap-2">
                    <dt className="font-mono text-[11px] tracking-[0.1em] text-[var(--d3-text-3)] uppercase">
                      {label}
                    </dt>
                    <dd className="font-mono text-[12px] tabular-nums text-[var(--d3-text)]">
                      {fmtPrice(value, digits)}
                    </dd>
                  </div>
                ))}
                <div className="flex items-baseline justify-between gap-2">
                  <dt className="font-mono text-[11px] tracking-[0.1em] text-[var(--d3-text-3)] uppercase">
                    r:r
                  </dt>
                  <dd className="font-mono text-[12px] tabular-nums text-[var(--d3-text)]">1:{plan.rr}</dd>
                </div>
              </dl>
            </div>
          ) : null}

          {settled && reasoning ? (
            <div className="mt-2.5 overflow-hidden rounded-2xl border border-[var(--d3-line)] bg-[var(--d3-surface-2)]">
              <div className="flex items-center gap-2.5 border-b border-[var(--d3-line)] px-3.5 py-2.5">
                <span
                  className="grid h-7 w-7 shrink-0 place-items-center rounded-lg border border-[color-mix(in_srgb,var(--accent)_30%,transparent)] bg-[var(--accent-soft)] text-[var(--accent)]"
                  aria-hidden
                >
                  <Brain className="h-[14px] w-[14px]" strokeWidth={2} />
                </span>
                <div className="min-w-0 flex-1">
                  <p className="font-display text-[13.5px] leading-none font-semibold tracking-[-0.005em] text-[var(--d3-text)]">
                    Real reason
                  </p>
                  <p className="mt-1 truncate font-mono text-[10px] leading-none tracking-[0.12em] text-[var(--d3-text-3)] uppercase">
                    {modelThesis
                      ? `model thesis · ${ai?.provider ?? "llm"}${ai?.model ? ` / ${ai.model}` : ""}`
                      : "engine reasoning"}
                  </p>
                </div>
                <span
                  className="shrink-0 rounded-full border px-2 py-[3px] font-mono text-[10px] tracking-[0.08em] uppercase"
                  style={{
                    color: setupOk ? "var(--d3-jade)" : "var(--accent)",
                    borderColor: setupOk
                      ? "color-mix(in srgb, var(--d3-jade) 32%, transparent)"
                      : "color-mix(in srgb, var(--accent) 32%, transparent)",
                    background: setupOk ? "var(--d3-jade-soft)" : "var(--accent-soft)",
                  }}
                >
                  {setupOk ? "gate open" : "gate closed"}
                </span>
              </div>

              <div className="space-y-3 px-3.5 py-3">
                {modelThesis ? (
                  <blockquote
                    className="relative overflow-hidden rounded-xl border px-3.5 py-3"
                    style={{
                      borderColor: "color-mix(in srgb, var(--accent) 26%, var(--d3-line))",
                      background:
                        "linear-gradient(135deg, color-mix(in srgb, var(--accent) 10%, transparent), transparent 72%), var(--d3-surface)",
                    }}
                  >
                    <span
                      aria-hidden
                      className="absolute inset-y-3 left-0 w-[2px] rounded-r-full bg-[var(--accent)]"
                    />
                    <p className="text-[13px] leading-[1.7] text-[var(--d3-text)]">{modelThesis}</p>
                    <p className="mt-2 flex flex-wrap items-center gap-x-2 gap-y-0.5 font-mono text-[10px] tracking-[0.08em] text-[var(--d3-text-3)] uppercase">
                      <span className="text-[var(--accent)]">model read</span>
                      <span aria-hidden>·</span>
                      <span>
                        {ai?.provider ?? "llm"}
                        {ai?.model ? ` ${ai.model}` : ""}
                      </span>
                      {typeof ai?.elapsed_ms === "number" ? (
                        <>
                          <span aria-hidden>·</span>
                          <span>{ai.elapsed_ms}ms</span>
                        </>
                      ) : null}
                      {ai?.context?.engines_run ? (
                        <>
                          <span aria-hidden>·</span>
                          <span>{ai.context.engines_run} engines</span>
                        </>
                      ) : null}
                    </p>
                  </blockquote>
                ) : null}

                {noSetupNote ? (
                  <div className="rounded-xl border border-[color-mix(in_srgb,var(--accent)_30%,transparent)] bg-[var(--accent-soft)] px-3.5 py-2.5">
                    <p className="font-mono text-[10px] tracking-[0.14em] text-[var(--accent)] uppercase">
                      Why no trade
                    </p>
                    <p className="mt-1.5 text-[12.5px] leading-relaxed text-[var(--d3-text)]">
                      {noSetupNote}
                    </p>
                  </div>
                ) : null}

                {engineReasons.length ? (
                  <div>
                    <p className="font-mono text-[10px] tracking-[0.14em] text-[var(--d3-text-3)] uppercase">
                      Engine reasons
                    </p>
                    <ol className="mt-2 space-y-1.5">
                      {engineReasons.map((reason, index) => (
                        <li key={index} className="flex gap-2.5">
                          <span className="mt-[1px] grid h-[18px] w-[18px] shrink-0 place-items-center rounded-md border border-[color-mix(in_srgb,var(--accent)_32%,transparent)] bg-[var(--accent-soft)] font-mono text-[9.5px] leading-none text-[var(--accent)]">
                            {index + 1}
                          </span>
                          <span className="min-w-0 flex-1 text-[12.5px] leading-[1.55] text-[var(--d3-text-2)]">
                            {reason}
                          </span>
                        </li>
                      ))}
                    </ol>
                  </div>
                ) : setupWhy ? (
                  <dl className="space-y-1.5">
                    {setupWhy.map((fact) => (
                      <div key={fact.label} className="flex gap-2.5">
                        <dt className="w-[52px] shrink-0 pt-[3px] font-mono text-[10px] tracking-[0.1em] text-[var(--d3-text-3)] uppercase">
                          {fact.label}
                        </dt>
                        <dd className="min-w-0 flex-1 text-[12.5px] leading-relaxed text-[var(--d3-text-2)]">
                          {fact.value}
                        </dd>
                      </div>
                    ))}
                  </dl>
                ) : null}

                {setupWhy && engineReasons.length ? (
                  <div className="flex flex-wrap gap-1.5 border-t border-[var(--d3-line)] pt-2.5">
                    {setupWhy.map((fact) => (
                      <span
                        key={fact.label}
                        className="inline-flex min-w-0 items-center gap-1.5 rounded-md border border-[var(--d3-line)] bg-[var(--d3-surface)] px-2 py-1 text-[11px] text-[var(--d3-text-2)]"
                        title={fact.value}
                      >
                        <span className="font-mono text-[9.5px] tracking-[0.1em] text-[var(--d3-text-3)] uppercase">
                          {fact.label}
                        </span>
                        <span className="max-w-[260px] truncate">{fact.value}</span>
                      </span>
                    ))}
                  </div>
                ) : null}

                {awaiting.length ? (
                  <div className="rounded-xl border border-[var(--d3-line)] bg-[var(--d3-surface)] px-3 py-2.5">
                    <p className="font-mono text-[10px] tracking-[0.14em] text-[var(--d3-text-3)] uppercase">
                      Waiting for
                    </p>
                    <ul className="mt-1.5 flex flex-wrap gap-1.5">
                      {awaiting.map((item, index) => (
                        <li
                          key={index}
                          className="rounded-md border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-2 py-1 text-[11.5px] leading-snug text-[var(--d3-text-2)]"
                        >
                          {item}
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}

                {caveats.length ? (
                  <div className="rounded-xl border border-[color-mix(in_srgb,var(--accent)_24%,transparent)] bg-[color-mix(in_srgb,var(--accent)_7%,transparent)] px-3 py-2.5">
                    <p className="font-mono text-[10px] tracking-[0.14em] text-[var(--accent)] uppercase">
                      Caveats
                    </p>
                    <ul className="mt-1.5 space-y-1">
                      {caveats.map((line, index) => (
                        <li
                          key={index}
                          className="flex gap-1.5 text-[12px] leading-snug text-[var(--d3-text-2)]"
                        >
                          <span
                            aria-hidden
                            className="mt-[0.55em] h-1 w-1 shrink-0 rounded-full bg-[var(--accent)]"
                          />
                          <span>{line}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </div>
            </div>
          ) : null}

          </div>

          {settled && verdict && !asking && !modelThesis ? (
            <div
              className={cn(
                "mt-2.5 rounded-xl border bg-[var(--d3-surface-2)] px-3.5 py-3",
                scanFailed
                  ? "border-[color-mix(in_srgb,var(--bear)_22%,transparent)]"
                  : "border-[var(--d3-line)]",
              )}
            >
              <p className="font-mono text-[11px] tracking-[0.14em] text-[var(--d3-text-3)] uppercase">
                {scanFailed ? "Model unavailable" : "Desk rules read"}
              </p>
              <p
                className={cn(
                  "mt-2 text-[13px] leading-[1.7] text-[var(--d3-text-2)]",
                  wide && "max-w-[72ch]",
                )}
              >
                {verdict.text}
              </p>
            </div>
          ) : null}

          {settled && reasoning ? (
            <section className="mt-4">
              <button
                type="button"
                onClick={() => setBriefOpen((open) => !open)}
                aria-expanded={briefOpen}
                className="flex w-full items-baseline justify-between rounded-lg px-1 py-1 text-left transition-colors hover:bg-[var(--d3-surface-2)]"
              >
                <span className="font-mono text-[11px] tracking-[0.14em] text-[var(--d3-text-2)] uppercase">
                  Signal brief
                </span>
                <span className="font-mono text-[11px] text-[var(--d3-text-3)]">
                  {briefOpen ? "hide" : "4 sheets"}
                </span>
              </button>
              <div
                className={cn(
                  "mt-2 overflow-hidden rounded-xl border border-[var(--d3-line)]",
                  briefOpen ? "block" : "hidden",
                )}
              >
                <SignalBrief reasoning={reasoning} digits={digits} stacked />
              </div>
            </section>
          ) : null}

          {reasoning || agents ? (
            <section className="mt-4">
              <div className="mb-2 flex items-center justify-between px-1">
                <span className="font-mono text-[11px] tracking-[0.16em] text-[var(--d3-text-3)] uppercase">
                  Desk reports
                </span>
                <span className="flex items-center gap-1.5 font-mono text-[11px] tabular-nums">
                  {deskTally.bull ? <span className="text-[var(--d3-jade)]">{deskTally.bull}▲</span> : null}
                  {deskTally.bear ? <span className="text-[var(--d3-coral)]">{deskTally.bear}▼</span> : null}
                  {deskTally.flat ? <span className="text-[var(--d3-text-3)]">{deskTally.flat}•</span> : null}
                </span>
              </div>
              {deskTally.bull + deskTally.bear + deskTally.flat > 0 ? (
                <div
                  className="mb-2.5 flex h-[3px] gap-[2px] overflow-hidden rounded-full px-1"
                  aria-hidden
                >
                  {deskTally.bull ? (
                    <span className="h-full rounded-full bg-[var(--d3-jade)]" style={{ flex: deskTally.bull }} />
                  ) : null}
                  {deskTally.flat ? (
                    <span
                      className="h-full rounded-full bg-[var(--d3-line-2)]"
                      style={{ flex: deskTally.flat }}
                    />
                  ) : null}
                  {deskTally.bear ? (
                    <span className="h-full rounded-full bg-[var(--d3-coral)]" style={{ flex: deskTally.bear }} />
                  ) : null}
                </div>
              ) : null}
              <div
                className={
                  wide
                    ? "grid gap-2 sm:grid-cols-2 2xl:grid-cols-4"
                    : "space-y-2"
                }
              >
                {BOARD_DESKS.map((desk) => {
                  const dir = deskDirections[desk.key];
                  const Icon = desk.icon;
                  const lines = (settled ? deskLines[desk.key] : []).slice(0, 6).map(tidyLine);
                  const [lead, second, ...rest] = lines;
                  const hue = desk.hue;
                  const ink = `color-mix(in srgb, ${hue} 66%, #0b1016)`;
                  const isBull = dir === "BULLISH";
                  const isBear = dir === "BEARISH";
                  const stanceColor = isBull
                    ? "var(--d3-jade)"
                    : isBear
                      ? "var(--d3-coral)"
                      : dir === "NEUTRAL"
                        ? "color-mix(in srgb, var(--d3-text-3) 70%, transparent)"
                        : hue;
                  return (
                    <article
                      key={desk.key}
                      data-desk={desk.key}
                      data-dir={dir ?? "NEUTRAL"}
                      className="relative overflow-hidden rounded-[14px] border px-3 pt-2.5 pb-3 transition-shadow duration-300 hover:shadow-[0_10px_28px_-18px_rgba(0,0,0,0.45)]"
                      style={{
                        background: `linear-gradient(140deg, color-mix(in srgb, ${hue} 16%, var(--d3-surface)), var(--d3-surface-2) 70%)`,
                        borderColor: `color-mix(in srgb, ${hue} 30%, transparent)`,
                      }}
                    >
                      <span
                        aria-hidden
                        className="pointer-events-none absolute -top-10 -right-8 h-24 w-24 rounded-full"
                        style={{
                          background: `radial-gradient(circle, color-mix(in srgb, ${hue} 32%, transparent), transparent 68%)`,
                        }}
                      />

                      <div className="relative flex items-center gap-2.5">
                        <span
                          className="grid h-[28px] w-[28px] shrink-0 place-items-center rounded-[10px] text-white"
                          style={{
                            background: `linear-gradient(140deg, ${hue}, color-mix(in srgb, ${hue} 52%, #0b1016))`,
                            boxShadow: `0 6px 14px -8px ${hue}`,
                          }}
                          aria-hidden
                        >
                          <Icon className="h-[14px] w-[14px]" strokeWidth={2} />
                        </span>
                        <h3 className="min-w-0 flex-1 truncate font-display text-[13px] leading-none font-semibold tracking-[-0.005em] text-[var(--d3-text)]">
                          {desk.label}
                        </h3>
                        {dir ? (
                          <span
                            className="shrink-0 rounded-full px-2 py-[3px] font-mono text-[11px] leading-none tracking-[0.07em] uppercase"
                            style={
                              isBull || isBear
                                ? { background: stanceColor, color: "#08120c" }
                                : {
                                    color: "var(--d3-text-3)",
                                    background: "color-mix(in srgb, var(--d3-text-3) 10%, transparent)",
                                  }
                            }
                          >
                            {isBull ? "▲ bull" : isBear ? "▼ bear" : "• flat"}
                          </span>
                        ) : null}
                      </div>

                      {lead ? (
                        <div className="relative mt-2.5">
                          <p className="text-[12.5px] leading-[1.6] font-medium text-[var(--d3-text)]">{lead}</p>
                          {second ? (
                            <p className="mt-1 flex gap-1.5 text-[12.5px] leading-[1.6] text-[var(--d3-text-2)]">
                              <span
                                aria-hidden
                                className="mt-[0.62em] h-[4px] w-[4px] shrink-0 rounded-full"
                                style={{ background: hue }}
                              />
                              <span>{second}</span>
                            </p>
                          ) : null}
                        </div>
                      ) : (
                        <p className="relative mt-2.5 text-[12.5px] leading-[1.6] text-[var(--d3-text-3)]">
                          No read from this desk for this window.
                        </p>
                      )}

                      {rest.length ? (
                        <details className="group relative mt-2.5 border-t border-dashed pt-2" style={{ borderColor: `color-mix(in srgb, ${hue} 26%, transparent)` }}>
                          <summary
                            className="flex cursor-pointer list-none items-center gap-1.5 font-mono text-[11px] tracking-[0.1em] uppercase select-none [&::-webkit-details-marker]:hidden"
                            style={{ color: ink }}
                          >
                            <span className="transition-transform duration-200 group-open:rotate-90">›</span>
                            <span className="group-open:hidden">{rest.length} more</span>
                            <span className="hidden group-open:inline">hide</span>
                          </summary>
                          <ul className="mt-2 space-y-1.5">
                            {rest.map((line, index) => (
                              <li
                                key={index}
                                className="flex gap-2 text-[12.5px] leading-[1.6] text-[var(--d3-text-2)]"
                              >
                                <span
                                  aria-hidden
                                  className="mt-[0.62em] h-[4px] w-[4px] shrink-0 rounded-full"
                                  style={{ background: hue }}
                                />
                                <span>{line}</span>
                              </li>
                            ))}
                          </ul>
                        </details>
                      ) : null}
                    </article>
                  );
                })}
              </div>
            </section>
          ) : null}
        </div>
      )}

      {!reasoning && !running && !asking ? (
        <div className="px-3.5 pb-4">
          <div className="relative overflow-hidden rounded-2xl border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-4 py-4">
            <div
              aria-hidden
              className="pointer-events-none absolute inset-x-5 top-0 h-px bg-gradient-to-r from-transparent via-[color-mix(in_srgb,var(--accent)_55%,transparent)] to-transparent"
            />
            <span className="grid h-10 w-10 place-items-center rounded-xl border border-[color-mix(in_srgb,var(--accent)_25%,transparent)] bg-[var(--accent-soft)] text-[var(--accent)]">
              <Sparkles className="h-[18px] w-[18px]" strokeWidth={1.9} />
            </span>
            <p className="mt-3 font-display text-[17px] leading-tight font-semibold tracking-[-0.01em] text-[var(--d3-text)]">
              No read on this chart yet
            </p>
            <p className="mt-1.5 text-[12.5px] leading-relaxed text-[var(--d3-text-2)]">
              Six desks read the same closed candles, then one verdict comes out with its levels attached.
            </p>
            <ul className="mt-3.5 space-y-1.5 border-t border-[var(--d3-line)] pt-3">
              {REAL_AGENTS.slice(0, 4).map((agent) => (
                <li key={agent.key} className="flex items-center gap-2 text-[11.5px] text-[var(--d3-text-2)]">
                  <span aria-hidden className="h-1 w-1 shrink-0 rounded-full bg-[var(--accent)]" />
                  <span className="font-medium text-[var(--d3-text)]">{agent.short}</span>
                  <span className="truncate text-[var(--d3-text-3)]">{agent.note}</span>
                </li>
              ))}
            </ul>
            <p className="mt-3 text-[11.5px] leading-relaxed text-[var(--d3-text-3)]">
              Press <span className="font-medium text-[var(--accent)]">Analyze</span> under the chart to start.
            </p>
          </div>
        </div>
      ) : null}

      {reasoning || memory ? (
        <footer className="mt-auto shrink-0 border-t border-[var(--d3-line)] px-3.5 pt-2 pb-2.5">
          {memory ? (
            <p
              className="mb-1 truncate font-mono text-[11px] text-[var(--d3-text-3)]"
              title={
                memory.lessons.length
                  ? memory.lessons.map((lesson) => `• ${lesson.statement} [n=${lesson.sample_size}]`).join("\n")
                  : `No closed live reads on this pair yet, so the model is given no memory. ${memory.demo.closed} demo rows exist and are excluded.`
              }
            >
              memory · {memory.stats.closed} live read{memory.stats.closed === 1 ? "" : "s"}
              {memory.stats.hit_rate != null ? ` · ${Math.round(memory.stats.hit_rate * 100)}% TP1` : ""}
              {memory.lessons.length ? ` · ${memory.lessons.length} lesson${memory.lessons.length === 1 ? "" : "s"}` : ""}
              {memory.demo.closed ? ` · ${memory.demo.closed} demo excluded` : ""}
            </p>
          ) : null}
          <p className="truncate font-mono text-[11px] text-[var(--d3-text-3)]">
            {reasoning
              ? `${reasoning.sources.engine} · ${reasoning.bars} closed bars · analysis, not advice`
              : "No read on this chart yet"}
          </p>
        </footer>
      ) : null}
    </aside>
  );
}

/** Small failure mark used in the analyzing timeline. */
function XIcon() {
  return (
    <svg viewBox="0 0 12 12" className="h-3 w-3" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
      <path d="M3 3l6 6M9 3L3 9" strokeLinecap="round" />
    </svg>
  );
}
