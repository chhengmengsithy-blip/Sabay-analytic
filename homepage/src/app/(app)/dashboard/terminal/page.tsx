"use client";

/**
 * SABAY ANALYTICS — the terminal.
 *
 * The whole workspace on one screen, in the shape of the reference: far-left
 * rail, watchlist, one large chart with the analysis dock over it, and the AI
 * console on the right, over a thin status bar.
 *
 * Every number is live: quotes from /markets/quotes, bars from /markets/candles,
 * the read from /markets/analysis, releases from /markets/calendar, and the
 * regime strip from /markets/sentiment. Nothing is seeded.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { Bell, ChevronDown, ChevronLeft, HelpCircle, Loader2, Maximize2, Minimize2, PenLine, RefreshCw, Search, Sparkles } from "lucide-react";
import { useIctAnnotations } from "@/lib/use-ict-annotations";
import {
  CandleChart,
  type Candle,
  type ChartEvent,
  type ChartMarker,
  type ChartPosition,
  type ChartZone,
  type ChartZoneLine,
} from "@/components/app/candles-chart";
import { ageLabel, badgeClass, describeFeed, fetchSmdiCandles, utcClock, type FeedBadge } from "@/lib/smdi";
import { useSmdiStream } from "@/lib/use-smdi-stream";
import { useLiveFeed } from "@/lib/use-live-feed";
import { MarketWatch, type WatchItem } from "@/components/app/terminal/market-watch";
import { GoldFocus } from "@/components/app/terminal/gold-focus";
import { MarketStrip } from "@/components/app/terminal/market-strip";
import { TradingViewLogo } from "@/components/app/terminal/tradingview-logo";
import { AnalysisDock, type ScanRow, type ScanState } from "@/components/app/terminal/analysis-dock";
import { LlmReasoning, type AiVerdict } from "@/components/app/terminal/llm-scan";
import { ChartAi } from "@/components/app/terminal/chart-ai";
import { NoPositionCard, PlanOnlyCard, PositionCard, RefusedCard } from "@/components/app/terminal/position-card";
import { PlanLifecycle, type LifecycleFeedback } from "@/components/app/terminal/plan-lifecycle";
import { CardDetail, type CardDetailData } from "@/components/app/terminal/card-detail";
import { ScanPanel, type ScanStage } from "@/components/app/terminal/scan-panel";
import { fmtChange, fmtPrice, useLiveMarket } from "@/lib/market";
import { isNoSetup } from "@/lib/analysis-types";
import type { ChartDrawing } from "@/lib/chart-drawings";
import type { AgentReport, AiRead, BestSetup, EconEvent, PlanUsage, Reasoning, SixAgentOutcome } from "@/lib/analysis-types";
import { AUTO_PLAYBOOK, MODES, RISKS, SYMBOLS, TIMEFRAMES, type StrategyRow } from "@/lib/desk-constants";
import { DeskApiError, deskApi, type Card, type CardAlert } from "@/lib/desk-api";
import { cn } from "@/lib/utils";

type CandlesPayload = {
  candles: Candle[];
  forming?: Candle | null;
  live: boolean;
  digits: number;
  data_status?: "LIVE" | "DELAYED" | "STALE" | "OFFLINE" | "UNAVAILABLE";
  age_ms?: number;
  provider?: string;
  source: { provider: string; ticker?: string; note?: string };
};

/** 5s, 10s, 20s, 40s, then stay at 60s — never a tight retry loop. */
function backoffMs(failures: number): number {
  return Math.min(60_000, 5_000 * 2 ** Math.max(0, Math.min(failures - 1, 4)));
}

type Sentiment = {
  fear_greed: { available: boolean; value: number | null; label: string; stale: boolean };
  volatility: { available: boolean; state: string; atr_pct: number | null };
  regime: { available: boolean; state: string };
  crypto_24h: { BTCUSDT: number | null; ETHUSDT: number | null };
};

const TF_ROW = ["1m", "5m", "15m", "30m", "1h", "4h", "1d"] as const;
// Only the auto entry is local: every other option is a real strategy engine,
// loaded from /strategies so the list can never drift from the registry.
const PLAYBOOKS = [AUTO_PLAYBOOK] as const;
const TARGETS = ["Auto range", "Fixed pips"] as const;

const KLASS: Record<string, WatchItem["klass"]> = {
  XAUUSD: "Metals",
  BTCUSDT: "Crypto",
  ETHUSDT: "Crypto",
  EURUSD: "Forex",
  GBPUSD: "Forex",
  NAS100: "Index",
  USO: "Energy",
};

const GLYPH: Record<string, string> = {
  XAUUSD: "Au",
  BTCUSDT: "₿",
  ETHUSDT: "Ξ",
  EURUSD: "€",
  GBPUSD: "£",
  NAS100: "NQ",
  USO: "CL",
};

const EXTRA_LABEL: Record<string, string> = { USO: "USOIL" };

/** Asset class for a caller-supplied contract spec (only used when sizing fields are filled). */
const ASSET_CLASS: Record<string, string> = {
  XAUUSD: "metals",
  BTCUSDT: "crypto",
  ETHUSDT: "crypto",
  EURUSD: "forex",
  GBPUSD: "forex",
  NAS100: "indices",
  USO: "commodities",
};

/**
 * Buy/sell boxes straight from the bars on screen: a 9/21 EMA cross, marked with
 * the bar's close. This is a chart signal, not the desk engine's read, and the
 * toolbar says so. It exists so the chart is never silent while you wait for a scan.
 */
function chartSignals(candles: Candle[]): ChartMarker[] {
  // The desk's own trend definition (EMA20/50 stack separated by 0.5xATR14), not a
  // fast 9/21 cross. A flip needs 2 consecutive bars past the band and at least
  // MIN_BARS_BETWEEN bars since the previous stamp, so BUY and SELL boxes never sit
  // side by side in chop.
  if (candles.length < 70) return [];
  const FAST = 20;
  const SLOW = 50;
  const ATR_N = 14;
  const MIN_BARS_BETWEEN = 10;
  const closes = candles.map((candle) => candle.c);
  const emaAt = (period: number): number[] => {
    const out = new Array<number>(closes.length).fill(Number.NaN);
    if (closes.length < period) return out;
    const alpha = 2 / (period + 1);
    let seed = 0;
    for (let i = 0; i < period; i += 1) seed += closes[i];
    out[period - 1] = seed / period;
    for (let i = period; i < closes.length; i += 1) {
      out[i] = closes[i] * alpha + out[i - 1] * (1 - alpha);
    }
    return out;
  };
  const emaFast = emaAt(FAST);
  const emaSlow = emaAt(SLOW);
  // Wilder ATR14 on the same bars.
  const atr = new Array<number>(closes.length).fill(Number.NaN);
  const tr = candles.map((bar, i) => {
    if (i === 0) return bar.h - bar.l;
    const prev = closes[i - 1];
    return Math.max(bar.h - bar.l, Math.abs(bar.h - prev), Math.abs(bar.l - prev));
  });
  if (closes.length > ATR_N) {
    let seed = 0;
    for (let i = 1; i <= ATR_N; i += 1) seed += tr[i];
    atr[ATR_N] = seed / ATR_N;
    for (let i = ATR_N + 1; i < closes.length; i += 1) {
      atr[i] = (atr[i - 1] * (ATR_N - 1) + tr[i]) / ATR_N;
    }
  }
  const marks: ChartMarker[] = [];
  let active: "BUY" | "SELL" | null = null;
  let lastMarkIndex = -1000;
  let prevCandidate: "BUY" | "SELL" | null = null;
  for (let i = SLOW; i < closes.length; i += 1) {
    if (!Number.isFinite(emaFast[i]) || !Number.isFinite(emaSlow[i]) || !Number.isFinite(atr[i])) {
      prevCandidate = null;
      continue;
    }
    const gap = emaFast[i] - emaSlow[i];
    const band = atr[i] * 0.5;
    const candidate: "BUY" | "SELL" | null = gap > band ? "BUY" : gap < -band ? "SELL" : null;
    if (
      candidate !== null &&
      candidate !== active &&
      candidate === prevCandidate &&
      i - lastMarkIndex >= MIN_BARS_BETWEEN
    ) {
      marks.push({ t: candles[i].t, side: candidate, label: candidate });
      active = candidate;
      lastMarkIndex = i;
    }
    prevCandidate = candidate;
  }
  // Never stamp the still-forming edge bar; keep only recent, well-separated boxes.
  const lastClosed = candles[candles.length - 1].t;
  return marks.filter((mark) => lastClosed - mark.t >= 2 * 60_000).slice(-4);
}

export default function TerminalPage() {
  const market = useLiveMarket();

  const [symbol, setSymbol] = useState("XAUUSD");
  const [timeframe, setTimeframe] = useState("15m");
  const [scan, setScan] = useState<ScanState>({
    playbook: AUTO_PLAYBOOK,
    risk: "Medium",
    mode: "Intraday",
    target: "Auto range",
  });
  // The playbook picker is the engine registry, not a hand-written list: adding a
  // strategy engine makes it selectable here with no frontend change.
  const [strategyRows, setStrategyRows] = useState<StrategyRow[]>([]);

  const [payload, setPayload] = useState<CandlesPayload | null>(null);
  // Where these bars actually came from. Set by the loader below, never guessed.
  const [feed, setFeed] = useState<FeedBadge | null>(null);
  const [barsLoading, setBarsLoading] = useState(true);
  // A refresh that fails must not erase bars already on screen: keep the last
  // good snapshot and report the failure as staleness with a backoff.
  const lastGoodRef = useRef<CandlesPayload | null>(null);
  const failuresRef = useRef(0);
  const retryAtRef = useRef(0);
  const [reasoning, setReasoning] = useState<Reasoning | null>(null);
  // The six-agent panel is its own call: it is slower (five analysts + one model)
  // and it must not delay the deterministic read.
  const [agents, setAgents] = useState<SixAgentOutcome | null>(null);
  const [agentsBusy, setAgentsBusy] = useState(false);
  // Each agent lands on the server as its own report; the rail paints them as
  // they arrive instead of waiting for the slowest one.
  const [agentProgress, setAgentProgress] = useState<
    Partial<Record<"technical" | "fundamental" | "sentiment" | "news" | "risk" | "final", AgentReport>>
  >({});
  const [agentsError, setAgentsError] = useState<string | null>(null);
  const [analyzing, setAnalyzing] = useState(false);
  // A scan is not finished when the engines answer — it is finished when the
  // model has read the six desks. The engine verdict lands in ~200ms, so without
  // this the BUY/SELL card appears while the dock still says "five analysts".
  // `reading` = engines, `scanning` = six agents, `done` = the whole scan.
  const [scanPhase, setScanPhase] = useState<"idle" | "reading" | "scanning" | "done">("idle");
  // The dock runs its own model call (the written read). It reports back so the
  // signal stays hidden while either half of the scan is still working.
  const [aiScanning, setAiScanning] = useState(false);
  // The model's own levels, reported up once the read settles. A pending level the
  // desk validated is a real order, so it drives the plan, the chart and the ticket.
  const [aiVerdict, setAiVerdict] = useState<AiVerdict | null>(null);
  const aiLevels = aiVerdict?.levels ?? null;
  // The published card (POST /cards/analyze) is the workflow object behind the
  // read: its lifecycle, alerts, journal and detail sheet all come from it.
  const [deskCard, setDeskCard] = useState<Card | null>(null);
  const [cardAlerts, setCardAlerts] = useState<CardAlert[]>([]);
  const [cardCached, setCardCached] = useState(false);
  const [cardBusy, setCardBusy] = useState<"arm" | "journal" | "recheck" | null>(null);
  const [cardFeedback, setCardFeedback] = useState<LifecycleFeedback>(null);
  const [journalSaved, setJournalSaved] = useState(false);
  const [detailOpen, setDetailOpen] = useState(false);
  const [detail, setDetail] = useState<CardDetailData | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [detailTab, setDetailTab] = useState<"Indicators" | "Smart-money read" | "Market structure" | "Timeline">("Indicators");
  // When the current scan was requested. The panel's clock is `now - this`, so it
  // measures the real wait rather than counting down a decorative timer.
  const [scanStartedAt, setScanStartedAt] = useState<number | null>(null);
  // What the plan has left today. Read from the API rather than counted here, so
  // the number is the one the backend will actually enforce.
  const [planUsage, setPlanUsage] = useState<PlanUsage | null>(null);
  // A refused scan (402) is a state of the desk, not a toast: it replaces the
  // card with the reason and the upgrade path.
  const [quotaHit, setQuotaHit] = useState<{ message: string; feature: string | null } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [history, setHistory] = useState<ScanRow[]>([]);
  const [lastScan, setLastScan] = useState<{ at: number; ms: number } | null>(null);
  // What the model chose when the user asked for the best setup across timeframes.
  const [bestNote, setBestNote] = useState<{
    timeframe: string;
    side: string;
    confidence: number;
    why: string;
    engine: string;
    provider: string | null;
    elapsed: number;
  } | null>(null);

  const [events, setEvents] = useState<EconEvent[]>([]);
  const [calendarOk, setCalendarOk] = useState(true);
  const [sentiment, setSentiment] = useState<Sentiment | null>(null);
  // Start at 0 so the server render and the first client render agree; the
  // clock ticks in once mounted (no hydration mismatch).
  const [now, setNow] = useState(0);
  // the chart is the hero: the read starts collapsed and expands on demand
  const [dockOpen, setDockOpen] = useState(false);
  // Focus mode hides both rails so the chart owns the whole workstation. The
  // rails are still one click away: a trader reading structure should not have
  // to trade chart width for a watchlist they already know.
  const [focus, setFocus] = useState(false);
  // ICT/SMC geometry still comes from the engines via /charts/annotations, but
  // it is no longer painted on the pane: the FVG/OB zone layer was removed so
  // the chart shows only candles, desk levels and the drawings the AI makes.
  // The data is kept because the assistant reads it to place its own markers.
  const showIct = true;
  // Risk profile and trading style are real presets: they change sizing, stop
  // width, target multiples and how long a setup stays valid.
  const [profile, setProfile] = useState<"low" | "medium" | "high">("medium");
  const [style, setStyle] = useState<"scalper" | "intraday" | "swing">("intraday");
  // Optional position-sizing inputs. Nothing is sent unless the trader fills them:
  // the desk never invents a balance or broker contract specification.
  const [sizingOpen, setSizingOpen] = useState(false);
  const [sizingFields, setSizingFields] = useState({
    balance: "",
    risk_percent: "",
    contract_size: "",
    tick_size: "",
    tick_value: "",
    min_lot: "0.01",
    lot_step: "0.01",
  });
  const sizingRequest = useMemo(() => {
    const num = (value: string): number | null => {
      const parsed = Number(value);
      return value.trim() !== "" && Number.isFinite(parsed) && parsed > 0 ? parsed : null;
    };
    const balance = num(sizingFields.balance);
    const riskPercent = num(sizingFields.risk_percent);
    const contractSize = num(sizingFields.contract_size);
    const tickSize = num(sizingFields.tick_size);
    const tickValue = num(sizingFields.tick_value);
    const account = balance !== null && riskPercent !== null ? { balance, risk_percent: riskPercent } : null;
    const contract =
      contractSize !== null && tickSize !== null && tickValue !== null
        ? {
            symbol,
            asset_class: ASSET_CLASS[symbol] ?? "forex",
            contract_size: contractSize,
            tick_size: tickSize,
            tick_value: tickValue,
            min_lot: num(sizingFields.min_lot) ?? 0.01,
            lot_step: num(sizingFields.lot_step) ?? 0.01,
          }
        : null;
    return { account, contract, ready: Boolean(account && contract) };
  }, [sizingFields, symbol]);
  const ict = useIctAnnotations(symbol, timeframe, showIct);

  // The chart draws four things and nothing else: fair value gaps, order blocks,
  // BOS and CHoCH. The API also returns breakers, mitigation blocks, inverse
  // FVGs, sweeps, the dealing range and previous day/week/month levels; those
  // are filtered here rather than at the endpoint so the payload stays complete
  // for every other consumer.
  // Active zones only, newest few of each kind. The engine can return a dozen
  // FVGs; drawing every one of them paints over the candles and the reader stops
  // being able to see the market. Five gaps and four blocks is what fits a pane
  // without turning it into wallpaper.
  // The engine's FVG/OB zone layer is no longer painted on the pane. The
  // geometry stays in the payload (the assistant uses it to place its own
  // markers), but the chart shows only candles, desk levels and AI drawings.
  const smcZones = useMemo<ChartZone[]>(() => [], []);
  const smcBreaks = useMemo<ChartZoneLine[]>(() => [], []);
  // What the desk has measured about itself on this pair — the same block the
  // model is given, so the panel never claims a memory it does not have.
  const [memory, setMemory] = useState<Parameters<typeof LlmReasoning>[0]["memory"] | null>(null);
  const loadMemory = useCallback(async () => {
    try {
      const row = await deskApi.memory(symbol, timeframe);
      setMemory(row);
    } catch {
      setMemory(null);
    }
  }, [symbol, timeframe]);

  useEffect(() => {
    void loadMemory();
  }, [loadMemory]);

  const loadUsage = useCallback(async () => {
    try {
      const response = await fetch("/api/desk/usage", { cache: "no-store" });
      const body = await response.json();
      if (body?.ok) setPlanUsage(body.data as PlanUsage);
    } catch {
      // Anonymous visitors have no plan: the desk simply shows no counter.
      setPlanUsage(null);
    }
  }, []);

  const [refreshed, setRefreshed] = useState(0);
  const [scanToken, setScanToken] = useState(0);
  // the last order the ticket wrote, echoed in the status bar

  useEffect(() => {
    let alive = true;
    fetch("/api/desk/strategies", { cache: "no-store" })
      .then((response) => response.json())
      .then((body) => {
        if (!alive || !body?.ok) return;
        setStrategyRows((body.data?.strategies ?? []) as StrategyRow[]);
      })
      .catch(() => {
        /* the picker keeps the auto entry; nothing else is invented */
      });
    return () => {
      alive = false;
    };
  }, []);

  const strategyGroups = useMemo(() => {
    if (!strategyRows.length) return undefined;
    const grouped = new Map<string, { value: string; label: string }[]>();
    for (const row of strategyRows) {
      const key = row.category || "other";
      const list = grouped.get(key) ?? [];
      list.push({ value: row.id, label: row.name });
      grouped.set(key, list);
    }
    // Auto is rendered from PLAYBOOKS above; the groups carry only real engines.
    return [...grouped.entries()]
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([label, options]) => ({ label, options }));
  }, [strategyRows]);

  const meta = SYMBOLS.find((s) => s.id === symbol) ?? SYMBOLS[0];
  const quote = market.quotes[symbol];
  const digits = meta.digits;

  const watchItems: WatchItem[] = useMemo(
    () =>
      SYMBOLS.map((entry) => ({
        id: entry.id,
        label: entry.label,
        digits: entry.digits,
        session: entry.session,
        klass: KLASS[entry.id] ?? "Metals",
        glyph: GLYPH[entry.id] ?? entry.id.slice(0, 2),
        note: entry.id === "USO" ? "CL=F" : undefined,
      })),
    [],
  );

  /* ── data ─────────────────────────────────────────────────────────── */
  const loadBars = useCallback(async () => {
    setBarsLoading(true);

    // 1) The streaming layer's own bars, stamped with a real status. Gold is
    // served by the desk's Biquote feed (live ticks, mid price), so SMDI must
    // not shadow it with a delayed third-party series.
    const deskNative = symbol === "XAUUSD";
    const smdi = deskNative
      ? ({ ok: false as const, failure: { code: "no_provider", message: "the desk feed owns this instrument" } } as const)
      : await fetchSmdiCandles(symbol, timeframe, 300);
    if (smdi.ok) {
      const series = smdi.series;
      const next: CandlesPayload = {
        candles: series.candles.map((c) => ({ t: c.t, o: c.o, h: c.h, l: c.l, c: c.c })),
        live: series.status === "LIVE",
        digits: meta.digits,
        source: { provider: series.provider, note: series.notes[0] },
      };
      setPayload(next);
      lastGoodRef.current = next;
      failuresRef.current = 0;
      retryAtRef.current = 0;
      setFeed(describeFeed(series));
      setError(null);
      setBarsLoading(false);
      return;
    }

    // 2) Whatever the streaming layer said — no provider, auth refused, empty
    // window, timeout — the desk API is the source of truth. Falling back on any
    // failure is why no instrument can dead-end on a blank chart.
    {
      try {
        const response = await fetch(
          `/api/desk/markets/candles?symbol=${encodeURIComponent(symbol)}&timeframe=${encodeURIComponent(timeframe)}&count=300`,
          { cache: "no-store" },
        );
        // The proxy can answer with a plain-text 5xx while the API restarts:
        // never let that surface as a JSON parse error on the chart.
        if (!response.ok) throw new Error(`desk API ${response.status} — retrying`);
        const text = await response.text();
        let body: { ok?: boolean; data?: CandlesPayload; error?: { message?: string } } | null = null;
        try {
          body = JSON.parse(text);
        } catch {
          throw new Error("desk API sent an unreadable answer — retrying");
        }
        if (!body?.ok) throw new Error(body?.error?.message ?? "candles unavailable");
        const legacy = body.data as CandlesPayload;
        setPayload(legacy);
        lastGoodRef.current = legacy;
        failuresRef.current = 0;
        retryAtRef.current = 0;
        const liveProvider = String(legacy.source?.provider ?? "desk feed");
        setFeed({
          tone: legacy.data_status === "LIVE" ? "live" : legacy.data_status === "STALE" ? "stale" : "delayed",
          label: `${liveProvider} · ${String(legacy.data_status ?? "live").toLowerCase()}`,
          title: `Bars from ${liveProvider} (${legacy.source?.ticker ?? legacy.source?.note ?? "—"}). Status ${legacy.data_status ?? "unknown"}; provider age is measured from its own timestamp.`,
        });
        setError(null);
      } catch (cause) {
        failuresRef.current += 1;
        retryAtRef.current = Date.now() + backoffMs(failuresRef.current);
        setFeed({
          tone: "delayed",
          label: "stale · retrying",
          title: `${cause instanceof Error ? cause.message : "Candles unavailable"}. Keeping the last good bars.`,
        });
        setError(cause instanceof Error ? cause.message : "Candles unavailable");
      } finally {
        setBarsLoading(false);
      }
      return;
    }

  }, [symbol, timeframe, meta.digits]);

  // Per-bar pushes from the gateway, when one is reachable. The polling loader
  // above stays the source of truth; this only moves the forming bar.
  const stream = useSmdiStream({
    symbol,
    timeframe,
    onCandle: (bar) => {
      setPayload((current) => {
        if (!current || current.candles.length === 0) return current;
        const index = current.candles.findIndex((row) => row.t === bar.t);
        const next =
          index >= 0
            ? current.candles.map((row, i) => (i === index ? { ...row, o: bar.o, h: bar.h, l: bar.l, c: bar.c } : row))
            : [...current.candles, { t: bar.t, o: bar.o, h: bar.h, l: bar.l, c: bar.c }];
        return { ...current, candles: next.slice(-300) };
      });
    },
  });

  // The desk feed republished by our backend: Biquote SignalR for gold, the
  // cached provider snapshot for everything else. The chart applies these
  // deltas; it never opens its own provider connection.
  const smdiCrypto = symbol === "BTCUSDT" || symbol === "ETHUSDT";
  const live = useLiveFeed(symbol, timeframe, { enabled: !smdiCrypto });

  // The badge must describe whatever is actually carrying this chart: the live
  // provider when its ticks are arriving, the loader's verdict otherwise.
  const liveBadge: FeedBadge | null =
    !smdiCrypto && live.connected && live.status
      ? {
          tone:
            live.status.data_status === "LIVE"
              ? "live"
              : live.status.data_status === "DELAYED"
                ? "delayed"
                : live.status.data_status === "STALE"
                  ? "stale"
                  : "down",
          label: `${live.status.provider} · ${live.status.data_status.toLowerCase()}`,
          title: `${live.status.provider} ${symbol} · source ${live.status.feed_source ?? "—"} · ${live.status.market_state} · last tick ${live.status.last_tick_age_ms ?? "—"}ms ago`,
        }
      : null;

  // Six agents run on demand: five analysts, then one model call. Failures are
  // shown as the agent's own status, never folded into a neutral verdict.
  const runAgents = useCallback(
    async (tf: string) => {
      setAgentsBusy(true);
      setAgentsError(null);
      setAgentProgress({});
      try {
        const started = await fetch("/api/desk/agents/analyze/jobs", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          cache: "no-store",
          body: JSON.stringify({
            symbol,
            timeframe: tf,
            risk: scan.risk,
            profile,
            style,
            account: sizingRequest.account,
            contract: sizingRequest.contract,
          }),
        });
        const startBody = await started.json();
        if (!startBody?.ok) throw new Error(startBody?.error?.message ?? "six-agent analysis unavailable");
        const jobId = String(startBody.data.job_id);
        if (startBody.data.quota) setPlanUsage((prev) => (prev ? { ...prev, usage: startBody.data.quota } : prev));
        // Each agent is reported by the server the moment it lands; every poll
        // hands back the reports that arrived so far, so the rail shows real work
        // instead of a timer pretending to be one.
        const seen = new Set<string>();
        for (let attempt = 0; attempt < 240; attempt += 1) {
          await new Promise((resolve) => window.setTimeout(resolve, 700));
          const polled = await fetch(`/api/desk/agents/analyze/jobs/${jobId}`, { cache: "no-store" });
          const state = await polled.json();
          if (!state?.ok) throw new Error(state?.error?.message ?? "six-agent analysis unavailable");
          const events = (state.data.events ?? []) as { key?: string; agent?: AgentReport }[];
          const fresh = events.filter((event) => {
            if (!event.key || !event.agent) return false;
            const stamp = `${event.key}:${event.agent.status}:${event.agent.elapsed_ms}`;
            if (seen.has(stamp)) return false;
            seen.add(stamp);
            return true;
          });
          if (fresh.length) {
            setAgentProgress((prev) => {
              const next = { ...prev };
              for (const event of fresh) {
                if (event.key && event.agent) next[event.key as keyof typeof next] = event.agent;
              }
              return next;
            });
          }
          if (state.data.status === "done") {
            setAgents(state.data.data as SixAgentOutcome);
            return;
          }
          if (state.data.status === "failed") {
            throw new Error(state.data.error ?? "six-agent analysis unavailable");
          }
        }
        throw new Error("the six-agent analysis took too long");
      } catch (cause) {
        setAgents(null);
        setAgentsError(cause instanceof Error ? cause.message : "Six-agent analysis unavailable");
      } finally {
        setAgentsBusy(false);
      }
    },
    [symbol, scan.risk, profile, style, sizingRequest],
  );

  const analyze = useCallback(
    async (tf = timeframe, keepBestNote = false) => {
      setAnalyzing(true);
      setScanToken((value) => value + 1);
      setError(null);
      setDeskCard(null);
      setCardAlerts([]);
      setCardCached(false);
      setCardFeedback(null);
      setJournalSaved(false);
      setDetail(null);
      setDetailOpen(false);
      // A manual Analyze is a fresh read: the previous Best setup banner must not
      // outlive it and contradict the verdict on screen. The Best setup flow owns
      // the banner it just set, so it passes keepBestNote.
      if (!keepBestNote) setBestNote(null);
      const started = Date.now();
      setScanPhase("reading");
      setScanStartedAt(Date.now());
      setQuotaHit(null);
      try {
        // The playbook is a strategy engine id (or the auto label): the backend
        // runs that strategy over the same bars and returns its verdict.
        const response = await fetch(
          `/api/desk/markets/analysis?symbol=${encodeURIComponent(symbol)}&timeframe=${encodeURIComponent(tf)}&risk=${encodeURIComponent(scan.risk)}&playbook=${encodeURIComponent(scan.playbook)}`,
          { cache: "no-store" },
        );
        const body = await response.json();
        if (!body?.ok) {
          if (body?.error?.code === "quota_exceeded") {
            setQuotaHit({
              message: body.error.message ?? "Daily signal limit reached on your plan.",
              feature: body.error.details?.reason ?? null,
            });
          }
          throw new Error(body?.error?.message ?? "analysis unavailable");
        }
        const data = body.data as Reasoning;
        setReasoning(data);
        if (body.data?.quota) setPlanUsage((prev) => (prev ? { ...prev, usage: body.data.quota } : prev));
        // The engine read is held behind the agents: the card, the levels and the
        // dock verdict only publish once the model has finished reading. The scan
        // is awaited rather than fired off, so "done" means done.
        setScanPhase("scanning");
        await runAgents(tf);
        // Carry the desk's plan to the Signal feed and keep the published card:
        // it owns the lifecycle, alerts, journal and detail sheet. The card engine
        // decides the final kind (a gated setup becomes TRADE_NOW, a weaker rung
        // or a guarded read stays PLAN/REFUSED) and one card exists per candle, so
        // pressing Analyze again on the same bar cannot duplicate the row.
        if (data.decision.direction === "BUY" || data.decision.direction === "SELL") {
          try {
            const published = await deskApi.analyze(symbol, tf, "terminal", {
              playbook: scan.playbook,
              risk: scan.risk,
              mode: scan.mode,
            });
            setDeskCard(published.card);
            setCardAlerts(published.alerts ?? []);
            setCardCached(Boolean(published.cached));
            if (published.card.usage) {
              setPlanUsage((prev) => (prev ? { ...prev, usage: published.card.usage! } : prev));
            }
          } catch (cause) {
            if (cause instanceof DeskApiError && cause.code === "quota_exceeded") {
              setQuotaHit({ message: cause.message, feature: "signal_limit" });
            }
            // The read is already on screen; a publish refusal is reported without erasing it.
          }
        }
        setLastScan({ at: Date.now(), ms: Date.now() - started });
        setHistory((prev) =>
          [
            {
              id: `${symbol}-${tf}-${Date.now()}`,
              symbol,
              timeframe: tf,
              direction: data.decision.direction,
              confidence: data.decision.confidence,
              at: Date.now(),
            },
            ...prev,
          ].slice(0, 12),
        );
        return data;
      } catch (cause) {
        setReasoning(null);
        setScanPhase("idle");
        setError(cause instanceof Error ? cause.message : "Analysis unavailable");
        return null;
      } finally {
        // A failed agent call is still a finished scan: waiting forever for a
        // model that already refused would hide a real verdict behind a spinner.
        setScanPhase((phase) => (phase === "scanning" ? "done" : phase === "reading" ? "idle" : phase));
        setAnalyzing(false);
        void loadUsage();
      }
    },
    // The playbook is part of the request, so it belongs in the dependency list:
    // a stale closure here would analyse with the previously selected strategy.
    // `runAgents` is awaited inside, so it has to be current too.
    [symbol, timeframe, scan.risk, scan.playbook, scan.mode, setScanToken, runAgents, loadUsage],
  );

  /* Best setup: the backend runs three timeframes through the engines and lets
     one model call rank them. The deterministic read of the winner is then
     loaded so the levels on the chart belong to that timeframe. */
  const bestSetup = useCallback(async () => {
    setAnalyzing(true);
    setScanToken((value) => value + 1);
    // The ranking call is itself a model call: from this click until the winning
    // timeframe has been read by the agents, there is no signal to publish, and
    // the previous card must not stand in for the new scan.
    setScanPhase("reading");
    setScanStartedAt(Date.now());
    setReasoning(null);
    try {
      const response = await fetch("/api/desk/markets/best-setup", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ symbol, risk: scan.risk, timeframes: ["5m", "15m", "30m", "1h"] }),
      });
      const body = await response.json();
      if (!body?.ok) throw new Error(body?.error?.message ?? "best setup unavailable");
      const data = body.data as BestSetup;
      if (!data.available) throw new Error("no timeframe had enough bars");
      const chosen = String(data.best.timeframe);
      const known = (TIMEFRAMES as readonly string[]).includes(chosen);
      if (known) setTimeframe(chosen as (typeof TIMEFRAMES)[number]);
      setBestNote({
        timeframe: data.best.timeframe,
        side: data.best.side,
        confidence: data.best.confidence,
        why: data.best.why,
        engine: data.engine,
        provider: data.llm && "provider" in data.llm ? (data.llm.provider as string) : null,
        elapsed: data.elapsed_ms,
      });
      await analyze(known ? (chosen as (typeof TIMEFRAMES)[number]) : timeframe, true);
    } catch (cause) {
      setScanPhase("idle");
      setError(cause instanceof Error ? cause.message : "best setup unavailable");
    } finally {
      setAnalyzing(false);
    }
  }, [analyze, symbol, timeframe, scan.risk]);

  const loadCalendar = useCallback(async () => {
    try {
      const response = await fetch("/api/desk/markets/calendar", { cache: "no-store" });
      const body = await response.json();
      if (!body?.ok) throw new Error("calendar unavailable");
      setEvents((body.data.events ?? []) as EconEvent[]);
      setCalendarOk(Boolean(body.data.available));
    } catch {
      setCalendarOk(false);
      setEvents([]);
    }
  }, []);

  const loadSentiment = useCallback(async () => {
    try {
      const response = await fetch(`/api/desk/markets/sentiment?symbol=${encodeURIComponent(symbol)}`, {
        cache: "no-store",
      });
      const body = await response.json();
      if (body?.ok) setSentiment(body.data as Sentiment);
    } catch {
      setSentiment(null);
    }
  }, [symbol]);

  useEffect(() => {
    void loadBars();
  }, [loadBars]);

  // A read belongs to one instrument + timeframe. Switching charts drops the old
  // read instead of silently keeping a stale verdict, and nothing is analysed
  // until the trader presses Analyze or Best setup.
  useEffect(() => {
    setReasoning(null);
    setBestNote(null);
    setError(null);
    setAgents(null);
    setAgentsError(null);
    setScanPhase("idle");
    setQuotaHit(null);
    setDeskCard(null);
    setCardAlerts([]);
    setCardCached(false);
    setCardFeedback(null);
    setJournalSaved(false);
    setDetail(null);
    setDetailOpen(false);
  }, [symbol, timeframe]);

  useEffect(() => {
    void loadUsage();
    // A plan can change in another tab; the counter is cheap, so it is refreshed
    // with the calendar rather than trusted to stay accurate on its own.
    const id = window.setInterval(() => void loadUsage(), 5 * 60_000);
    return () => window.clearInterval(id);
  }, [loadUsage]);

  useEffect(() => {
    void loadCalendar();
    const id = window.setInterval(() => void loadCalendar(), 5 * 60_000);
    return () => window.clearInterval(id);
  }, [loadCalendar]);

  useEffect(() => {
    void loadSentiment();
    const id = window.setInterval(() => void loadSentiment(), 60_000);
    return () => window.clearInterval(id);
  }, [loadSentiment]);

  useEffect(() => {
    // With a live tick stream the HTTP history only needs to catch up on closed
    // bars, so it backs off instead of polling every five seconds.
    const period = live.connected ? 20_000 : 5_000;
    const id = window.setInterval(() => {
      if (document.visibilityState === "hidden") return; // hidden tab: no work
      if (Date.now() < retryAtRef.current) return; // backing off after a failure
      void loadBars();
      setRefreshed((value) => value + 1);
    }, period);
    return () => window.clearInterval(id);
  }, [loadBars, live.connected]);

  useEffect(() => {
    setNow(Date.now());
    const id = window.setInterval(() => setNow(Date.now()), 15_000);
    return () => window.clearInterval(id);
  }, []);

  /* ── derived ──────────────────────────────────────────────────────── */
  // A bar the provider has confirmed closed replaces (or appends to) the HTTP
  // history, so a stale snapshot can never sit behind a newer confirmed close.
  const candles = useMemo(() => {
    const rows = payload?.candles ?? [];
    if (!live.closed || rows.length === 0) return rows;
    const last = rows[rows.length - 1];
    const incoming = { t: live.closed.t, o: live.closed.o, h: live.closed.h, l: live.closed.l, c: live.closed.c };
    if (incoming.t === last.t) return [...rows.slice(0, -1), incoming];
    if (incoming.t > last.t) return [...rows, incoming].slice(-300);
    return rows;
  }, [payload, live.closed]);

  // Drawings the AI made because the user asked for them. They belong to the
  // instrument/timeframe they were drawn on, so a switch clears them.
  const [aiDrawings, setAiDrawings] = useState<ChartDrawing[]>([]);
  useEffect(() => {
    setAiDrawings([]);
  }, [symbol, timeframe]);

  // What the AI needs to place drawings on real bars: the recent OHLC tail and
  // the swing highs/lows with exact bar timestamps (epoch ms). Kept compact
  // (arrays, capped counts) because the chat model has a fixed tokens-per-minute
  // request cap and a large JSON snapshot makes it reject the whole request.
  const chartDrawingContext = useMemo(() => {
    const recent_bars = candles
      .slice(-40)
      .map((bar) => [Math.round(bar.t), bar.o, bar.h, bar.l, bar.c] as const);
    const source = candles.slice(-120);
    const swings: Array<readonly [number, number, "high" | "low"]> = [];
    for (let i = 2; i < source.length - 2; i += 1) {
      const bar = source[i];
      const isHigh =
        bar.h >= source[i - 1].h &&
        bar.h >= source[i - 2].h &&
        bar.h >= source[i + 1].h &&
        bar.h >= source[i + 2].h &&
        (bar.h > source[i - 1].h || bar.h > source[i + 1].h);
      const isLow =
        bar.l <= source[i - 1].l &&
        bar.l <= source[i - 2].l &&
        bar.l <= source[i + 1].l &&
        bar.l <= source[i + 2].l &&
        (bar.l < source[i - 1].l || bar.l < source[i + 1].l);
      if (isHigh) swings.push([Math.round(bar.t), bar.h, "high"] as const);
      if (isLow) swings.push([Math.round(bar.t), bar.l, "low"] as const);
    }
    return { recent_bars, swings: swings.slice(-12) };
  }, [candles]);
  const decision = reasoning?.decision;
  const noTrade = !decision || isNoSetup(decision.direction);
  // A read belongs to the instrument and timeframe it was produced for. Drawing
  // XAUUSD levels over a BTCUSDT chart is how a trader enters at the wrong price.
  const readMatchesChart = Boolean(reasoning && reasoning.symbol === symbol && reasoning.timeframe === timeframe);
  const tradeable = Boolean(decision && !noTrade && readMatchesChart);

  // The card engine can want a resting limit while the read says NO SETUP (the two
  // systems are independent). Rather than hide the plan, the terminal shows the
  // card engine's own levels and marks the entry as a limit.
  const execution = reasoning?.execution ?? null;
  const executionPlan = useMemo(() => {
    if (!reasoning || !readMatchesChart || !execution) return null;
    if (execution.kind !== "RESTING" && execution.kind !== "TRADE_NOW") return null;
    if (execution.direction !== "BUY" && execution.direction !== "SELL") return null;
    const levels = [execution.entry, execution.stop, execution.tp1, execution.tp2];
    if (levels.some((level) => typeof level !== "number" || level <= 0)) return null;
    return {
      side: execution.direction === "BUY" ? ("LONG" as const) : ("SHORT" as const),
      entry: execution.entry as number,
      stop: execution.stop as number,
      tp1: execution.tp1 as number,
      tp2: execution.tp2 as number,
      tp3: execution.tp3 ?? null,
      rr: execution.rr ?? 0,
      kind: execution.kind,
      zone: execution.entry_zone ?? null,
    };
  }, [reasoning, readMatchesChart, execution]);
  // The engines can call a trade in 200ms; the model takes seconds. Nothing that
  // looks like a signal (the header chip, the plan card, the measures the ticket
  // would prefill) is published until the scan has actually finished — otherwise
  // the card appears and then contradicts itself when the agents answer.
  // Focus mode unmounts the dock: there is no report to wait for then, and no
  // "working" line on screen either.
  const scanSettled = scanPhase === "done" && (focus || !aiScanning);
  const cardOnChart = Boolean(deskCard && deskCard.symbol === symbol && deskCard.timeframe === timeframe);
  const cardRefused = Boolean(cardOnChart && deskCard!.kind === "REFUSED");
  const cardPlanMatch = Boolean(
    cardOnChart && deskCard!.kind !== "REFUSED" && decision && deskCard!.direction === decision.direction,
  );
  const planReady = tradeable && scanSettled && !cardRefused;
  // Only a trade-ready read is presented as a signal. The published card has the
  // final word on that (a cooldown or blackout downgrades it to PLAN / REFUSED).
  const signalReady = planReady && (cardPlanMatch ? deskCard!.kind === "TRADE_NOW" : decision?.trade_ready === true);
  // A read has landed for this exact symbol + timeframe and the scan has finished.
  // From that point the chart belongs to the verdict: a NO SETUP read must leave
  // no BUY/SELL plate on the bars, and the fallback indicator boxes must not
  // contradict the card that says the desk is waiting.
  const readSettled = Boolean(reasoning && readMatchesChart && scanSettled);
  // One flag for "work is happening", whatever half of it: the engines, the six
  // agents, or the written read the dock runs afterwards.
  const scanActive =
    !quotaHit && (analyzing || scanPhase === "reading" || scanPhase === "scanning" || aiScanning);
  const scanStage: ScanStage =
    scanPhase === "reading" ? "reading" : scanPhase === "scanning" || agentsBusy ? "scanning" : "writing";

  const side = decision?.direction === "BUY" ? "LONG" : "SHORT";
  // The trade drawn on the chart, TradingView position-tool style: a reward band
  // from entry to TP2, a risk band from entry to the stop, and a price tag on each
  // level. Only once the scan has settled — the geometry is the verdict.
  // ── whose entry wins ─────────────────────────────────────────────────
  // The desk's card is the published signal; the models may propose a pending
  // level, and when the desk validated it (`resolve_entry`) that level is a real
  // order — it keeps the card's stop and targets, so the whole plan stays coherent.
  // The chart, the card and the ticket all draw the same entry: two different
  // entries on one screen is how a trader buys the wrong price.
  const modelLimit = useMemo(() => {
    if (!signalReady || !aiLevels || aiLevels.order_type !== "LIMIT") return null;
    if (aiLevels.entry_source && !/model/i.test(aiLevels.entry_source)) return null;
    if (!decision || isNoSetup(decision.direction)) return null;
    const same = aiLevels.entry > 0 && Number.isFinite(aiLevels.entry);
    return same ? aiLevels : null;
  }, [signalReady, aiLevels, decision]);

  // What the models answered, in the desk's five answers. Shown next to the card
  // because a disagreement (models say NO SETUP, the card says LONG) is information.
  const modelVerdictChip = useMemo(() => {
    if (!aiVerdict) return null;
    const answer = aiVerdict.decision;
    const label =
      answer === "BUY_LIMIT"
        ? "BUY LIMIT"
        : answer === "SELL_LIMIT"
          ? "SELL LIMIT"
          : answer === "NO_SETUP"
            ? "NO SETUP"
            : answer ??
              (aiVerdict.side === "BUY" ? "BUY" : aiVerdict.side === "SELL" ? "SELL" : "NO SETUP");
    const tone: "buy" | "sell" | "none" = label.startsWith("BUY")
      ? "buy"
      : label.startsWith("SELL")
        ? "sell"
        : "none";
    const resting = answer === "BUY_LIMIT" || answer === "SELL_LIMIT";
    const level = resting ? aiVerdict.levels?.entry : null;
    return {
      label: level ? `${label} @ ${fmtPrice(level, digits)}` : label,
      tone,
      note: aiVerdict.no_setup_reason ?? aiVerdict.awaiting?.[0] ?? null,
    };
  }, [aiVerdict, digits]);

  // One set of levels for the card, the chart and the dock. The card engine's
  // resting plan (executionPlan) wins when it exists; a validated model limit
  // keeps the card's stop and targets; otherwise the read's own decision is used.
  const spot = quote?.price ?? payload?.candles.at(-1)?.c ?? null;
  const planEntry = cardPlanMatch ? deskCard!.entry : (modelLimit?.entry ?? executionPlan?.entry ?? decision?.entry ?? 0);
  const planStop = cardPlanMatch ? deskCard!.stop : modelLimit ? (decision?.stop ?? 0) : (executionPlan?.stop ?? decision?.stop ?? 0);
  const planTp1 = cardPlanMatch ? deskCard!.tp1 : modelLimit ? (decision?.tp1 ?? 0) : (executionPlan?.tp1 ?? decision?.tp1 ?? 0);
  const planTp2 = cardPlanMatch ? deskCard!.tp2 : modelLimit ? (decision?.tp2 ?? 0) : (executionPlan?.tp2 ?? decision?.tp2 ?? 0);
  const planTp3 = cardPlanMatch ? (deskCard!.tp3 ?? null) : (executionPlan?.tp3 ?? decision?.tp3 ?? null);
  const planOrderType: "MARKET" | "LIMIT" | "NONE" = cardPlanMatch
    ? deskCard!.kind === "RESTING"
      ? "LIMIT"
      : deskCard!.kind === "TRADE_NOW"
        ? "MARKET"
        : (decision?.order_type ?? "NONE")
    : (modelLimit?.order_type ??
      (executionPlan?.kind === "RESTING"
        ? "LIMIT"
        : executionPlan?.kind === "TRADE_NOW"
          ? "MARKET"
          : (decision?.order_type ?? "NONE")));

  // The band a resting limit was armed in, when the engine gave one: drawn as a
  // shaded zone on the chart; the exact entry line still sits inside it.
  const limitBand = useMemo<[number, number] | null>(() => {
    if (planOrderType !== "LIMIT") return null;
    const zone = (cardPlanMatch ? deskCard!.entry_zone : null) ?? executionPlan?.zone;
    if (zone && Number.isFinite(zone[0]) && Number.isFinite(zone[1]) && zone[0] !== zone[1]) return zone;
    const dz = decision?.entry_zone;
    if (dz && Number.isFinite(dz.top) && Number.isFinite(dz.bottom) && dz.top !== dz.bottom) {
      return [Math.min(dz.top, dz.bottom), Math.max(dz.top, dz.bottom)];
    }
    return null;
  }, [planOrderType, executionPlan, decision]);

  const positionPlan = planReady && decision
    ? {
        side: side as "LONG" | "SHORT",
        symbol,
        timeframe,
        entry: planEntry,
        stop: planStop,
        tp1: planTp1,
        tp2: planTp2,
        tp3: planTp3,
        rr: cardPlanMatch ? deskCard!.rr : executionPlan?.rr || decision.rr,
        confidence: decision.confidence ?? 0,
        digits,
        spot,
        orderKind: (cardPlanMatch
          ? deskCard!.kind
          : (executionPlan?.kind ?? reasoning?.execution?.kind ?? null)) as
          | "TRADE_NOW"
          | "RESTING"
          | "PLAN"
          | null,
        orderType: planOrderType,
        entryZone: limitBand,
        tierLabel: (cardPlanMatch ? deskCard!.tier_label : decision.tier_label) ?? null,
        engineLabel: (cardPlanMatch ? deskCard!.engine_label : decision.engine_label) ?? "SABAY Engine v26.0",
        grade: (cardPlanMatch ? deskCard!.grade : decision.grade) ?? null,
        strength: (cardPlanMatch ? deskCard!.strength : decision.strength) ?? null,
        tradeReady: cardPlanMatch ? deskCard!.kind === "TRADE_NOW" : (decision.trade_ready ?? null),
        warnings: (cardPlanMatch && deskCard!.cautions?.length ? deskCard!.cautions : decision.warnings) ?? [],
        exitPolicy: (cardPlanMatch ? deskCard!.exit_policy : null) ?? "scale out TP1, runner to TP2, final target TP3",
      }
    : null;

  const chartPosition: ChartPosition | null = signalReady
    ? {
        side: side as "LONG" | "SHORT",
        entry: planEntry,
        stop: planStop,
        tp1: planTp1,
        tp2: planTp2,
        tp3: planTp3,
        digits,
        from_ms: reasoning?.computed_at ?? null,
        order_type: planOrderType === "LIMIT" ? "LIMIT" : planOrderType === "MARKET" ? "MARKET" : null,
        entry_band: limitBand,
        spot,
      }
    : null;

  // Buy / sell labels on the bars: the current signal plate plus throttled session
  // scans and the EMA20/50 trend boxes. Opposite-side plates closer than 4 bars to
  // a newer plate are dropped (the newer/desk side wins), so the chart never shows
  // BUY and SELL next to each other after a whipsaw.
  const chartMarkers = useMemo(() => {
    if (!candles.length) return [];
    const times = candles.map((bar) => bar.t);
    const nearest = (ts: number) =>
      times.reduce((best, current) => (Math.abs(current - ts) < Math.abs(best - ts) ? current : best), times[0]);
    const barMs =
      candles.length > 1 ? Math.max(candles[candles.length - 1].t - candles[candles.length - 2].t, 60_000) : 900_000;
    const minGapMs = 4 * barMs;
    const priority: ChartMarker[] = [];
    // The plate for the read on screen is claimed first; three bars back from the
    // live edge keeps its text readable without floating far from the signal.
    if (signalReady && decision && !isNoSetup(decision.direction)) {
      const anchor = times[Math.max(0, times.length - 3)];
      priority.push({ t: anchor, side: decision.direction === "BUY" ? "BUY" : "SELL", label: side });
    }
    // Session scans and the EMA20/50 trend boxes exist only while no read has
    // settled on this chart (the chart is never silent while waiting for a scan).
    // Once a read lands — and especially when it says NO SETUP — they are dropped,
    // so the bars never show a signal the verdict does not publish.
    if (!readSettled) {
      // Session scans, newest first (history state is prepended).
      for (const scan of history) {
        if (isNoSetup(scan.direction) || scan.symbol !== symbol) continue;
        priority.push({ t: nearest(scan.at), side: scan.direction === "BUY" ? "BUY" : "SELL", label: "" });
      }
      // EMA20/50 trend boxes, newest first.
      for (const mark of [...chartSignals(candles)].reverse()) priority.push(mark);
    }

    const kept: ChartMarker[] = [];
    for (const mark of priority) {
      if (kept.some((item) => item.t === mark.t)) continue;
      if (kept.some((item) => item.side !== mark.side && Math.abs(item.t - mark.t) <= minGapMs)) continue;
      if (kept.some((item) => item.side === mark.side && Math.abs(item.t - mark.t) <= barMs)) continue;
      kept.push(mark);
    }
    return kept.sort((a, b) => a.t - b.t).slice(-8);
  }, [candles, history, decision, side, signalReady, symbol, readSettled]);

  const chartEvents: ChartEvent[] = useMemo(() => {
    if (!candles.length) return [];
    const from = candles[0].t;
    const to = candles[candles.length - 1].t;
    return events
      .filter((event) => event.ts >= from && event.ts <= to && event.impact === "High")
      .map((event) => ({ t: event.ts, text: event.short || event.title.slice(0, 8), impact: event.impact }));
  }, [events, candles]);

  const ageSeconds = quote && now ? Math.max(0, Math.round((now - quote.ts) / 1000)) : null;

  const deskNote = !calendarOk
    ? "Calendar provider is not answering — releases are hidden, not invented."
    : bestNote
      ? `Best setup: ${bestNote.side === "NO_TRADE" || bestNote.side === "NO_SETUP" ? "no setup" : bestNote.side} on ${bestNote.timeframe} · ${Math.round(
          bestNote.confidence * 100,
        )}% · ${bestNote.engine === "llm" ? bestNote.provider : "deterministic score"}`
      : planReady && decision
        ? signalReady
          ? `${decision.direction} read on ${symbol} ${timeframe} · ${decision.confidence}% confidence.`
          : `No trade-ready signal on ${symbol} ${timeframe} — ${decision.grade ? `grade ${decision.grade} · ` : ""}${decision.tier_label ?? "plan only"}.`
        : tradeable
        ? `${decision!.direction} read on ${symbol} ${timeframe} · ${decision!.confidence}% confidence.`
        : reasoning
          ? `No tradable setup on ${symbol} ${timeframe} — the desk waits for the evidence.`
          : "Scanning the book. Press Analyze for a read of this chart.";

  // A best-setup verdict belongs to the symbol it was computed for.
  useEffect(() => {
    setBestNote(null);
  }, [symbol]);

  // The plan the desk is reading: shown in the reason rail so the chart column
  // carries the controls only.
  const planChip = planReady
    ? {
        direction: decision!.direction,
        entry: planEntry,
        stop: planStop,
        tp1: planTp1,
        tp2: planTp2,
        tp3: planTp3,
        rr: cardPlanMatch ? deskCard!.rr : executionPlan?.rr || decision!.rr,
        confidence: decision!.confidence,
        order_type: planOrderType,
        spot,
      }
    : null;

  // What the chart assistant is allowed to know about the chart on screen: the
  // desk's own numbers for this symbol and timeframe, nothing else.
  const chartSnapshot = useMemo(
    () => ({
      symbol,
      timeframe,
      spot,
      recent_bars: chartDrawingContext.recent_bars,
      swings: chartDrawingContext.swings,
      ict_zones: ict.zones
        .filter((zone) => !zone.invalidated)
        .slice(-10)
        .map((zone) => ({
          group: zone.group,
          direction: zone.direction,
          low: zone.low,
          high: zone.high,
          from_ms: zone.from_ms ?? null,
          to_ms: zone.to_ms ?? null,
          label: zone.label,
        })),
      ict_lines: ict.lines.slice(-10).map((line) => ({
        kind: line.kind,
        price: line.price,
        at_ms: line.at_ms ?? null,
        label: line.label,
        side: line.side ?? null,
      })),
      engine: decision
        ? {
            direction: decision.direction,
            trade_ready: decision.trade_ready ?? null,
            confidence: decision.confidence,
            score: decision.score,
            grade: decision.grade ?? null,
            quality: decision.quality ?? null,
            tier_label: decision.tier_label ?? null,
            entry: decision.entry,
            stop: decision.stop,
            tp1: decision.tp1,
            tp2: decision.tp2,
            tp3: decision.tp3 ?? null,
            rr: decision.rr,
          }
        : null,
      plan: planChip,
      no_trade: noTrade,
      settled: readSettled,
      setup: reasoning?.setup ?? null,
      confluence: reasoning?.confluence ?? null,
      freshness: reasoning?.freshness ?? null,
      ict: reasoning?.ict?.summary ?? null,
      model_read: aiVerdict
        ? {
            side: aiVerdict.side,
            decision: aiVerdict.decision,
            levels: aiVerdict.levels ?? null,
            no_setup_reason: aiVerdict.no_setup_reason ?? null,
            awaiting: aiVerdict.awaiting ?? null,
          }
        : null,
      risk: scan.risk ?? null,
    }),
    [
      symbol,
      timeframe,
      spot,
      chartDrawingContext,
      ict.zones,
      ict.lines,
      decision,
      planChip,
      noTrade,
      readSettled,
      reasoning,
      aiVerdict,
      scan.risk,
    ],
  );

  // Honest freshness line from the card cache: a fresh answer or the same read
  // inside the current candle (which only refreshes after the candle closes).
  const freshNote = cardCached
    ? "Same analysis as a moment ago — a new read comes after this candle closes."
    : lastScan
      ? `Fresh analysis — answered in ${(lastScan.ms / 1000).toFixed(1)} s.`
      : null;

  const loadDetail = useCallback(async (cardId: string) => {
    setDetailLoading(true);
    setDetailError(null);
    try {
      const res = await deskApi.card(cardId);
      setDetail(res as CardDetailData);
    } catch (cause) {
      setDetailError(cause instanceof Error ? cause.message : "Card details unavailable.");
    } finally {
      setDetailLoading(false);
    }
  }, []);

  const openDetails = () => {
    if (!deskCard) return;
    setDetailTab("Indicators");
    setDetailOpen(true);
    void loadDetail(deskCard.id);
  };

  const armPlanAlerts = async () => {
    if (!deskCard) return;
    setCardBusy("arm");
    setCardFeedback(null);
    try {
      const res = await deskApi.armCard(deskCard.id);
      setDeskCard(res.card);
      setCardAlerts(res.alerts ?? []);
      const labels = res.added.map((row) => row.label).filter(Boolean);
      setCardFeedback({
        tone: "ok",
        text: labels.length
          ? `Alerts armed at ${labels.join(", ")}.`
          : "Alerts were already armed at entry, stop and TP1.",
      });
      if (detailOpen) void loadDetail(deskCard.id);
    } catch (cause) {
      setCardFeedback({ tone: "err", text: cause instanceof Error ? cause.message : "Alerts could not be armed." });
    } finally {
      setCardBusy(null);
    }
  };

  const addToJournal = async () => {
    if (!deskCard) return;
    setCardBusy("journal");
    setCardFeedback(null);
    try {
      const lines = [
        `Desk read: ${deskCard.kind.replace("_", " ")} ${deskCard.direction} ${deskCard.symbol} ${deskCard.timeframe}`,
        `Entry ${deskCard.entry} · Stop ${deskCard.stop} · TP1 ${deskCard.tp1} · TP2 ${deskCard.tp2}${
          deskCard.tp3 != null ? ` · TP3 ${deskCard.tp3}` : ""
        } · R:R 1:${deskCard.rr}`,
        `Valid until ${deskCard.valid_until_label} · Cancelled if ${deskCard.cancel_if}`,
        `Engine ${deskCard.engine_label ?? deskCard.engine ?? "SABAY"}${deskCard.grade ? ` · grade ${deskCard.grade}` : ""}${
          typeof deskCard.strength === "number" ? ` · ${Math.round(deskCard.strength * 100)}/100` : ""
        }`,
        deskCard.reasoning,
        deskCard.structure,
        deskCard.smart_money,
        deskCard.cautions.length ? `Cautions: ${deskCard.cautions.join(" | ")}` : "",
      ].filter(Boolean);
      await deskApi.addJournal({
        symbol: deskCard.symbol,
        side: deskCard.direction,
        setup: `${deskCard.kind.replace("_", " ")} ${deskCard.direction} ${deskCard.symbol} ${deskCard.timeframe}`.slice(
          0,
          60,
        ),
        body: lines.join("\n").slice(0, 3900),
      });
      setJournalSaved(true);
      setCardFeedback({ tone: "ok", text: "Saved to your journal." });
    } catch (cause) {
      setCardFeedback({ tone: "err", text: cause instanceof Error ? cause.message : "Could not save to the journal." });
    } finally {
      setCardBusy(null);
    }
  };

  const recheckCard = async () => {
    if (!deskCard) return;
    setCardBusy("recheck");
    setCardFeedback(null);
    try {
      const res = await deskApi.recheck(deskCard.id);
      setDeskCard(res.card);
      setCardFeedback({ tone: res.outcome === "live" ? "ok" : "warn", text: res.message });
      if (detailOpen) void loadDetail(deskCard.id);
    } catch (cause) {
      const quota = cause instanceof DeskApiError && cause.code === "quota_exceeded";
      setCardFeedback({
        tone: quota ? "warn" : "err",
        text: cause instanceof Error ? cause.message : "Re-check failed.",
      });
    } finally {
      setCardBusy(null);
    }
  };

  const refusedTitle = deskCard?.refusal_reason?.startsWith("news_blackout")
    ? "news-window guard"
    : deskCard?.refusal_reason?.startsWith("cooldown")
      ? "stop-streak cooldown"
      : "risk validation";
  const refusedReason =
    deskCard?.cautions?.[0] ?? "The desk refused this read; no entries are published right now.";

  return (
    <div className="flex h-full min-h-0 w-full flex-1 flex-col overflow-hidden max-md:h-auto max-md:overflow-visible bg-[#12161d] text-[#d5dbd1] [-webkit-font-smoothing:subpixel-antialiased] [text-rendering:optimizeLegibility]">
      <div className="flex min-h-0 flex-1 max-md:flex-col">
        {focus ? null : (
        <MarketWatch
          items={watchItems}
          quotes={market.quotes}
          selected={symbol}
          onSelect={setSymbol}
          live={market.live}
          deskState={signalReady ? "READY" : planReady ? "PLAN" : tradeable ? "SCAN" : "IDLE"}
          deskNote={deskNote}
          signal={signalReady ? `${decision!.direction} ${symbol} · ${timeframe}` : planReady ? "plan only" : "none"}
        />
        )}

        <div className="deck-scroll flex min-w-0 flex-1 flex-col overflow-y-auto max-md:contents">
          {/* ── instrument header ─────────────────────────────────────── */}
          <header className="flex flex-wrap items-center gap-x-3 gap-y-1.5 border-b border-[#f2f5f9]/[0.10] bg-[#141a26] px-3.5 py-2.5">
            <Link
              href="/dashboard"
              aria-label="Back to the desk"
              className="grid h-7 w-7 shrink-0 place-items-center rounded-md border border-[#f2f5f9]/[0.12] text-[#8d99a6] transition-colors hover:border-[#f2f5f9]/30 hover:text-[#f2f5f9]"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
            </Link>

            <TradingViewLogo symbol={symbol} size={30} className="shrink-0" />

            <div className="min-w-0 flex-1 overflow-hidden max-md:min-w-[170px]">
              <div className="flex items-center gap-1.5">
                <h1 className="font-display text-[16px] leading-none font-extrabold tracking-[-0.02em] text-[#d5dbd1]">{symbol}</h1>
                <span className="font-mono text-[12px] tracking-[0.12em] text-[#8d99a6] uppercase">{meta.label}</span>
              </div>
              <div className="mt-1.5 flex flex-wrap items-baseline gap-x-1.5 gap-y-1">
                <span className="font-display text-[26px] leading-none font-extrabold tracking-[-0.03em] tabular-nums text-[#d5dbd1]">
                  {spot ? fmtPrice(spot, digits) : "—"}
                </span>
                <span
                  className={cn(
                    "rounded px-1 py-[1px] font-mono text-[12px] tabular-nums",
                    (quote?.change_pct ?? 0) >= 0 ? "bg-[#0ecb81]/10 text-[#0ecb81]" : "bg-[#f6465d]/10 text-[#f6465d]",
                  )}
                >
                  {quote ? fmtChange(quote.change_pct) : "—"}
                </span>
                <span className="flex shrink-0 items-center gap-1 font-mono text-[12px] whitespace-nowrap text-[#8d99a6]">
                  <span className={cn("h-1.5 w-1.5 rounded-full", quote ? "bg-[#0ecb81]" : "bg-[#f6465d]")} />
                  {quote ? (quote.data_status ?? "live").toLowerCase() : "offline"}
                </span>
              </div>
            </div>

            {/* Phone symbol picker: the watchlist rail is hidden below lg,
                so the symbol is chosen here instead. */}
            <select
              aria-label="Symbol"
              value={symbol}
              onChange={(event) => setSymbol(event.target.value)}
              className="h-8 rounded-lg border border-[#f2f5f9]/[0.14] bg-[#141a26] px-2 font-mono text-[12px] text-[#f2f5f9] outline-none lg:hidden"
            >
              {Array.from(new Set([symbol, ...watchItems.map((item) => item.id)])).map((id) => (
                <option key={id} value={id} className="bg-[#141a26]">
                  {id}
                </option>
              ))}
            </select>

            <div className="ml-1 flex shrink-0 items-center gap-0.5 rounded-lg border border-[#f2f5f9]/[0.10] bg-[#f2f5f9]/[0.03] p-0.5">
              {TF_ROW.filter((tf) => (TIMEFRAMES as readonly string[]).includes(tf)).map((tf) => (
                <button
                  key={tf}
                  type="button"
                  onClick={() => setTimeframe(tf)}
                  className={cn(
                    "rounded px-1.5 py-[3px] font-mono text-[12px] transition-colors",
                    timeframe === tf
                      ? "bg-[#f2f5f9]/[0.12] text-[#f2f5f9]"
                      : "text-[#8d99a6] hover:text-[#c2c9d2]",
                  )}
                >
                  {tf}
                </button>
              ))}
            </div>

            {signalReady ? (
              <div
                className={cn(
                  "ml-1 flex shrink-0 items-center gap-2 rounded-lg border px-2.5 py-1.5",
                  decision!.direction === "BUY"
                    ? "border-[#0ecb81]/25 bg-[#0ecb81]/[0.07]"
                    : "border-[#f6465d]/25 bg-[#f6465d]/[0.07]",
                )}
              >
                <span
                  className={cn(
                    "grid h-6 w-6 place-items-center rounded-md font-mono text-[12px] leading-none",
                    decision!.direction === "BUY" ? "bg-[#0ecb81]/20 text-[#0ecb81]" : "bg-[#f6465d]/20 text-[#f6465d]",
                  )}
                >
                  {decision!.direction === "BUY" ? "▲" : "▼"}
                </span>
                <span className="leading-tight">
                  <span
                    className={cn(
                      "block font-mono text-[12px] tracking-[0.12em] uppercase",
                      decision!.direction === "BUY" ? "text-[#0ecb81]" : "text-[#f6465d]",
                    )}
                  >
                    {side} {planOrderType === "LIMIT" ? "limit" : "position"}
                    {decision!.trade_ready === true ? (
                      <span className="ml-1.5 text-[#0ecb81]">· trade ready</span>
                    ) : (
                      <span className="ml-1.5 text-[#f0b90b]">· plan only</span>
                    )}
                  </span>
                  <span className="block font-mono text-[12px] tabular-nums text-[#c2c9d2]">
                    {planOrderType === "LIMIT" ? `limit ${fmtPrice(planEntry, digits)}` : fmtPrice(planEntry, digits)} →{" "}
                    {fmtPrice(planTp1, digits)} · R:R 1:{executionPlan?.rr || decision!.rr}
                  </span>
                </span>
              </div>
            ) : planReady && decision ? (
              <div className="ml-1 flex shrink-0 items-center gap-2 rounded-lg border border-[#f2f5f9]/[0.12] bg-[#f2f5f9]/[0.03] px-2.5 py-1.5">
                <span className="grid h-6 w-6 place-items-center rounded-md bg-[#f0b90b]/[0.14] font-mono text-[12px] leading-none text-[#f0b90b]">
                  —
                </span>
                <span className="leading-tight">
                  <span className="block font-mono text-[11px] tracking-[0.12em] text-[#b3bbaf] uppercase">
                    no trade-ready signal
                  </span>
                  <span className="block font-mono text-[11px] text-[#8d99a6]">
                    {decision.quality === "high" ? "full gate" : decision.quality === "medium" ? "partial gate" : "weak gate"}
                    {decision.grade ? ` · grade ${decision.grade}` : ""}
                    {typeof decision.strength === "number" ? ` · ${Math.round(decision.strength * 100)}/100` : ""}
                  </span>
                </span>
              </div>
            ) : null}

            <div className="ml-auto flex items-center gap-1.5">
              {/* What is left of the plan, from the same row the API enforces. */}
              {planUsage ? (
                <Link
                  href="/dashboard/subscription"
                  title={
                    planUsage.unlimited
                      ? `${planUsage.plan} plan · unlimited reads`
                      : `${planUsage.usage.signals.left} of ${planUsage.usage.signals.limit} signals left today · ${planUsage.usage.credits.left} of ${planUsage.usage.credits.limit} credits`
                  }
                  className={cn(
                    "mr-1 flex shrink-0 items-center gap-1.5 rounded-lg border px-2 py-[5px] font-mono text-[11px] tracking-[0.06em] whitespace-nowrap transition-colors max-lg:hidden",
                    planUsage.unlimited
                      ? "border-[#f0b90b]/30 bg-[#f0b90b]/[0.07] text-[#f0b90b]"
                      : planUsage.usage.signals.left === 0
                        ? "border-[#f6465d]/35 bg-[#f6465d]/[0.08] text-[#f6465d] hover:border-[#f6465d]/60"
                        : "border-[#f2f5f9]/[0.12] text-[#c2c9d2] hover:border-[#f0b90b]/40 hover:text-[#f0b90b]",
                  )}
                >
                  <span className="uppercase">{planUsage.plan}</span>
                  <span aria-hidden className="h-2.5 w-px bg-current opacity-25" />
                  <span className="tabular-nums">
                    {planUsage.unlimited
                      ? "∞ reads"
                      : `${planUsage.usage.signals.left}/${planUsage.usage.signals.limit} reads`}
                  </span>
                  <span aria-hidden className="h-2.5 w-px bg-current opacity-25" />
                  <span className="tabular-nums text-[#8d99a6]">
                    {planUsage.unlimited ? "∞ cr" : `${planUsage.usage.credits.left} cr`}
                  </span>
                </Link>
              ) : null}
              <select
                value={profile}
                onChange={(event) => setProfile(event.target.value as typeof profile)}
                aria-label="Risk profile"
                title="Risk profile: position size, evidence bar, stop ceiling"
                className="h-[30px] shrink-0 rounded-lg border border-[#f2f5f9]/[0.12] bg-[#232a35] px-1.5 font-mono text-[11px] text-[#c8d1c4]"
              >
                <option value="low">Low</option>
                <option value="medium">Medium</option>
                <option value="high">High</option>
              </select>
              <select
                value={style}
                onChange={(event) => setStyle(event.target.value as typeof style)}
                aria-label="Trading style"
                title="Trading style: timeframes, target scale, expiry"
                className="h-[30px] shrink-0 rounded-lg border border-[#f2f5f9]/[0.12] bg-[#232a35] px-1.5 font-mono text-[11px] text-[#c8d1c4]"
              >
                <option value="scalper">Scalper</option>
                <option value="intraday">Intraday</option>
                <option value="swing">Swing</option>
              </select>
              <button
                type="button"
                onClick={() => setSizingOpen((value) => !value)}
                aria-expanded={sizingOpen}
                aria-controls="terminal-sizing"
                title="Account and contract specs for position sizing (optional; never invented)"
                className={cn(
                  "h-[30px] shrink-0 rounded-lg border px-2 font-mono text-[11px] tracking-[0.08em] uppercase transition-colors",
                  sizingRequest.ready
                    ? "border-[#0ecb81]/45 bg-[#0ecb81]/10 text-[#0ecb81]"
                    : sizingOpen
                      ? "border-[#f0b90b]/45 bg-[#f0b90b]/10 text-[#f0b90b]"
                      : "border-[#f2f5f9]/[0.12] text-[#8d99a6] hover:border-[#f2f5f9]/30 hover:text-[#f2f5f9]",
                )}
              >
                sizing
              </button>
              <button
                type="button"
                onClick={() => void ict.explain()}
                disabled={ict.explaining}
                aria-label="Explain the zones with the model"
                title="Ask the model which zones matter (engine geometry, model narration)"
                className={cn(
                  "grid h-[30px] w-[30px] place-items-center rounded-lg border transition-colors disabled:opacity-40",
                  ict.explanation
                    ? "border-[#f0b90b]/45 bg-[#f0b90b]/10 text-[#f0b90b]"
                    : "border-[#f2f5f9]/[0.12] text-[#8d99a6] hover:border-[#f2f5f9]/30 hover:text-[#f2f5f9]",
                )}
              >
                {ict.explaining ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
              </button>
              <button
                type="button"
                onClick={() => setFocus((value) => !value)}
                aria-pressed={focus}
                aria-label={focus ? "Show the side panels" : "Focus the chart"}
                title={focus ? "Show watchlist and AI panel" : "Focus: chart only"}
                className={cn(
                  "grid h-[30px] w-[30px] place-items-center rounded-lg border transition-colors",
                  focus
                    ? "border-[#f0b90b]/45 bg-[#f0b90b]/10 text-[#f0b90b]"
                    : "border-[#f2f5f9]/[0.12] text-[#8d99a6] hover:border-[#f2f5f9]/30 hover:text-[#f2f5f9]",
                )}
              >
                {focus ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
              </button>
              <Link
                href="/dashboard/alerts"
                aria-label="Alerts"
                className="grid h-[30px] w-[30px] place-items-center rounded-lg border border-[#f2f5f9]/[0.12] text-[#8d99a6] transition-colors hover:border-[#f2f5f9]/30 hover:text-[#f2f5f9]"
              >
                <Bell className="h-3.5 w-3.5" />
              </Link>
            </div>
          </header>

          {symbol === "XAUUSD" ? (
            <GoldFocus
              timeframe={timeframe}
              onPick={(next) => {
                if ((TIMEFRAMES as readonly string[]).includes(next)) {
                  setTimeframe(next as (typeof TIMEFRAMES)[number]);
                }
              }}
            />
          ) : null}

          {/* one-line market read: session, 24h range, ATR regime, fear & greed, next release, feed */}
          <MarketStrip
            candles={candles}
            digits={digits}
            spot={spot}
            changePct={quote?.change_pct ?? null}
            feed={liveBadge ?? feed}
            sentiment={sentiment}
            events={events}
            now={now}
            timeframe={timeframe}
          />

          {/* chart stage — the chart is the page, so it takes every pixel the
              dock and the header do not need. Sized to the viewport so the
              terminal fills the screen on first paint; the read sits beneath. */}
          <div className="relative h-[calc(100dvh-330px)] min-h-[440px] flex-none max-md:h-[64vh] max-md:min-h-[420px] bg-[#10151c] [background-image:radial-gradient(120%_80%_at_50%_-10%,rgba(53,199,154,0.055),transparent_60%)]">
            <div className="absolute top-2 left-2 z-20 flex w-[252px] flex-col gap-2">
              {quotaHit ? (
                <div className="w-[16.5rem] rounded-xl border border-[#f6465d]/35 bg-[#12100f]/95 px-3 py-2.5 backdrop-blur-sm">
                  <p className="flex items-center gap-1.5 font-mono text-[11px] tracking-[0.12em] text-[#f6465d] uppercase">
                    <span aria-hidden>!</span> limit reached
                  </p>
                  <p className="mt-1.5 text-[13px] leading-snug text-[#d5dbd1]">{quotaHit.message}</p>
                  <p className="mt-1 font-mono text-[11px] text-[#8d99a6]">
                    {planUsage
                      ? `${planUsage.usage.signals.used}/${planUsage.usage.signals.limit} signals · ${planUsage.usage.credits.used}/${planUsage.usage.credits.limit} credits used today`
                      : "Allowances reset at midnight GMT+7."}
                  </p>
                  <Link
                    href="/dashboard/subscription"
                    className="mt-2 flex items-center justify-center rounded-lg bg-gradient-to-b from-[#f3e2be] to-[#cfa964] px-2.5 py-1.5 font-mono text-[11px] font-semibold tracking-[0.08em] text-[#1a1d23] uppercase"
                  >
                    Upgrade the plan
                  </Link>
                </div>
              ) : scanActive ? (
                /* The left of the chart is where the trader already looks, so the
                   scan reports there: stages, a beam and the seconds it has run. */
                <ScanPanel
                  stage={scanStage}
                  startedAt={scanStartedAt}
                  symbol={symbol}
                  timeframe={timeframe}
                />
              ) : cardRefused && deskCard ? (
                <RefusedCard
                  title={`${symbol} · ${timeframe} · ${refusedTitle}`}
                  reason={refusedReason}
                  detail={
                    scanSettled
                      ? "No entry is published until the window clears. The read is shown for context only."
                      : "The desk is still reading the chart…"
                  }
                />
              ) : signalReady && positionPlan ? (
                <PositionCard plan={positionPlan} />
              ) : planReady && positionPlan && decision ? (
                <PlanOnlyCard
                  plan={positionPlan}
                  reason={
                    (cardPlanMatch ? deskCard?.cautions?.[0] : null) ??
                    decision.warnings?.[0] ??
                    decision.tier_label ??
                    "This read is a plan, not a trade-ready signal."
                  }
                  grade={cardPlanMatch ? deskCard?.grade : decision.grade}
                  strength={cardPlanMatch ? deskCard?.strength : decision.strength}
                  quality={decision.quality}
                />
              ) : (
                <NoPositionCard busy={analyzing} />
              )}
              {deskCard && cardOnChart && scanSettled && !scanActive && !quotaHit ? (
                <PlanLifecycle
                  card={deskCard}
                  alerts={cardAlerts}
                  digits={digits}
                  busy={cardBusy}
                  feedback={cardFeedback}
                  journalSaved={journalSaved}
                  onArm={() => void armPlanAlerts()}
                  onJournal={() => void addToJournal()}
                  onDetails={openDetails}
                  onRecheck={() => void recheckCard()}
                />
              ) : null}
            </div>
            {sizingOpen ? (
              <div
                id="terminal-sizing"
                className="absolute top-2 right-2 z-30 w-[17.5rem] rounded-xl border border-[#f2f5f9]/[0.14] bg-[#151a22]/[0.97] p-3 font-mono text-[11px] text-[#c8d1c4] backdrop-blur-sm"
              >
                <div className="flex items-center justify-between">
                  <span className="tracking-[0.14em] text-[#f0b90b] uppercase">position sizing</span>
                  <button
                    type="button"
                    onClick={() => setSizingOpen(false)}
                    aria-label="Close position sizing"
                    className="text-[#8d99a6] hover:text-[#f2f5f9]"
                  >
                    ✕
                  </button>
                </div>
                <p className="mt-1 text-[11px] leading-relaxed text-[#8d99a6]">
                  Optional. Fill your own balance and broker contract specs; nothing is sent until you run a scan.
                </p>
                <div className="mt-2 grid grid-cols-2 gap-1.5">
                  {(
                    [
                      ["balance", "balance", "10000"],
                      ["risk_percent", "risk %", "0.75"],
                      ["contract_size", "contract size", "100"],
                      ["tick_size", "tick size", "0.01"],
                      ["tick_value", "tick value", "1"],
                      ["min_lot", "min lot", "0.01"],
                      ["lot_step", "lot step", "0.01"],
                    ] as const
                  ).map(([key, label, placeholder]) => (
                    <label key={key} className="flex flex-col gap-0.5">
                      <span className="text-[11px] tracking-[0.08em] text-[#8d99a6] uppercase">{label}</span>
                      <input
                        type="number"
                        inputMode="decimal"
                        min="0"
                        step="any"
                        value={sizingFields[key]}
                        placeholder={placeholder}
                        onChange={(event) =>
                          setSizingFields((prev) => ({ ...prev, [key]: event.target.value }))
                        }
                        className="h-6 w-full rounded border border-[#f2f5f9]/[0.14] bg-[#10151c] px-1.5 text-[11px] tabular-nums text-[#f2f5f9] outline-none focus:border-[#f0b90b]/50"
                      />
                    </label>
                  ))}
                </div>
                <p className="mt-2 border-t border-[#f2f5f9]/[0.08] pt-1.5 text-[11px] text-[#8d99a6]">
                  {sizingRequest.ready
                    ? "Sizing will be computed from these inputs on the next scan."
                    : "Balance + risk % + contract size, tick size and tick value are required for a lot size."}
                  {agents?.risk?.sizing
                    ? (() => {
                        const s = agents.risk.sizing as Record<string, unknown>;
                        if (s.status === "ok" && s.lots != null) {
                          return ` Last result: ${String(s.lots)} lots (risk ${String(s.risk_money ?? "—")}).`;
                        }
                        if (s.reason) return ` Last result: ${String(s.reason)}.`;
                        return null;
                      })()
                    : null}
                </p>
              </div>
            ) : null}
            <div className="absolute inset-0 px-1 pt-1 pb-1">
              {candles.length ? (
                <>
                  <CandleChart
                    fill
                    candles={candles}
                    forming={live.forming ?? payload?.forming ?? null}
                    digits={digits}
                    markers={chartMarkers}
                    position={chartPosition}
                    watermark={false}
                    seriesKey={`${symbol}:${timeframe}:${payload?.source?.provider ?? "none"}`}
                    zones={smcZones}
                    zoneLines={smcBreaks}
                    drawings={aiDrawings}
                    className="!h-full !rounded-none !border-0 !bg-transparent"
                  />

                  {/* The legend names only what is drawn. */}
                  <div className="pointer-events-none absolute bottom-8 left-2 z-10 flex flex-wrap items-center gap-1.5">
                    {aiDrawings.length ? (
                      <button
                        type="button"
                        onClick={() => setAiDrawings([])}
                        title="Clear the drawings the AI made on the chart"
                        className="pointer-events-auto inline-flex items-center gap-1.5 rounded border border-[var(--accent)]/40 bg-[var(--accent-soft)] px-1.5 py-[2px] font-mono text-[11px] tracking-[0.08em] uppercase text-[var(--accent)] backdrop-blur-sm transition-colors hover:border-[var(--accent)]"
                      >
                        <Sparkles className="h-2.5 w-2.5" />
                        AI drawings
                        <span className="tabular-nums">{aiDrawings.length}</span>
                        <span className="opacity-70">· clear</span>
                      </button>
                    ) : null}
                  </div>
                </>
              ) : (
                <div className="grid h-full place-items-center">
                  <span className="flex items-center gap-2 font-mono text-[12px] tracking-[0.12em] text-[#8d99a6] uppercase">
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    {error ?? "loading live bars"}
                  </span>
                </div>
              )}
            </div>

            {ict.explanation ? (
              <div className="absolute right-20 bottom-10 z-20 max-h-[46%] w-[290px] overflow-auto rounded-lg border border-[#f0b90b]/30 bg-[#232a35]/95 p-3 shadow-lg backdrop-blur">
                <div className="mb-1.5 flex items-center gap-2">
                  <span className="font-mono text-[11px] tracking-[0.14em] text-[#f0b90b] uppercase">Zone read</span>
                  <span
                    className={cn(
                      "rounded px-1 py-0.5 font-mono text-[11px] tracking-[0.1em] uppercase",
                      ict.explanation.grounded
                        ? "bg-[#0ecb81]/15 text-[#0ecb81]"
                        : "bg-[#f6465d]/15 text-[#f6465d]",
                    )}
                  >
                    {ict.explanation.grounded ? "grounded" : "ungrounded"}
                  </span>
                  <button
                    type="button"
                    onClick={ict.clearExplanation}
                    aria-label="Close zone read"
                    className="ml-auto font-mono text-[11px] text-[#7c8794] hover:text-[#f2f5f9]"
                  >
                    x
                  </button>
                </div>
                {ict.explanation.available ? (
                  <p className="whitespace-pre-wrap font-mono text-[11px] leading-relaxed text-[#c8d1c4]">
                    {ict.explanation.text}
                  </p>
                ) : (
                  <p className="font-mono text-[11px] text-[#7c8794]">
                    No narration: {ict.explanation.reason ?? "unavailable"}
                  </p>
                )}
                {ict.explanation.unsupported_citations?.length ? (
                  <p className="mt-1.5 font-mono text-[11px] text-[#f6465d]">
                    ignored invented ids: {ict.explanation.unsupported_citations.join(", ")}
                  </p>
                ) : null}
                {ict.summary ? (
                  <p className="mt-1.5 font-mono text-[11px] text-[#7c8794]">
                    {ict.summary.zones} zones / {ict.summary.lines} lines
                  </p>
                ) : null}
              </div>
            ) : null}

          </div>

          {/* The dock is a work surface, not an entrance. Wrapping it in the
              scroll-reveal left Analyze / Best setup at opacity 0 inside this
              overflow-hidden workspace: the buttons existed but were invisible. */}
          <AnalysisDock
            symbol={symbol}
            timeframe={timeframe}
            digits={digits}
            onAnalyze={() => void analyze()}
            onBestSetup={() => void bestSetup()}
            quotaLeft={planUsage && !planUsage.unlimited ? planUsage.usage.signals.left : null}
            busy={analyzing}
            reasoning={reasoning}
            error={error}
            lastScan={lastScan}
            events={events}
            now={now}
            open={dockOpen}
            onOpen={setDockOpen}
            readNote={
              reasoning
                ? noTrade
                  ? "no gated setup" // the full reason sits in the why-strip below
                  : null
                : null
            }
            freshNote={freshNote}
            modelVerdict={modelVerdictChip}
            plan={planChip}
          />

          {/* the only chrome at the bottom: source of the bars, then the clock. */}
          <div className="flex items-center gap-2 border-t border-[#f2f5f9]/[0.06] bg-[#12161d] px-3 py-[3px]">
            <span className="truncate font-mono text-[11px] text-[#5f685c]">
              {symbol} · {timeframe} · {payload?.source?.provider ?? "feed"} · {candles.length} bars
              {payload?.source?.note ? ` · ${payload.source.note}` : ""}
            </span>
            <span className="ml-auto shrink-0 font-mono text-[11px] tabular-nums text-[#5f685c]">
              {now ? new Date(now).toLocaleTimeString() : ""}
            </span>
          </div>


          {/* the whole read — a full-width board under the chart */}
        {focus ? null : (
        <LlmReasoning
            wide
          symbol={symbol}
          timeframe={timeframe}
          digits={digits}
          plan={planChip}
          reasoning={reasoning}
          agents={agents}
          agentsBusy={agentsBusy}
          agentProgress={agentProgress}
          onScanStateChange={setAiScanning}
          onRead={setAiVerdict}
          analyzing={analyzing}
          scanToken={scanToken}
          onAnalyze={() => void analyze()}
          risk={scan.risk}
          sentiment={sentiment}
          events={events}
          now={now}
          memory={memory}
        />
        )}
        </div>

        {focus ? null : (
        <ChartAi
          symbol={symbol}
          timeframe={timeframe}
          snapshot={chartSnapshot}
          ready={readSettled}
          resetKey={`${symbol}:${timeframe}:${scanToken}`}
          onDrawings={(drawn) =>
            // A fresh drawing reply replaces the previous AI set: otherwise an
            // old FVG/BSL layout stays on the chart and looks like the answer
            // to the new request ("key levels" appeared to draw FVG).
            setAiDrawings(
              drawn.map((drawing, index) => ({
                ...drawing,
                id: drawing.id ?? `ai-${Date.now()}-${index}`,
              })),
            )
          }
        />
        )}
      </div>
      <CardDetail
        open={detailOpen}
        detail={detail}
        loading={detailLoading}
        error={detailError}
        digits={digits}
        tab={detailTab}
        onTab={setDetailTab}
        onClose={() => setDetailOpen(false)}
      />
    </div>
  );
}
