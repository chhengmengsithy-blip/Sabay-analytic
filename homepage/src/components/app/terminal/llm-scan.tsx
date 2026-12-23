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
  Brain,
  Check,
  Globe2,
  LineChart,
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
import s from "./llm-scan.module.css";
import { fmtPrice } from "@/lib/market";
import { WinterGlobe } from "@/components/festive/winter-globe";
import { isNoSetup } from "@/lib/analysis-types";
import type { AgentReport, AiRead, EconEvent, Reasoning, SixAgentOutcome } from "@/lib/analysis-types";

export type SentimentDesk = {
  fear_greed: { available: boolean; value: number | null; label: string; stale: boolean };
  volatility: { available: boolean; state: string; atr_pct: number | null };
  regime: { available: boolean; state: string };
  crypto_24h: { BTCUSDT: number | null; ETHUSDT: number | null };
};

type DeskKey = "signal" | "technical" | "fundamentals" | "sentiment" | "news";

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

const DESKS: { key: DeskKey; label: string; short: string; blurb: string; icon: typeof Brain }[] = [
  { key: "signal", label: "Signal", short: "Signal", blurb: "desk decision · confidence · levels", icon: Target },
  { key: "technical", label: "Technical analyst", short: "Technical", blurb: "trend · momentum · MACD · ATR · ICT", icon: LineChart },
  { key: "fundamentals", label: "Fundamentals analyst", short: "Fundamentals", blurb: "regime · volatility · dollar backdrop", icon: Globe2 },
  { key: "sentiment", label: "Sentiment analyst", short: "Sentiment", blurb: "fear & greed · crypto flows", icon: Radar },
  { key: "news", label: "News analyst", short: "News", blurb: "high-impact releases ahead", icon: Newspaper },
];

/** Board order: Technical | Fundamentals, Sentiment | News, then the Signal. */
const BOARD_DESKS = [
  ...DESKS.filter((desk) => desk.key !== "signal"),
  ...DESKS.filter((desk) => desk.key === "signal"),
];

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
  };

  return (
    <aside className="app-enter deck-scroll relative flex min-h-0 w-full flex-col overflow-y-auto border-t border-[#f2f5f9]/[0.10] bg-[#141a26] pb-1.5 lg:h-full lg:w-[340px] lg:shrink-0 lg:border-t-0 lg:border-l xl:w-[392px] 2xl:w-[430px]">
      <header className="flex items-center gap-2.5 border-b border-[#f2f5f9]/[0.08] px-3 py-3">
        <span
          className={cn(
            "relative grid h-8 w-8 shrink-0 place-items-center rounded-[10px] border border-[#f0b90b]/25 bg-gradient-to-b from-[#f0b90b]/[0.20] to-[#f0b90b]/[0.04] text-[#ffd75e]",
            (running || asking) && s.brainLive,
          )}
        >
          <Brain className="h-[17px] w-[17px]" />
        </span>
        <div className="min-w-0">
          <h2 className="font-mono text-[11px] font-semibold tracking-[0.16em] text-[#ffd75e] uppercase">LLM reasoning</h2>
          <p className="mt-0.5 truncate font-mono text-[9px] tracking-[0.14em] text-[#9aa6b5] uppercase">
            {running || asking
              ? "six desks · live"
              : scanFailed
                ? "model unavailable"
                : settled
                  ? "read settled"
                  : "press analyze to start"}
          </p>
        </div>
        {running || asking || reasoning ? (
          <span
            className={cn(
              "ml-auto flex shrink-0 items-center gap-1.5 rounded-full border px-2 py-[3px] font-mono text-[10px] tracking-[0.10em] whitespace-nowrap uppercase",
              running || asking
                ? "border-[#f0b90b]/40 bg-[#f0b90b]/10 text-[#fbd34d]"
                : scanFailed
                  ? "border-[#f6465d]/40 bg-[#f6465d]/10 text-[#ff6b7d]"
                  : settled
                    ? "border-[#0ecb81]/30 bg-[#0ecb81]/10 text-[#0ecb81]"
                    : "border-[#f2f5f9]/20 text-[#8d99a6]",
            )}
          >
            <span className={cn("h-1.5 w-1.5 rounded-full bg-current", (running || asking) && s.pulseDot)} />
            {running ? "agents running" : asking ? "writing verdict" : scanFailed ? "model failed" : "ready"}
          </span>
        ) : null}
      </header>

      <div className={cn(s.track, "relative h-[4px] w-full overflow-hidden")}>
        <div
          className={cn(
            s.trackFill,
            "relative h-full transition-[width] duration-500 ease-out",
            scanFailed ? "bg-[#f6465d]" : "bg-gradient-to-r from-[#f0b90b] via-[#f0b90b] to-[#C9A96B]",
          )}
          style={{
            width: `${barPercent}%`,
          }}
        >
          {(running || asking) && !scanFailed ? <span aria-hidden className={s.progressSheen} /> : null}
        </div>
      </div>

      <div className="flex items-center gap-1.5 border-b border-[#f2f5f9]/[0.07] px-3 py-2">
        <span className="font-mono text-[9px] tracking-[0.18em] text-[#9aa6b5] uppercase">context</span>
        <span className="rounded-md border border-[#f2f5f9]/[0.09] bg-[#f2f5f9]/[0.05] px-1.5 py-[1px] font-mono text-[10px] tracking-[0.03em] text-[#e4e9ef]">
          {symbol}
        </span>
        <span className="rounded-md border border-[#f2f5f9]/[0.09] bg-[#f2f5f9]/[0.05] px-1.5 py-[1px] font-mono text-[10px] tracking-[0.03em] text-[#e4e9ef]">
          {timeframe}
        </span>
        <span className="ml-auto inline-flex items-center gap-1 rounded-full border border-[#f2f5f9]/[0.14] px-2 py-[2px] font-mono text-[9px] tracking-[0.12em] text-[#c2c9d2] uppercase">
          <span className="h-1 w-1 rounded-full bg-current opacity-60" />
          {risk} risk
        </span>
      </div>

      {scanning ? (
        <div className="pt-4 pb-5">
          {reasoning?.decision ? (
            <div className={cn(s.liveSignal, "mx-3.5 mb-4 flex items-center gap-2.5")}>
              <span className={s.liveSignalLogo} aria-hidden>
                <Target className="h-[15px] w-[15px]" />
              </span>
              <div className="min-w-0 flex-1">
                <p className="font-mono text-[9px] tracking-[0.16em] text-[#9aa6b5] uppercase">
                  signal · engine read {noTrade ? "" : "· live"}
                </p>
                <p className="mt-0.5 font-mono text-[11.5px] leading-snug text-[#f2f5f9]">
                  <span
                    className={
                      reasoning.decision.direction === "BUY"
                        ? "text-[#25dca0]"
                        : reasoning.decision.direction === "SELL"
                          ? "text-[#ff6b7d]"
                          : "text-[#e4e9ef]"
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
                <p className="mt-0.5 font-mono text-[10px] leading-snug text-[#9aa6b5]">
                  {noTrade
                    ? "no card · waiting for a clean setup"
                    : `entry ${fmtPrice(reasoning.decision.entry, digits)} · stop ${fmtPrice(reasoning.decision.stop, digits)}`}
                </p>
              </div>
            </div>
          ) : null}
          <div className="flex flex-col items-center px-3.5 text-center">
            <span className={cn(s.orbit, "grid h-[78px] w-[78px] place-items-center")} aria-hidden>
              <span className={s.orbitGlow} />
              <span className={s.orbitRing} />
              <span className={s.orbitRing2} />
              <span className="relative grid h-9 w-9 place-items-center rounded-xl bg-gradient-to-b from-[#ffd75e] to-[#d29606] text-[#191c22] shadow-[0_12px_26px_-12px_rgba(240,185,11,0.85)]">
                <Brain className="h-[18px] w-[18px]" />
              </span>
            </span>
            <p className="mt-3 font-display text-[16px] font-bold tracking-[-0.01em] text-[#f2f5f9]">
              LLMs are analyzing
            </p>
            <p className="mt-1 font-mono text-[11px] leading-relaxed text-[#9aa6b5]">
              {agents
                ? "six agents answered · writing the verdict"
                : running
                  ? `running the six desks on ${symbol} ${timeframe}`
                  : asking
                    ? "writing the verdict from the desk reads"
                    : `running the six desks on ${symbol} ${timeframe}`}
            </p>
            <p className={cn(s.scanChip, "mt-2.5 inline-flex items-center gap-1.5")} aria-live="polite">
              <span className={s.pulseDot}>
                <span className={cn(s.scanChipDot, "block h-1.5 w-1.5 rounded-full")} />
              </span>
              {reportsLanded} of {REAL_AGENTS.length} desks answered ·{" "}
              {agents
                ? "synthesizing"
                : running
                  ? analystsAnswered
                    ? riskAnswered
                      ? "final decision"
                      : "risk check"
                    : "live results"
                  : asking
                    ? "writing the verdict"
                    : "reading"}
            </p>
          </div>

          <ul className={cn(s.scanGrid, "mt-5 px-3.5")}>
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
                <li key={step.key} data-agent={step.key} data-state={state} className={s.scanCard}>
                  <div className="flex items-center gap-2">
                    <span className={s.scanLogo}>
                      <Icon className="h-4 w-4" />
                      {report ? (
                        <span className={s.scanBadge} data-bad={ok ? undefined : "true"}>
                          {ok ? <Check className="h-2.5 w-2.5" /> : "!"}
                        </span>
                      ) : null}
                    </span>
                    {report ? (
                      <span
                        className={s.scanPct}
                        data-dir={ok ? report.direction : undefined}
                        data-bad={ok ? undefined : "true"}
                      >
                        {ok
                          ? `${report.direction === "BULLISH" ? "▲" : report.direction === "BEARISH" ? "▼" : "•"} ${Math.round(report.confidence * 100)}%`
                          : report.status}
                      </span>
                    ) : active ? (
                      <span className={s.scanWorking}>working</span>
                    ) : (
                      <span className={s.scanQueued}>queued</span>
                    )}
                  </div>
                  <p className={s.scanTitle}>{step.short}</p>
                  <p className={s.scanNote}>
                    {report?.summary ? shortSummary(report.summary) : tidyLine(step.note)}
                  </p>
                  {active ? <span aria-hidden className={cn(s.skel, "mt-2 block")} /> : null}
                </li>
              );
            })}
          </ul>
        </div>
      ) : (
      <div className="shrink-0 px-3.5 pt-3 pb-4">
        {settled && verdictSide ? (
          <div
            className={cn(
              "relative overflow-hidden rounded-2xl border bg-gradient-to-b p-3.5",
              weakVerdict
                ? "border-[#f5c542]/25 from-[#1e1b10] to-[#1a2129]"
                : verdictIsBuy
                  ? "border-[#0ecb81]/25 from-[#131c19] to-[#1a2129]"
                  : verdictIsSell
                    ? "border-[#f6465d]/25 from-[#1d1618] to-[#1a2129]"
                    : "border-[#f2f5f9]/[0.10] from-[#191d22] to-[#1c222c]",
            )}
          >
            <div
              aria-hidden
              className={cn(
                "pointer-events-none absolute inset-x-5 top-0 h-px bg-gradient-to-r",
                weakVerdict
                  ? "from-transparent via-[#f5c542]/60 to-transparent"
                  : verdictIsBuy
                    ? "from-transparent via-[#0ecb81]/70 to-transparent"
                    : verdictIsSell
                      ? "from-transparent via-[#f6465d]/70 to-transparent"
                      : "from-transparent via-[#f0b90b]/40 to-transparent",
              )}
            />
            <div
              aria-hidden
              className={cn(
                "pointer-events-none absolute -top-12 -right-10 h-32 w-32 rounded-full blur-3xl",
                weakVerdict
                  ? "bg-[#f5c542]/[0.10]"
                  : verdictIsBuy
                    ? "bg-[#0ecb81]/[0.16]"
                    : verdictIsSell
                      ? "bg-[#f6465d]/[0.16]"
                      : "bg-[#f0b90b]/[0.10]",
              )}
            />
            <div className="relative flex items-center gap-3">
              <span className="relative grid h-[58px] w-[58px] shrink-0 place-items-center">
                <svg viewBox="0 0 44 44" aria-hidden className="absolute inset-0 h-full w-full -rotate-90">
                  <circle cx="22" cy="22" r="19" fill="none" stroke="rgba(242,245,249,0.09)" strokeWidth="3" />
                  {verdictConfidence != null ? (
                    <circle
                      cx="22"
                      cy="22"
                      r="19"
                      fill="none"
                      strokeWidth="3"
                      strokeLinecap="round"
                      stroke={weakVerdict ? "#f5c542" : verdictIsBuy ? "#0ecb81" : verdictIsSell ? "#f6465d" : "#98a3b0"}
                      strokeDasharray={`${Math.max(3, Math.min(100, Math.round(verdictConfidence * 100))) * 1.194} 119.4`}
                      className={s.ringArc}
                    />
                  ) : null}
                </svg>
                <span
                  className={cn(
                    "grid h-8 w-8 place-items-center rounded-full",
                    weakVerdict
                      ? "bg-[#f5c542]/[0.14] text-[#f5c542]"
                      : verdictIsBuy
                        ? "bg-[#0ecb81]/[0.16] text-[#25dca0]"
                        : verdictIsSell
                          ? "bg-[#f6465d]/[0.16] text-[#ff6b7d]"
                          : "bg-[#f2f5f9]/[0.08] text-[#ccd3db]",
                  )}
                >
                  {verdictIsBuy ? (
                    <TrendingUp className="h-4 w-4" />
                  ) : verdictIsSell ? (
                    <TrendingDown className="h-4 w-4" />
                  ) : (
                    <Minus className="h-4 w-4" />
                  )}
                </span>
              </span>
              <div className="min-w-0">
                <p className="font-mono text-[9px] tracking-[0.18em] text-[#9aa6b5] uppercase">
                  {ai?.available ? "model read" : "engine read"}
                </p>
                <p
                  className={cn(
                    "mt-1 font-display text-[24px] leading-none font-extrabold tracking-[-0.025em]",
                    weakVerdict
                      ? "text-[#f5c542]"
                      : verdictIsBuy
                        ? "text-[#25dca0]"
                        : verdictIsSell
                          ? "text-[#ff6b7d]"
                          : "text-[#e4e9ef]",
                  )}
                >
                  {verdictSide}
                </p>
                {weakVerdict ? (
                  <span className="mt-1.5 inline-flex items-center rounded-full border border-[#f5c542]/35 bg-[#f5c542]/[0.08] px-1.5 py-[1px] font-mono text-[9px] tracking-[0.1em] text-[#f5c542] uppercase">
                    low conviction
                  </span>
                ) : null}
              </div>
              {verdictConfidence != null ? (
                <div className="ml-auto text-right">
                  <p
                    className="font-display text-[24px] leading-none font-extrabold tabular-nums text-[#f2f5f9]"
                  >
                    {Math.round(verdictConfidence * 100)}
                    <span className="ml-[1px] text-[13px] font-semibold">%</span>
                  </p>
                  <p className="mt-1 font-mono text-[9px] tracking-[0.14em] text-[#9aa6b5] uppercase">confidence</p>
                </div>
              ) : null}
            </div>
            {decision && !ai?.available && !noTrade ? (
              // Levels only mean something when a card exists: on NO TRADE the
              // engine fills them with the current price, which read as a bug.
              <div className="relative mt-3.5 grid grid-cols-3 gap-px overflow-hidden rounded-xl border border-[#f2f5f9]/[0.08] bg-[#f2f5f9]/[0.06]">
                {([
                  ["entry", decision.entry],
                  ["stop", decision.stop],
                  ["tp1", decision.tp1],
                  ["tp2", decision.tp2],
                  ...(decision.tp3 != null ? [["tp3", decision.tp3] as const] : []),
                  ...(decision.tp4 != null ? [["tp4", decision.tp4] as const] : []),
                  ...(decision.tp5 != null ? [["tp5", decision.tp5] as const] : []),
                ] as const).map(([label, value]) => (
                  <div key={label} className="bg-[#1b212b] px-1.5 py-2 text-center">
                    <p className="font-mono text-[9px] tracking-[0.14em] text-[#7c8794] uppercase">{label}</p>
                    <p className="mt-1 font-mono text-[11px] tabular-nums text-[#e4e9ef]">
                      {value ? fmtPrice(value, digits) : "—"}
                    </p>
                  </div>
                ))}
              </div>
            ) : null}
          </div>
        ) : null}
        {/* WHY — the model's written reason, directly under the verdict. This is
            the answer to "why", and it deserves the second slot, not the seventh.
            When the model failed, the card says so instead of dressing a failure
            up as a read. */}
        {settled && verdict && !asking ? (
          <div
            className={cn(
              "mx-3 mt-2.5 rounded-xl border border-l-2 bg-[#f2f5f9]/[0.02] px-2.5 py-2",
              scanFailed ? "border-[#f6465d]/25 border-l-[#f6465d]" : "border-[#f2f5f9]/[0.09] border-l-[#fbd34d]",
            )}
          >
            <p className="font-mono text-[10px] tracking-[0.16em] text-[#7c8794] uppercase">
              {scanFailed ? "Model unavailable" : "Why · the model's read"}
            </p>
            <p className="mt-1.5 text-[12.5px] leading-[1.65] text-[#d3d8ce]">{verdict.text}</p>
          </div>
        ) : null}

        {reasoning || agents ? (
        <div className={cn(s.deskGrid, "mt-2.5")}>
          {BOARD_DESKS.map((desk) => {
            const dir = deskDirections[desk.key];
            const Icon = desk.icon;
            const lines = settled ? deskLines[desk.key] : [];
            return (
              <article
                key={desk.key}
                data-desk={desk.key}
                data-dir={dir ?? "NEUTRAL"}
                className={cn(s.deskCard, desk.key === "signal" && s.deskWide)}
              >
                <div className={s.deskHead}>
                  <span className={s.logo} aria-hidden>
                    <Icon className="h-[18px] w-[18px]" strokeWidth={2.1} />
                  </span>
                  {dir ? (
                    <span className={s.deskChip}>
                      <span className={s.deskArrow} aria-hidden>
                        {dir === "BULLISH" ? "▲" : dir === "BEARISH" ? "▼" : "•"}
                      </span>
                      {dir === "NEUTRAL" ? "flat" : dir.toLowerCase()}
                    </span>
                  ) : null}
                </div>
                {/* Each box is signed by its desk: the coloured mark, the desk's
                    name, then the reasoning it wrote on this chart. */}
                <h3 className={s.deskTitle}>{desk.short}</h3>
                {lines.length ? (
                  <ul className={s.deskLines}>
                    {lines.map((line, lineIndex) => (
                      <li key={line} data-first={lineIndex === 0 ? "true" : undefined}>
                        <span className={s.deskBullet} aria-hidden>
                          ›
                        </span>
                        <span>{tidyLine(line)}</span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className={s.deskBlurb}>no read from this desk</p>
                )}
              </article>
            );
          })}
        </div>
        ) : null}
      </div>
      )}

      {!reasoning && !running && !asking ? (
        <div className="relative mx-3.5 mb-3 shrink-0 overflow-hidden rounded-2xl border border-[#f2f5f9]/[0.09] bg-gradient-to-b from-[#2b3440] to-[#1e242e] p-4">
          <div aria-hidden className="pointer-events-none absolute inset-x-5 top-0 h-px bg-gradient-to-r from-transparent via-[#f0b90b]/40 to-transparent" />
          <p className="font-mono text-[10px] tracking-[0.18em] text-[var(--text-2)] uppercase">awaiting a read</p>
          <p className="mt-1.5 font-display text-[17px] leading-tight font-bold tracking-[-0.01em] text-[var(--text-1)]">
            No read on this chart yet.
          </p>
          {/* Tokens, not hexes: this card sits in the desk shell, which has a
              light theme, and a near-white literal measured 1.2:1 there. */}
          <p className="mt-1.5 text-[13px] leading-relaxed text-[var(--text-2)]">
            Five desks read the same closed candles — technical, fundamentals, sentiment, news — then one verdict
            comes out with its levels attached.
          </p>
          <div className={cn(s.miniRow, "mt-3.5")} aria-hidden>
            {DESKS.map((desk) => {
              const Icon = desk.icon;
              return (
                <span key={desk.key} data-desk={desk.key} className={s.miniLogo}>
                  <Icon className="h-[15px] w-[15px]" strokeWidth={2.2} />
                </span>
              );
            })}
          </div>
          <p className="mt-3 font-mono text-[11px] tracking-[0.04em] text-[var(--text-3)]">
            Press <span className="text-[#f0b90b]">Analyze</span> or <span className="text-[#f0b90b]">Best setup</span>{" "}
            under the chart.
          </p>
        </div>
      ) : null}

      {/* the winter quiet: shown only while no read is running, so it never
          competes with the live board or a verdict */}
      {!reasoning && !running && !asking ? (
        <div
          data-winter-item
          className="flex min-h-[170px] flex-1 flex-col items-center justify-center px-5 pt-1 pb-3 text-center"
        >
          <WinterGlobe className="w-[188px] max-w-full" />
          <p className="mt-1 font-mono text-[10px] tracking-[0.18em] text-[#8d99a6] uppercase">
            Happy holidays from the desk
          </p>
          <p className="mt-1.5 max-w-[27ch] text-[12.5px] leading-relaxed text-[#9aa6b5]">
            Snow on the sill, six desks standing by.
          </p>
        </div>
      ) : null}

      <div className="pointer-events-none absolute inset-x-0 bottom-0 h-7 bg-gradient-to-t from-[#141a26] to-transparent" />

      {reasoning || memory ? (
        <footer className="mt-auto shrink-0 border-t border-[#f2f5f9]/[0.09] px-3.5 pt-2 pb-2.5">
          {/* Self-learning, stated plainly: the same numbers the model is handed.
              Demo rows are named and excluded — they never teach. */}
          {memory ? (
            <p
              className="mb-1 truncate font-mono text-[11px] text-[#9aa6b5]"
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
          <p className="truncate font-mono text-[11px] text-[#9aa6b5]">
            {reasoning ? `${reasoning.sources.engine} · ${reasoning.bars} closed bars · no advice` : "no read on this chart yet"}
          </p>
        </footer>
      ) : null}
    </aside>
  );
}
