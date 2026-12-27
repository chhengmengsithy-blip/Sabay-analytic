"use client";

/**
 * Chart — a chart, and nothing else on the glass.
 *
 * Two feed loops and no controls beyond the instrument:
 *
 *   bars    GET /markets/candles            15 s, backs off, keeps the last good
 *   plan    GET /markets/plan               30 s, the shared structural gate ladder
 *                                           (same decision Terminal and Chart Analyzer use)
 *   sweep   POST /strategies/scan           20 s, rail dots only, cached per closed bar
 *   history GET /signals                    15 s, every stored signal for this pair
 *
 * The shared structural plan for the pair on screen is drawn as a trade — the entry,
 * the stop and the two targets the same way the position tool draws them — so the
 * reader sees LONG/SHORT and its levels without asking. No model is called here and
 * there is nothing to click: one engine, one plan across the desk.
 *
 * Colours are inline because the app's theme rules repaint utility backgrounds on
 * this route, and a chart must not depend on cascade order.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Loader2, Maximize2, Minimize2 } from "lucide-react";

import {
  CandleChart,
  type Candle,
  type ChartMarker,
  type ChartPosition,
} from "@/components/app/candles-chart";
import { SYMBOLS, TIMEFRAMES } from "@/lib/desk-constants";
import { fmtChange, fmtPrice, useLiveMarket } from "@/lib/market";

type CandlesPayload = {
  candles: Candle[];
  forming?: Candle | null;
  live: boolean;
  digits: number;
  data_status?: "LIVE" | "DELAYED" | "STALE" | "OFFLINE" | "UNAVAILABLE";
  source?: { provider?: string; ticker?: string; note?: string };
};

type ScanRow = {
  symbol: string;
  timeframe: string;
  decision: string;
  drawable: boolean;
  side?: "BUY" | "SELL" | null;
  entry?: number | null;
  stop?: number | null;
  tp1?: number | null;
  tp2?: number | null;
  tp3?: number | null;
  tp4?: number | null;
  tp5?: number | null;
  rr?: number | null;
  score?: number | null;
  grade?: string | null;
  watchlist?: number;
  family?: string | null;
  bar_ms?: number;
  price?: number | null;
};

type PlanRow = {
  symbol: string;
  timeframe: string;
  direction?: string | null;
  order_type?: string | null;
  entry?: number | null;
  stop?: number | null;
  tp1?: number | null;
  tp2?: number | null;
  tp3?: number | null;
  tp4?: number | null;
  tp5?: number | null;
  rr?: number | null;
  tier?: string | null;
  tier_label?: string | null;
  engine?: string | null;
  engine_version?: string | null;
  engine_label?: string | null;
  strength?: number | null;
  grade?: string | null;
  trade_ready?: boolean | null;
};

const C = {
  bg: "#10151c",
  panel: "#12161d",
  line: "rgba(238,241,234,0.08)",
  text: "#f2f5f9",
  body: "#c8d1c4",
  dim: "#8d99a6",
  faint: "#6f7a6c",
  gold: "#f0b90b",
  up: "#0ecb81",
  down: "#f6465d",
};

type SignalRow = {
  id: string;
  symbol: string;
  timeframe: string;
  direction: string;
  entry: number | null;
  stop: number | null;
  opened_at: number;
  state: string;
  source: string | null;
  conviction: string | null;
};

const BARS_MS = 15_000;
const SCAN_MS = 20_000;
/** While the sweep still has queued pairs, ask again sooner. */
const WARM_MS = 4_000;
const SIGNALS_MS = 15_000;
/**
 * Only a strong setup earns a label: the measured break-even score floor. Phone
 * notifications use the higher 0.72 cohort (see desk_broadcast) because they
 * interrupt; a chart you are already watching may show a break-even setup.
 */
const MIN_STRENGTH = 0.7;

function backoffMs(failures: number): number {
  return Math.min(60_000, 5_000 * 2 ** Math.max(0, Math.min(failures - 1, 4)));
}

/** The dev proxy answers with plain text when it dies mid-request; never trust JSON. */
async function readJson(response: Response): Promise<{ ok?: boolean; data?: unknown; error?: { message?: string } }> {
  const text = await response.text();
  try {
    return JSON.parse(text);
  } catch {
    throw new Error(`${response.status} ${text.slice(0, 60).trim() || response.statusText}`);
  }
}

export default function ChartPage() {
  const [symbol, setSymbol] = useState<string>(SYMBOLS[0].id);
  const [timeframe, setTimeframe] = useState<string>("15m");
  const [payload, setPayload] = useState<CandlesPayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [rows, setRows] = useState<ScanRow[]>([]);
  const [plan, setPlan] = useState<PlanRow | null>(null);
  const [pending, setPending] = useState(0);
  const pendingRef = useRef(0);
  const [full, setFull] = useState(false);
  const [signals, setSignals] = useState<SignalRow[]>([]);

  const lastGood = useRef<CandlesPayload | null>(null);
  const failures = useRef(0);
  const market = useLiveMarket();

  const meta = useMemo(() => SYMBOLS.find((item) => item.id === symbol) ?? SYMBOLS[0], [symbol]);

  // The sweep effect reads this through a ref: its interval must not restart on
  // every render just because the queue length changed.
  useEffect(() => {
    pendingRef.current = pending;
  }, [pending]);

  // Full screen is CSS, not the Fullscreen API: the shell keeps its state and the
  // chart simply covers it. Read after mount so the server HTML matches the client.
  useEffect(() => {
    setFull(window.localStorage.getItem("sabay.chart.full") === "1");
  }, []);

  const toggleFull = useCallback(() => {
    setFull((value) => {
      const next = !value;
      try {
        window.localStorage.setItem("sabay.chart.full", next ? "1" : "0");
      } catch {
        // private mode: the toggle still works for this visit
      }
      return next;
    });
  }, []);

  useEffect(() => {
    if (!full) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") toggleFull();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [full, toggleFull]);

  /* ── bars ──────────────────────────────────────────────────────── */
  const loadBars = useCallback(async () => {
    try {
      const response = await fetch(
        `/api/desk/markets/candles?symbol=${encodeURIComponent(symbol)}&timeframe=${encodeURIComponent(timeframe)}&count=800`,
        { cache: "no-store" },
      );
      if (!response.ok) throw new Error(`desk API ${response.status}`);
      const body = await readJson(response);
      if (!body?.ok || !body.data) throw new Error(body?.error?.message ?? "candles unavailable");
      const next = body.data as CandlesPayload;
      setPayload(next);
      lastGood.current = next;
      failures.current = 0;
      setError(null);
    } catch (cause) {
      failures.current += 1;
      setError(cause instanceof Error ? cause.message : "Candles unavailable");
      if (lastGood.current) setPayload(lastGood.current);
    } finally {
      setLoading(false);
    }
  }, [symbol, timeframe]);

  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;
    const tick = async () => {
      await loadBars();
      if (cancelled) return;
      timer = window.setTimeout(tick, failures.current ? backoffMs(failures.current) : BARS_MS);
    };
    setLoading(true);
    void tick();
    return () => {
      cancelled = true;
      if (timer) window.clearTimeout(timer);
    };
  }, [loadBars]);

  /* ── the plan on glass: the one shared gate-ladder decision ─────── */
  useEffect(() => {
    let cancelled = false;
    setPlan(null);
    const tick = async () => {
      if (document.visibilityState !== "visible") return;
      try {
        const response = await fetch(
          `/api/desk/markets/plan?symbol=${encodeURIComponent(symbol)}&timeframe=${encodeURIComponent(timeframe)}&risk=Medium`,
          { cache: "no-store" },
        );
        const body = await readJson(response);
        const next = body?.data as PlanRow | undefined;
        if (!cancelled && body?.ok && next) setPlan(next);
      } catch {
        // Keep the last plan on screen; the next tick retries.
      }
    };
    void tick();
    const timer = window.setInterval(tick, 30_000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [symbol, timeframe]);

  /* ── the sweep: every pair on the desk, once per closed bar ────── */
  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;
    const tick = async () => {
      if (document.visibilityState === "visible") {
        try {
          const response = await fetch("/api/desk/strategies/scan", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            cache: "no-store",
            body: JSON.stringify({
              timeframes: TIMEFRAMES,
              min_score: MIN_STRENGTH,
              // On a cold backend the sweep is 28 cycles; a 6 s budget returned 9 of
              // them, which on screen looked exactly like "there are no signals".
              budget_seconds: 14,
            }),
          });
          const body = await readJson(response);
          const data = body?.data as { rows?: ScanRow[]; pending?: number } | undefined;
          if (body?.ok && data?.rows?.length) {
            setRows(data.rows);
            setPending(data.pending ?? 0);
          }
        } catch {
          // Keep the labels already on the glass; the next tick retries.
        }
      }
      if (cancelled) return;
      // A warm sweep is free, so the interval only has to keep the labels truthful.
      timer = window.setTimeout(tick, pendingRef.current > 0 ? WARM_MS : SCAN_MS);
    };
    void tick();
    return () => {
      cancelled = true;
      if (timer) window.clearTimeout(timer);
    };
  }, []);

  /* ── history: every signal this pair has carried ───────────────── */
  useEffect(() => {
    let cancelled = false;
    let timer: number | undefined;
    const tick = async () => {
      try {
        const query = new URLSearchParams({ symbol, timeframe, limit: "500" });
        const body = await readJson(await fetch(`/api/desk/signals?${query.toString()}`, { cache: "no-store" }));
        const data = body?.data as { signals?: SignalRow[] } | undefined;
        if (!cancelled && body?.ok && data?.signals) setSignals(data.signals);
      } catch {
        // No history is a fine state: the chart keeps whatever it already drew.
      }
      if (cancelled) return;
      timer = window.setTimeout(tick, SIGNALS_MS);
    };
    void tick();
    return () => {
      cancelled = true;
      if (timer) window.clearTimeout(timer);
    };
  }, [symbol, timeframe]);

  const candles = payload?.candles ?? [];
  const digits = payload?.digits ?? meta.digits;
  const status = payload?.data_status ?? (payload?.live ? "LIVE" : "UNKNOWN");
  const provider = payload?.source?.provider ?? "desk feed";
  const quote = market.quotes[symbol];
  const change = quote?.change_pct;

  // Which pairs are actually carrying a label right now. The rail shows a dot so a
  // reader can see the desk found something without opening every symbol in turn.
  const armed = useMemo(() => {
    const found = new Map<string, { score: number; grade: string | null }>();
    for (const row of rows) {
      if (!row.drawable || (row.score ?? 0) < MIN_STRENGTH) continue;
      found.set(`${row.symbol}:${row.timeframe}`, { score: row.score ?? 0, grade: row.grade ?? null });
    }
    return found;
  }, [rows]);

  const otherArmed = useMemo(() => {
    const list: { symbol: string; timeframe: string; score: number; grade: string | null }[] = [];
    for (const [key, value] of armed.entries()) {
      if (key === `${symbol}:${timeframe}`) continue;
      const [sym, tf] = key.split(":");
      list.push({ symbol: sym, timeframe: tf, score: value.score, grade: value.grade });
    }
    return list.sort((a, b) => b.score - a.score);
  }, [armed, symbol, timeframe]);

  const elsewhere = otherArmed;

  // The current pair's cycle row: the developing watchlist count comes straight
  // from the strategy cycle (never published, never drawn).
  const currentScan = useMemo(
    () => rows.find((row) => row.symbol === symbol && row.timeframe === timeframe) ?? null,
    [rows, symbol, timeframe],
  );

  const trade = useMemo(() => {
    if (!plan || plan.symbol !== symbol || plan.timeframe !== timeframe) return null;
    if (plan.direction !== "BUY" && plan.direction !== "SELL") return null;
    if (plan.entry == null || plan.stop == null || plan.tp1 == null) return null;
    return {
      side: plan.direction === "BUY" ? ("LONG" as const) : ("SHORT" as const),
      entry: plan.entry,
      stop: plan.stop,
      tp1: plan.tp1,
      tp2: plan.tp2 ?? null,
      tp3: plan.tp3 ?? null,
      tp4: plan.tp4 ?? null,
      tp5: plan.tp5 ?? null,
    };
  }, [plan, symbol, timeframe]);

  // Old and new, on the same glass: EVERY signal this pair has carried is stamped
  // at the bar it was published on. No conviction filter, no opposite-side hiding
  // and no window cap: the chart is the complete signal history for this pair.
  const markers = useMemo<ChartMarker[]>(() => {
    if (!candles.length) return [];
    const times = candles.map((bar) => bar.t);
    const nearest = (ts: number) =>
      times.reduce((best, current) => (Math.abs(current - ts) < Math.abs(best - ts) ? current : best), times[0]);
    const marks: ChartMarker[] = [];
    // The live plan on screen is stamped on the newest closed bar a few back from
    // the live edge; it is a plan marker in addition to the stored history.
    if (trade) {
      const anchor = times[Math.max(0, times.length - 6)];
      const side = trade.side === "LONG" ? "BUY" : "SELL";
      marks.push({ t: anchor, side, label: side });
    }
    for (const signal of signals) {
      if (signal.direction !== "BUY" && signal.direction !== "SELL") continue;
      const t = nearest(signal.opened_at);
      marks.push({ t, side: signal.direction, price: signal.entry ?? undefined, label: signal.direction });
    }
    return marks;
  }, [signals, candles, trade]);

  const position: ChartPosition | null = trade
    ? {
        side: trade.side,
        entry: trade.entry,
        stop: trade.stop,
        tp1: trade.tp1,
        tp2: trade.tp2,
        tp3: trade.tp3,
        tp4: trade.tp4,
        tp5: trade.tp5,
        digits,
        from_ms: candles.length ? candles[Math.max(0, candles.length - 12)].t : null,
      }
    : null;

  return (
    <div
      className={
        full
          ? "flex flex-col overflow-hidden md:flex-row"
          : "flex h-full min-h-0 w-full flex-1 flex-col overflow-hidden md:flex-row"
      }
      style={
        full
          ? { position: "fixed", inset: 0, zIndex: 60, backgroundColor: C.bg, color: C.text }
          : { backgroundColor: C.bg, color: C.text }
      }
    >
      {/* ── instruments, on a phone ───────────────────────────────
          On a narrow screen the vertical rail ate half the glass and left the
          chart too thin to read. It becomes one swipeable row of chips that
          sits above the chart, so the candles keep the full width. */}
      <div
        className="flex shrink-0 items-stretch gap-1 overflow-x-auto px-2.5 py-2 md:hidden"
        style={{ backgroundColor: C.panel, borderBottom: `1px solid ${C.line}` }}
      >
        {SYMBOLS.map((item) => {
          const row = market.quotes[item.id];
          const active = symbol === item.id;
          const up = (row?.change_pct ?? 0) >= 0;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => setSymbol(item.id)}
              aria-pressed={active}
              className="flex shrink-0 flex-col items-start rounded-lg px-2.5 py-1.5 text-left"
              style={{
                backgroundColor: active ? "rgba(240,185,11,0.12)" : "rgba(238,241,234,0.03)",
                boxShadow: active ? `inset 0 0 0 1px rgba(240,185,11,0.35)` : `inset 0 0 0 1px ${C.line}`,
              }}
            >
              <span className="font-mono text-[11px] tracking-[0.04em]" style={{ color: active ? C.gold : C.body }}>
                {item.id}
              </span>
              <span className="flex items-baseline gap-1.5">
                <span className="font-mono text-[11.5px] tabular-nums" style={{ color: C.dim }}>
                  {row ? fmtPrice(row.price, row.digits ?? item.digits) : "—"}
                </span>
                {row ? (
                  <span className="font-mono text-[10.5px] tabular-nums" style={{ color: up ? C.up : C.down }}>
                    {fmtChange(row.change_pct)}
                  </span>
                ) : null}
              </span>
            </button>
          );
        })}
      </div>

      {/* ── instruments ─────────────────────────────────────────── */}
      <aside
        className="hidden shrink-0 flex-col md:flex"
        style={{ width: 178, backgroundColor: C.panel, borderRight: `1px solid ${C.line}` }}
      >
        <div className="px-3 py-2 font-mono text-[10px] uppercase tracking-[0.18em]" style={{ color: C.faint }}>
          markets
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto">
          {SYMBOLS.map((item) => {
            const row = market.quotes[item.id];
            const active = symbol === item.id;
            const up = (row?.change_pct ?? 0) >= 0;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setSymbol(item.id)}
                aria-pressed={active}
                className="flex w-full items-center gap-2 px-2.5 py-2 text-left"
                style={{
                  borderLeft: `2px solid ${active ? C.gold : "transparent"}`,
                  backgroundColor: active ? "rgba(240,185,11,0.09)" : "transparent",
                }}
              >
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-mono text-[12px]" style={{ color: active ? C.text : C.body }}>
                    {item.id}
                  </span>
                  <span className="block truncate font-mono text-[10px]" style={{ color: C.faint }}>
                    {item.label}
                  </span>
                </span>
                <span className="text-right">
                  <span className="flex items-center justify-end gap-1">
                    {armed.has(`${item.id}:${timeframe}`) ? (
                      <span
                        title="a strong setup is drawn on this pair"
                        className="inline-block h-1.5 w-1.5 rounded-full"
                        style={{ backgroundColor: C.gold }}
                      />
                    ) : null}
                    <span className="font-mono text-[11px] tabular-nums" style={{ color: C.body }}>
                      {row ? fmtPrice(row.price, row.digits ?? item.digits) : "—"}
                    </span>
                  </span>
                  <span
                    className="block font-mono text-[10px] tabular-nums"
                    style={{ color: row ? (up ? C.up : C.down) : C.faint }}
                  >
                    {row ? fmtChange(change) : "—"}
                  </span>
                </span>
              </button>
            );
          })}
        </div>
      </aside>

      {/* ── chart ───────────────────────────────────────────────── */}
      <section className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
        <header className="flex flex-wrap items-center gap-2 px-3 py-2" style={{ borderBottom: `1px solid ${C.line}` }}>
          <div className="min-w-0">
            <div className="flex items-baseline gap-2">
              <span className="font-mono text-[15px]" style={{ color: C.text }}>
                {meta.id}
              </span>
              <span className="font-mono text-[11px]" style={{ color: C.faint }}>
                {meta.label}
              </span>
            </div>
            <div className="mt-0.5 flex flex-wrap items-baseline gap-2">
              <span className="font-mono text-[13px] tabular-nums" style={{ color: C.body }}>
                {quote ? fmtPrice(quote.price, quote.digits ?? meta.digits) : "—"}
              </span>
              <span
                className="font-mono text-[11px] tabular-nums"
                style={{ color: change === undefined ? C.faint : change >= 0 ? C.up : C.down }}
              >
                {fmtChange(change)}
              </span>
              {currentScan?.watchlist ? (
                <span
                  className="font-mono text-[10px]"
                  style={{ color: C.gold }}
                  title="Setups that passed geometry checks but sit below the publication floor — developing, never signals"
                >
                  · {currentScan.watchlist} developing
                </span>
              ) : null}
              {plan && plan.symbol === symbol && plan.timeframe === timeframe && trade ? (
                <span
                  className="font-mono text-[10px] tracking-[0.04em] uppercase"
                  style={{ color: plan.trade_ready ? C.up : C.gold }}
                  title={plan.tier_label ?? plan.tier ?? "shared structural plan"}
                >
                  {plan.engine_label ?? "SABAY Engine v23.0"}
                  {" · "}
                  {plan.grade ? `grade ${plan.grade} · ` : ""}
                  {typeof plan.strength === "number"
                    ? `${Math.min(100, Math.round(plan.strength <= 1 ? plan.strength * 100 : plan.strength))}% · `
                    : ""}
                  {plan.trade_ready ? "trade ready" : "plan only"}
                  <span className="hidden sm:inline">{" · targets TP1-TP5"}</span>
                </span>
              ) : null}
            </div>
          </div>

          <div className="ml-auto flex items-center gap-2">
            <span
              className="flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-[0.08em]"
              style={{ color: C.faint }}
            >
              <span
                className="h-1.5 w-1.5 rounded-full"
                style={{ backgroundColor: status === "LIVE" ? C.up : status === "STALE" ? "#f0b45e" : C.down }}
              />
              {provider.toLowerCase()} · {String(status).toLowerCase()}
            </span>

            {/* The chart is blank when this pair has no setup — which is the honest
                answer, but it reads as broken. Say what is true and offer the jump. */}
            {!trade && elsewhere.length ? (
              <button
                type="button"
                onClick={() => {
                  setSymbol(elsewhere[0].symbol);
                  setTimeframe(elsewhere[0].timeframe);
                }}
                title={`Open the strongest pair the desk has a setup on${elsewhere[0].grade ? ` (grade ${elsewhere[0].grade})` : ""}`}
                className="rounded-lg px-2 py-[3px] font-mono text-[10px] tracking-[0.06em] uppercase"
                style={{ border: `1px solid rgba(217,190,134,0.45)`, color: C.gold }}
              >
                {elsewhere.length} setup{elsewhere.length > 1 ? "s" : ""} · {elsewhere[0].symbol}{" "}
                {elsewhere[0].timeframe}
                {elsewhere[0].grade ? ` · ${elsewhere[0].grade}` : ""}
              </button>
            ) : null}

            <button
              type="button"
              onClick={toggleFull}
              aria-pressed={full}
              title={full ? "Leave full screen (Esc)" : "Full screen"}
              className="rounded-lg p-[3px]"
              style={{ border: `1px solid ${C.line}`, color: C.dim }}
            >
              {full ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
            </button>

            <div
              className="flex items-center gap-0.5 rounded-lg p-0.5"
              style={{ border: `1px solid ${C.line}`, backgroundColor: "rgba(238,241,234,0.03)" }}
            >
              {TIMEFRAMES.map((tf) => (
                <button
                  key={tf}
                  type="button"
                  onClick={() => setTimeframe(tf)}
                  aria-pressed={timeframe === tf}
                  className="rounded px-2 py-[3px] font-mono text-[12px]"
                  style={{
                    backgroundColor: timeframe === tf ? "rgba(238,241,234,0.12)" : "transparent",
                    color: timeframe === tf ? C.text : C.dim,
                  }}
                >
                  {tf}
                </button>
              ))}
            </div>
          </div>
        </header>

        <div className="relative min-h-0 flex-1">
          {candles.length ? (
            <CandleChart
              fill
              candles={candles}
              forming={payload?.forming ?? null}
              digits={digits}
              position={position}
              markers={markers}
              seriesKey={`${symbol}:${timeframe}:${provider}`}
              className="!h-full !rounded-none !border-0 !bg-transparent"
            />
          ) : (
            <div className="grid h-full place-items-center">
              <span
                className="flex items-center gap-2 font-mono text-[12px] uppercase tracking-[0.12em]"
                style={{ color: C.dim }}
              >
                {loading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
                {error ?? (loading ? "loading bars" : "no bars — pick another instrument")}
              </span>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
