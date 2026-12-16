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
  Sparkles,
  Target,
  TrendingDown,
  TrendingUp,
  Users,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { fmtPrice } from "@/lib/market";
import type { AiRead, EconEvent, Panel, Reasoning, SixAgentOutcome } from "@/lib/analysis-types";

export type SentimentDesk = {
  fear_greed: { available: boolean; value: number | null; label: string; stale: boolean };
  volatility: { available: boolean; state: string; atr_pct: number | null };
  regime: { available: boolean; state: string };
  crypto_24h: { BTCUSDT: number | null; ETHUSDT: number | null };
};

type DeskKey = "signal" | "technical" | "fundamentals" | "sentiment" | "news";

const DESKS: { key: DeskKey; label: string; blurb: string; icon: typeof Brain }[] = [
  { key: "signal", label: "Signal", blurb: "desk decision · confidence · levels", icon: Target },
  { key: "technical", label: "Technical analyst", blurb: "trend · momentum · MACD · ATR · ICT", icon: LineChart },
  { key: "fundamentals", label: "Fundamentals analyst", blurb: "regime · volatility · dollar backdrop", icon: Globe2 },
  { key: "sentiment", label: "Sentiment analyst", blurb: "fear & greed · crypto flows", icon: Radar },
  { key: "news", label: "News analyst", blurb: "high-impact releases ahead", icon: Newspaper },
];

/**
 * Per-direction card styling. A desk is a box tinted by its own stance — jade
 * for bullish, rose for bearish, warm graphite for neutral — so the five desks
 * read as five opinions, not five identical rows.
 */
const DIR_STYLES = {
  BULLISH: {
    border: "border-[#0ecb81]/25",
    cardBg: "bg-[#0ecb81]/[0.06]",
    chip: "bg-[#0ecb81]/[0.14] text-[#25dca0]",
    icon: "bg-[#0ecb81]/[0.12] text-[#25dca0]",
    label: "text-[#b5e6d3]",
  },
  BEARISH: {
    border: "border-[#f6465d]/25",
    cardBg: "bg-[#f6465d]/[0.06]",
    chip: "bg-[#f6465d]/[0.14] text-[#ff6b7d]",
    icon: "bg-[#f6465d]/[0.12] text-[#ff6b7d]",
    label: "text-[#f6c3c8]",
  },
  NEUTRAL: {
    border: "border-[#fafafa]/[0.09]",
    cardBg: "bg-[#111413]",
    chip: "bg-[#fafafa]/[0.07] text-[#a6b1bd]",
    icon: "bg-[#fafafa]/[0.07] text-[#a6b1bd]",
    label: "text-[#ccd3db]",
  },
} as const;

const REAL_AGENTS = [
  { key: "technical", label: "Technical analyst", note: "22 strategies · structure · ICT/SMC" },
  { key: "fundamental", label: "Fundamental analyst", note: "calendar · macro regime" },
  { key: "sentiment", label: "Sentiment analyst", note: "fear & greed · participation proxies" },
  { key: "news", label: "News analyst", note: "headlines · scheduled releases" },
  { key: "risk", label: "Risk analyst", note: "entry · stop · TP1/TP2 · R:R" },
  { key: "final", label: "Final decision", note: "one of BUY / SELL / NO_SETUP" },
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
      text: "The model service did not return a valid answer. It usually recovers on a retry.",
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

const ROLE_LABEL: Record<string, string> = {
  chart_analyst: "chart",
  technical_analyst: "technical",
  ict_analyst: "ICT",
  structure_analyst: "structure",
  macro_analyst: "macro",
  news_analyst: "news",
  fundamental_analyst: "fundamental",
  sentiment_analyst: "sentiment",
  risk_analyst: "risk",
  critic: "critic",
  decision_maker: "decision",
};

/** The five analysts, the final decision and the risk gate's verdict. */
function PanelBlock({ panel, elapsed }: { panel: Panel; elapsed: number }) {
  const findings = panel.specialists ?? [];
  const answered = findings.filter((finding) => finding.status === "ok").length;
  const bull = findings.filter((finding) => finding.direction === "bullish").length;
  const bear = findings.filter((finding) => finding.direction === "bearish").length;
  const flat = findings.filter((finding) => finding.direction === "neutral").length;
  return (
    <div className="space-y-1 border-t border-[#fafafa]/[0.09] pt-1.5">
      <p className="flex items-center gap-1.5 whitespace-nowrap font-mono text-[11px] tracking-[0.10em] text-[#a1a1aa] uppercase">
        <Users className="h-2.5 w-2.5 shrink-0" /> 9 desks
        <span className="text-[#9aa6b5]">{answered}/{findings.length}</span>
        <span className="ml-auto normal-case tracking-normal text-[#9aa6b5]">
          {bull}▲ {bear}▼ {flat}– · {Math.round(elapsed / 100) / 10}s
        </span>
      </p>
      <ul className="space-y-[2px]">
        {findings.map((finding) => (
          <li key={finding.role} className="flex gap-1.5 font-mono text-[11px] leading-relaxed">
            <span className="w-[58px] shrink-0 text-[#9aa6b5]">{ROLE_LABEL[finding.role] ?? finding.role}</span>
            <span
              className={cn(
                "w-[40px] shrink-0 uppercase",
                finding.direction === "bullish"
                  ? "text-[#0ecb81]"
                  : finding.direction === "bearish"
                    ? "text-[#f6465d]"
                    : "text-[#9aa6b5]",
              )}
            >
              {finding.direction === "unknown" ? "—" : finding.direction.slice(0, 4)}
            </span>
            <span className="shrink-0 tabular-nums text-[#a1a1aa]">
              {finding.status === "ok" ? `${Math.round(finding.confidence * 100)}%` : finding.status}
            </span>
            <span className="min-w-0 text-[#9aa6b5]">
              {finding.summary.length > 88 ? `${finding.summary.slice(0, 88)}…` : finding.summary}
            </span>
          </li>
        ))}
      </ul>
      {panel.critique?.summary ? (
        <p className="font-mono text-[11px] leading-relaxed text-[#eec163]">
          critic: {panel.critique.summary.slice(0, 150)}
        </p>
      ) : null}
      {panel.decision ? (
        <p className="font-mono text-[11px] leading-relaxed text-[#a1a1aa]">
          gate: {panel.decision.status}
          {panel.decision.issues.length
            ? ` · ${panel.decision.issues.map((issue) => issue.code).join(", ")}`
            : ` · ${panel.decision.evidence_checked.length} refs checked`}
        </p>
      ) : null}
    </div>
  );
}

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
  const [deep, setDeep] = useState(false);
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

  // The five-way answer, spelled out. A fallback read has no decision of its own,
  // so it reports the coarse side rather than inventing a limit.
  const aiDecision = ai?.available ? ai.decision : undefined;
  const aiReadSide: "BUY" | "SELL" | "LIMIT" | "NONE" | null = aiDecision
    ? aiDecision === "BUY" || aiDecision === "SELL"
      ? aiDecision
      : aiDecision === "NO_SETUP"
        ? "NONE"
        : "LIMIT"
    : ai?.available
      ? ai.side === "BUY"
        ? "BUY"
        : ai.side === "SELL"
          ? "SELL"
          : "NONE"
      : null;
  const aiReadLabel =
    aiDecision === "BUY_LIMIT"
      ? "BUY LIMIT"
      : aiDecision === "SELL_LIMIT"
        ? "SELL LIMIT"
        : aiDecision === "NO_SETUP"
          ? "NO SETUP"
          : aiDecision ?? (aiReadSide === "BUY" ? "BUY" : aiReadSide === "SELL" ? "SELL" : "NO SETUP");

  const clearTimers = useCallback(() => {
    timers.current.forEach((id) => window.clearTimeout(id));
    timers.current = [];
  }, []);

  // The rail reports what actually ran. Steps advance on real events — the
  // deterministic read landing, then the six-agent response — never on a timer,
  // so a slow model looks slow and a missing agent looks missing.
  const running = agentsBusy;
  const stepIndex = agents ? REAL_AGENTS.length + 1 : reasoning ? 1 : 0;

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

  // Retry the synthesis after a failure without waiting for a new full scan:
  // the ask-for key is cleared so the effect below fires again.
  const retrySynthesis = useCallback(() => {
    askedFor.current = "";
    if (reasoning) void askTheModel(reasoning);
  }, [reasoning, askTheModel]);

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
  const noTrade = !decision || decision.direction === "NO TRADE";
  // The scan failed when it settled without a model answer: a request error or a
  // deterministic fallback. The header pill and the progress bar must say so —
  // a green "ready" over a failed synthesis read as "everything is fine".
  const scanFailed = settled && Boolean(verdict) && !ai?.available;
  // The verdict leads the panel once the scan has settled: the model's side when
  // it answered, otherwise the engine's. One card, no hunting through desk rows.
  const rawSide = ai?.available ? ai.side : (decision?.direction ?? null);
  const verdictSide = rawSide ? rawSide.replace("_", " ").toUpperCase() : null;
  const verdictIsBuy = verdictSide === "BUY" || verdictSide === "LONG";
  const verdictIsSell = verdictSide === "SELL" || verdictSide === "SHORT";
  const verdictConfidence = ai?.available ? ai.confidence : decision ? decision.confidence / 100 : null;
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

  const deskLines: Record<DeskKey, string[]> = {
    signal: decision
      ? [
          `${decision.direction} · ${decision.confidence}% confidence · score ${decision.score > 0 ? "+" : ""}${decision.score.toFixed(1)}`,
          noTrade
            ? "no card: evidence under threshold"
            : `entry ${fmtPrice(decision.entry, digits)} · stop ${fmtPrice(decision.stop, digits)} · tp1 ${fmtPrice(decision.tp1, digits)}`,
        ]
      : ["waiting for a read"],
    technical: [
      ...agentLine("technical"),
      ...(strategyNames.length ? strategyNames : []),
      ...(reasoning
        ? reasoning.technical.slice(0, 2).map((item) => `${item.label}: ${item.value}`)
        : agents
          ? []
          : ["waiting for bars"]),
    ],
    fundamentals: agentLine("fundamental").length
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
    news: agentLine("news").length ? agentLine("news") : newsLines,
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
    <aside className="app-enter deck-scroll relative flex h-full min-h-0 w-[300px] shrink-0 flex-col overflow-y-auto border-l border-[#fafafa]/[0.10] bg-[#17171b] pb-1.5">
      <header className="flex items-center gap-2 border-b border-[#fafafa]/[0.08] px-3 py-2.5">
        <span className="grid h-6 w-6 shrink-0 place-items-center rounded-lg bg-[#e3af35]/[0.12]">
          <Brain className="h-3.5 w-3.5 text-[#e3af35]" />
        </span>
        <h2 className="font-mono text-[11px] font-semibold tracking-[0.16em] text-[#f2c14e] uppercase">LLM reasoning</h2>
        {running || asking || reasoning ? (
        <span
          className={cn(
            "ml-auto flex items-center gap-1.5 rounded-full border px-2 py-[2px] font-mono text-[10px] tracking-[0.10em] whitespace-nowrap uppercase",
            running || asking
              ? "border-[#e3af35]/40 bg-[#e3af35]/10 text-[#eec163]"
              : scanFailed
                ? "border-[#f6465d]/40 bg-[#f6465d]/10 text-[#ff6b7d]"
                : settled
                  ? "border-[#0ecb81]/30 bg-[#0ecb81]/10 text-[#0ecb81]"
                  : "border-[#fafafa]/20 text-[#a1a1aa]",
          )}
        >
          <span className="h-1.5 w-1.5 rounded-full bg-current" />
          {running ? "agents running" : asking ? "writing verdict" : scanFailed ? "model failed" : "ready"}
        </span>
        ) : null}
      </header>

      <div className="h-[3px] w-full overflow-hidden bg-[#fafafa]/[0.06]">
        <div
          className={cn(
            "h-full",
            scanFailed
              ? "bg-[#f6465d]"
              : "bg-gradient-to-r from-[#e3af35] via-[#e3af35] to-[#C9A96B]",
          )}
          style={{
            width: `${(Math.min(stepIndex, REAL_AGENTS.length + 1) / (REAL_AGENTS.length + 1)) * 100}%`,
          }}
        />
      </div>

      <div className="flex items-center gap-1.5 border-b border-[#fafafa]/[0.07] px-3 py-2">
        <span className="font-mono text-[10px] tracking-[0.14em] text-[#71717a] uppercase">context</span>
        <span className="rounded-md bg-[#fafafa]/[0.06] px-1.5 py-[1px] font-mono text-[11px] text-[#e4e9ef]">{symbol}</span>
        <span className="rounded-md bg-[#fafafa]/[0.06] px-1.5 py-[1px] font-mono text-[11px] text-[#e4e9ef]">{timeframe}</span>
        <span className="ml-auto font-mono text-[10px] tracking-[0.08em] text-[#71717a] uppercase">{risk} risk</span>
      </div>

      {scanning ? (
        <ol className="shrink-0 space-y-2 px-3 pt-3 pb-5">
          {REAL_AGENTS.map((step, index) => {
            const report = agents
              ? agents[
                  step.key as "technical" | "fundamental" | "sentiment" | "news" | "risk" | "final"
                ]?.agent
              : null;
            const done = stepIndex > index + 1 || (agents !== null && index < REAL_AGENTS.length);
            const active = running && index === Math.max(0, stepIndex - 1) && !agents;
            void done;
            const ok = report?.status === "ok";
            return (
              <li key={step.key} className="flex items-start gap-2">
                <span
                  className={cn(
                    "mt-[1px] grid h-4 w-4 shrink-0 place-items-center rounded-[5px] border text-[11px]",
                    ok
                      ? "border-[#0ecb81]/45 bg-[#0ecb81]/10 text-[#0ecb81]"
                      : report
                        ? "border-[#A8363F]/45 bg-[#A8363F]/10 text-[#A8363F]"
                        : active
                          ? "border-[#e3af35] bg-[#FDF5E4] text-[#e3af35] shadow-[0_0_0_3px_rgba(154,116,41,0.12)]"
                          : "border-[#fafafa]/[0.14] text-[#a6ad9f]",
                  )}
                >
                  {report ? (
                    ok ? <Check className="h-2.5 w-2.5" /> : <span className="text-[11px]">!</span>
                  ) : (
                    <span className="tabular-nums">{index + 1}</span>
                  )}
                </span>
                <span className="min-w-0 flex-1">
                  <span
                    className={cn(
                      "block font-mono text-[12px] tracking-[0.02em]",
                      report ? "text-[#fafafa]" : active ? "text-[#fafafa]" : "text-[#9aa6b5]",
                    )}
                  >
                    {step.label}
                    {settled && report ? (
                      <span className="ml-1 text-[#a1a1aa]">
                        · {report.status === "ok" ? `${Math.round(report.confidence * 100)}%` : report.status}
                      </span>
                    ) : null}
                  </span>
                  <span className="block font-mono text-[11px] text-[#9aa6b5]">
                    {settled && report?.summary ? report.summary.slice(0, 110) : step.note}
                  </span>
                  {active ? (
                    <span className="mt-1 block font-mono text-[11px] tracking-[0.1em] text-[#9aa6b5] uppercase">working…</span>
                  ) : null}
                </span>
              </li>
            );
          })}
          <li className="flex items-center gap-1.5 pl-6 pt-1 font-mono text-[11px] tracking-[0.1em] text-[#9aa6b5] uppercase">
            <span className="h-1 w-1 rounded-full bg-[#e3af35]" />
            {agents ? "six agents answered" : `running the six agents on ${symbol} ${timeframe}`}
          </li>
        </ol>
      ) : (
      <div className="shrink-0 px-3 pt-2.5 pb-4">
        {settled && verdictSide ? (
          <div className="relative overflow-hidden rounded-2xl border border-[#fafafa]/[0.09] bg-gradient-to-b from-[#151816] to-[#1e242e] p-3.5">
            <div aria-hidden className="pointer-events-none absolute inset-x-5 top-0 h-px bg-gradient-to-r from-transparent via-[#e3af35]/50 to-transparent" />
            <div
              aria-hidden
              className={cn(
                "pointer-events-none absolute -top-10 -right-10 h-28 w-28 rounded-full blur-3xl",
                verdictIsBuy ? "bg-[#0ecb81]/[0.14]" : verdictIsSell ? "bg-[#f6465d]/[0.14]" : "bg-[#e3af35]/[0.10]",
              )}
            />
            <div className="relative flex items-center gap-2.5">
              <span
                className={cn(
                  "grid h-9 w-9 shrink-0 place-items-center rounded-xl",
                  verdictIsBuy
                    ? "bg-[#0ecb81]/[0.14] text-[#25dca0]"
                    : verdictIsSell
                      ? "bg-[#f6465d]/[0.14] text-[#ff6b7d]"
                      : "bg-[#fafafa]/[0.07] text-[#ccd3db]",
                )}
              >
                {verdictIsBuy ? <TrendingUp className="h-4 w-4" /> : verdictIsSell ? <TrendingDown className="h-4 w-4" /> : <Minus className="h-4 w-4" />}
              </span>
              <div className="min-w-0">
                <p
                  className={cn(
                    "font-display text-[19px] font-extrabold leading-none tracking-[-0.02em]",
                    verdictIsBuy ? "text-[#25dca0]" : verdictIsSell ? "text-[#ff6b7d]" : "text-[#e4e9ef]",
                  )}
                >
                  {verdictSide}
                </p>
                <p className="mt-1 font-mono text-[9px] tracking-[0.16em] text-[#71717a] uppercase">
                  {ai?.available ? "model read" : "engine read"}
                </p>
              </div>
              {verdictConfidence != null ? (
                <span
                  className={cn(
                    "ml-auto rounded-full border px-2 py-[3px] font-mono text-[11px] tabular-nums",
                    verdictIsBuy
                      ? "border-[#0ecb81]/30 bg-[#0ecb81]/[0.08] text-[#25dca0]"
                      : verdictIsSell
                        ? "border-[#f6465d]/30 bg-[#f6465d]/[0.08] text-[#ff6b7d]"
                        : "border-[#fafafa]/[0.12] bg-[#fafafa]/[0.05] text-[#ccd3db]",
                  )}
                >
                  {Math.round(verdictConfidence * 100)}%
                </span>
              ) : null}
            </div>
            {verdictConfidence != null ? (
              <div className="relative mt-3 h-[5px] overflow-hidden rounded-full bg-[#fafafa]/[0.12]">
                <div
                  className={cn(
                    "h-full rounded-full",
                    verdictIsBuy ? "bg-[#0ecb81]" : verdictIsSell ? "bg-[#f6465d]" : "bg-[#98a3b0]",
                  )}
                  style={{ width: `${Math.max(4, Math.min(100, Math.round(verdictConfidence * 100)))}%` }}
                />
              </div>
            ) : null}
            {decision && !ai?.available && !noTrade ? (
              // Levels only mean something when a card exists: on NO TRADE the
              // engine fills them with the current price, which read as a bug.
              <div className="relative mt-3 grid grid-cols-3 gap-px overflow-hidden rounded-xl border border-[#fafafa]/[0.08] bg-[#fafafa]/[0.06]">
                {([
                  ["entry", decision.entry],
                  ["stop", decision.stop],
                  ["tp1", decision.tp1],
                ] as const).map(([label, value]) => (
                  <div key={label} className="bg-[#1e242e] px-1.5 py-1.5 text-center">
                    <p className="font-mono text-[9px] tracking-[0.14em] text-[#71717a] uppercase">{label}</p>
                    <p className="mt-0.5 font-mono text-[11px] tabular-nums text-[#e4e9ef]">{value ? fmtPrice(value, digits) : "—"}</p>
                  </div>
                ))}
              </div>
            ) : null}
            {scanFailed ? (
              <button
                type="button"
                onClick={retrySynthesis}
                className="relative mt-3 w-full rounded-xl bg-[#e3af35] px-2 py-2 font-mono text-[11px] font-semibold tracking-[0.12em] text-[#101013] uppercase transition-colors hover:bg-[#ffe066]"
              >
                retry synthesis
              </button>
            ) : null}
          </div>
        ) : null}
        <div className="mt-2.5 space-y-2">
        {DESKS.map((desk) => {
          const dir = deskDirections[desk.key];
          const style = DIR_STYLES[dir ?? "NEUTRAL"];
          const Icon = desk.icon;
          const lines = settled ? deskLines[desk.key] : [];
          return (
            <div key={desk.key} className={cn("rounded-xl border p-3", style.border, style.cardBg)}>
              <div className="flex items-center gap-2">
                <span className={cn("grid h-7 w-7 shrink-0 place-items-center rounded-lg", style.icon)}>
                  <Icon className="h-3.5 w-3.5" />
                </span>
                <h3 className={cn("font-mono text-[11px] font-semibold tracking-[0.10em] uppercase", style.label)}>
                  {desk.label}
                </h3>
                {dir ? (
                  <span
                    className={cn(
                      "ml-auto flex items-center gap-1 rounded-full px-1.5 py-[1px] font-mono text-[10px] tracking-[0.08em] uppercase",
                      style.chip,
                    )}
                  >
                    <span className="h-1 w-1 rounded-full bg-current" />
                    {dir.toLowerCase()}
                  </span>
                ) : (
                  <span className="ml-auto font-mono text-[10px] tracking-[0.10em] text-[#71717a] uppercase">—</span>
                )}
              </div>
              {lines.length ? (
                <ul className="mt-2 space-y-1">
                  {lines.map((line) => (
                    <li key={line} className="flex gap-1.5 font-mono text-[11px] leading-relaxed text-[#aeb8c4]">
                      <span className="text-[#667484]">›</span>
                      <span className="line-clamp-2 min-w-0">{line}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-1 font-mono text-[11px] text-[#a1a1aa]">{desk.blurb}</p>
              )}
            </div>
          );
        })}
        </div>

        {settled && reasoning ? (
          <div className="mt-3 rounded-2xl border border-[#e3af35]/[0.16] bg-gradient-to-b from-[#14120d] to-[#1e242e] p-3">
            <div className="flex items-center gap-1.5">
              <p className="flex items-center gap-1.5 font-mono text-[10px] font-semibold tracking-[0.16em] text-[#eec163] uppercase">
                <Sparkles className="h-3 w-3 text-[#e3af35]" /> model synthesis
              </p>
              <button
                type="button"
                aria-pressed={deep}
                onClick={() => setDeep((value) => !value)}
                className={cn(
                  "ml-auto rounded-full border px-1.5 py-[1px] font-mono text-[12px] tracking-[0.08em] uppercase transition",
                  deep
                    ? "border-[#eec163]/40 bg-[#eec163]/10 text-[#6E5019]"
                    : "border-[#fafafa]/[0.14] text-[#9aa6b5] hover:text-[#c2c9d2]",
                )}
                title="Run the six-agent panel instead of one synthesis call. Slower, and every agent's report is shown."
              >
                {deep ? "panel · 6 agents" : "single model"}
              </button>
            </div>
            <p className="mt-2 min-h-[40px] text-[12.5px] leading-[1.65] text-[#d3d8ce]">
              {asking ? (
                <span className="text-[#a1a1aa]">writing the synthesis…</span>
              ) : (
                verdict?.text ?? "…"
              )}
            </p>
            {verdict ? (
              <p
                className={cn(
                  "mt-1 font-mono text-[11px]",
                  verdict.engine === "llm"
                    ? "text-[#3ddba4]"
                    : verdict.meta === "request failed"
                      ? "text-[#ff6b7d]"
                      : "text-[#eec163]",
                )}
                title={verdict.detail ?? undefined}
              >
                {verdict.meta}
                {verdict.engine === "fallback" && reasoning && !asking ? (
                  <button
                    type="button"
                    onClick={retrySynthesis}
                    className="ml-2 rounded border border-[#fafafa]/20 px-1 py-[1px] font-mono text-[10px] tracking-[0.08em] text-[#ccd3db] uppercase transition-colors hover:border-[#e3af35]/40 hover:text-[#eec163]"
                  >
                    retry
                  </button>
                ) : null}
              </p>
            ) : null}

            {ai?.available ? (
              <div className="mt-2 space-y-1.5 border-t border-[#fafafa]/[0.09] pt-2">
                <div className="flex items-center gap-1.5">
                  {/* The desk publishes five answers. BUY and SELL take the price,
                      the LIMIT pair rest at a level, and NO SETUP is a result. */}
                  <span
                    className={cn(
                      "font-display text-[14px] font-extrabold",
                      aiReadSide === "BUY"
                        ? "text-[#0ecb81]"
                        : aiReadSide === "SELL"
                          ? "text-[#f6465d]"
                          : aiReadSide
                            ? "text-[#e3af35]"
                            : "text-[#a1a1aa]",
                    )}
                  >
                    {aiReadLabel}
                  </span>
                  {aiReadSide ? (
                    <span
                      className={cn(
                        "rounded border px-1 py-[1px] font-mono text-[10px] tracking-[0.08em] uppercase",
                        ai.order_type === "LIMIT"
                          ? "border-[#e3af35]/40 text-[#eec163]"
                          : ai.order_type === "MARKET"
                            ? "border-[#fafafa]/[0.16] text-[#aab2a6]"
                            : "border-[#fafafa]/[0.12] text-[#a1a1aa]",
                      )}
                    >
                      {ai.order_type === "LIMIT" ? "limit" : ai.order_type === "MARKET" ? "market" : "no card"}
                    </span>
                  ) : null}
                  <span className="font-mono text-[11px] text-[#a1a1aa]">
                    model {Math.round(ai.confidence * 100)}% · {ai.context.news.count} headlines ·{" "}
                    {ai.context.engines_run} engines
                  </span>
                </div>

                {ai.levels ? (
                  <div className="space-y-[2px]">
                    <p className="font-mono text-[11px] tabular-nums text-[#aab2a6]">
                      {ai.levels.order_type === "LIMIT" ? "limit" : "entry"}{" "}
                      {fmtPrice(ai.levels.entry, digits)} · stop {fmtPrice(ai.levels.stop, digits)} · tp1{" "}
                      {fmtPrice(ai.levels.tp1, digits)} · tp2 {fmtPrice(ai.levels.tp2, digits)}
                      <span className="text-[#a1a1aa]"> ({ai.levels.rr}:1)</span>
                    </p>
                    {ai.levels.order_type === "LIMIT" ? (
                      <p className="font-mono text-[11px] text-[#e3af35]">
                        pending order — the models asked to rest at this level, the desk checked it
                      </p>
                    ) : null}
                    {ai.levels.entry_validation?.length ? (
                      <p className="font-mono text-[11px] leading-relaxed text-[#eec163]">
                        {ai.levels.entry_validation[0]}
                      </p>
                    ) : null}
                  </div>
                ) : ai.no_setup_reason || ai.awaiting?.length ? (
                  /* NO SETUP is an answer, so it gets a body: why there is no card
                     and what the desk is waiting for before it would publish one. */
                  <div className="space-y-[2px] rounded-lg border border-[#fafafa]/[0.10] bg-[#fafafa]/[0.03] px-2 py-1.5">
                    {ai.no_setup_reason ? (
                      <p className="font-mono text-[11px] leading-relaxed text-[#ccd3db]">{ai.no_setup_reason}</p>
                    ) : null}
                    {ai.awaiting?.length ? (
                      <p className="font-mono text-[11px] leading-relaxed text-[#a1a1aa]">
                        waiting for: {ai.awaiting.slice(0, 3).join(" · ")}
                      </p>
                    ) : null}
                  </div>
                ) : null}

                {ai.context.news.items.length ? (
                  <div>
                    <p className="font-mono text-[11px] tracking-[0.12em] text-[#a1a1aa] uppercase">headlines the model read</p>
                    <ul className="mt-0.5 space-y-[1px]">
                      {ai.context.news.items.slice(0, 3).map((item) => (
                        <li key={item.title} className="font-mono text-[11px] leading-relaxed text-[#a1a1aa]">
                          › {item.title.length > 78 ? `${item.title.slice(0, 78)}…` : item.title}{" "}
                          <span className="text-[#9aa6b5]">[{item.source}, {item.age_minutes}m]</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : (
                  <p className="font-mono text-[11px] text-[#eec163]">no headlines were available for this read</p>
                )}

                {ai.macro_read ? (
                  <p className="font-mono text-[11px] leading-relaxed text-[#a1a1aa]">
                    <span className="text-[#a1a1aa]">macro:</span> {ai.macro_read}
                  </p>
                ) : null}

                {ai.risks.length ? (
                  <ul className="space-y-[1px]">
                    {ai.risks.slice(0, 2).map((risk) => (
                      <li key={risk} className="font-mono text-[11px] leading-relaxed text-[#eec163]">
                        ! {risk}
                      </li>
                    ))}
                  </ul>
                ) : null}

                {ai.panel ? <PanelBlock panel={ai.panel} elapsed={ai.elapsed_ms} /> : null}

                {ai.gate ? (
                  <p className="font-mono text-[11px] leading-relaxed text-[#eec163]">gate: {ai.gate}</p>
                ) : null}
                {ai.error ? (
                  <p className="font-mono text-[11px] leading-relaxed text-[#8a6f6f]">model: {ai.error}</p>
                ) : null}
              </div>
            ) : null}
          </div>
        ) : null}
      </div>
      )}

      {!reasoning && !running && !asking ? (
        <div className="relative mx-3 mb-3 shrink-0 overflow-hidden rounded-2xl border border-[#fafafa]/[0.09] bg-gradient-to-b from-[#2b3440] to-[#1e242e] p-3.5">
          <div aria-hidden className="pointer-events-none absolute inset-x-5 top-0 h-px bg-gradient-to-r from-transparent via-[#e3af35]/40 to-transparent" />
          {/* A token, not a hex: this card sits in the desk shell, which has a light
              theme, and a near-white literal measured 1.2:1 there. */}
          <p className="font-mono text-[12px] tracking-[0.04em] text-[var(--text-1)]">No read on this chart yet.</p>
          <p className="mt-1 font-mono text-[11px] leading-relaxed text-[#9aa6b5]">
            Five desks — signal, technical, fundamentals, sentiment, news — then one verdict.
          </p>
          <p className="mt-2 font-mono text-[11px] tracking-[0.06em] text-[#a1a1aa]">
            Press <span className="text-[#e3af35]">Analyze</span> or <span className="text-[#e3af35]">Best setup</span> under the chart.
          </p>
        </div>
      ) : null}

      <div className="pointer-events-none absolute inset-x-0 bottom-0 h-7 bg-gradient-to-t from-[#17171b] to-transparent" />

      {reasoning || memory ? (
        <footer className="mt-auto shrink-0 border-t border-[#fafafa]/[0.09] px-3 pt-2 pb-2.5">
          {/* Self-learning, stated plainly: the same numbers the model is handed.
              Demo rows are named and excluded — they never teach. */}
          {memory ? (
            <p
              className="mb-1 truncate font-mono text-[11px] text-[#71717a]"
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
          <p className="truncate font-mono text-[11px] text-[#a1a1aa]">
            {reasoning ? `${reasoning.sources.engine} · ${reasoning.bars} closed bars · no advice` : "no read on this chart yet"}
          </p>
        </footer>
      ) : null}
    </aside>
  );
}
