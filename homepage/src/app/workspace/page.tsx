"use client";

/**
 * SABAY ANALYTICS — trading terminal.
 *
 * Layout follows the reference workspace: far-left icon rail, symbol watchlist,
 * one large chart with the economic strip above it and the Analyze Market action
 * below it, and the reasoning panel on the right, over a thin status bar.
 *
 * Everything is live: quotes from /markets/quotes, bars from /markets/candles,
 * the panel from /markets/analysis, releases from /markets/calendar.
 */

import { useCallback, useEffect, useMemo, useState } from "react";
import { Loader2, RefreshCw, Sparkles } from "lucide-react";
import { CandleChart, type Candle, type ChartEvent, type ChartLevel } from "@/components/app/candles-chart";
import { useIctAnnotations } from "@/lib/use-ict-annotations";
import { ReasoningPanel } from "@/components/app/terminal/reasoning-panel";
import { EconStrip, SabayRail, StatusBar, TopBar, Watchlist } from "@/components/app/terminal/terminal-parts";
import { fmtChange, fmtPrice, useLiveMarket } from "@/lib/market";
import type { AiRead, EconEvent, Reasoning } from "@/lib/analysis-types";
import { SYMBOLS, TIMEFRAMES, RISKS } from "@/lib/desk-constants";
import { cn } from "@/lib/utils";

type CandlesPayload = {
  candles: Candle[];
  forming?: Candle | null;
  live: boolean;
  digits: number;
  quote: { price: number; change_pct: number; ticker: string; provider: string } | null;
  source: { provider: string; ticker?: string; note?: string };
};

const ORDER = SYMBOLS.map((s) => s.id);

export default function TerminalPage() {
  const market = useLiveMarket();
  const [symbol, setSymbol] = useState("XAUUSD");
  const [timeframe, setTimeframe] = useState("15m");
  // The same engine-derived overlay the terminal draws.
  const ict = useIctAnnotations(symbol, timeframe);
  const [risk, setRisk] = useState("Medium");

  const [payload, setPayload] = useState<CandlesPayload | null>(null);
  const [barsLoading, setBarsLoading] = useState(true);
  const [reasoning, setReasoning] = useState<Reasoning | null>(null);
  const [aiRead, setAiRead] = useState<AiRead | null>(null);
  const [analyzing, setAnalyzing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [events, setEvents] = useState<EconEvent[]>([]);
  const [calendarOk, setCalendarOk] = useState(true);
  const [now, setNow] = useState(() => Date.now());

  const meta = SYMBOLS.find((s) => s.id === symbol) ?? SYMBOLS[0];
  const quote = market.quotes[symbol];

  /* ── bars ─────────────────────────────────────────────────────────── */
  const loadBars = useCallback(async () => {
    setBarsLoading(true);
    try {
      const response = await fetch(
        `/api/desk/markets/candles?symbol=${encodeURIComponent(symbol)}&timeframe=${encodeURIComponent(timeframe)}&count=300`,
        { cache: "no-store" },
      );
      const body = await response.json();
      if (!body?.ok) throw new Error(body?.error?.message ?? "candles unavailable");
      setPayload(body.data as CandlesPayload);
      setError(null);
    } catch (e) {
      setPayload(null);
      setError(e instanceof Error ? e.message : "Candles unavailable");
    } finally {
      setBarsLoading(false);
    }
  }, [symbol, timeframe]);

  /* ── reasoning ────────────────────────────────────────────────────── */
  // The deterministic read is free and safe to load on open. The model read is
  // NOT: desk rule is that it runs only when the trader presses Analyze.
  const loadRead = useCallback(async () => {
    try {
      const response = await fetch(
        `/api/desk/markets/analysis?symbol=${encodeURIComponent(symbol)}&timeframe=${encodeURIComponent(timeframe)}&risk=${encodeURIComponent(risk)}`,
        { cache: "no-store" },
      );
      const body = await response.json();
      if (!body?.ok) throw new Error(body?.error?.message ?? "analysis unavailable");
      setReasoning(body.data as Reasoning);
      return true;
    } catch (e) {
      setReasoning(null);
      setError(e instanceof Error ? e.message : "Analysis unavailable");
      return false;
    }
  }, [symbol, timeframe, risk]);

  const analyzeMarket = useCallback(async () => {
    setAnalyzing(true);
    setError(null);
    try {
      const ok = await loadRead();
      if (!ok) return;
      // One model call, and only because the trader asked for it.
      const aiResponse = await fetch("/api/desk/markets/analyze", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ symbol, timeframe, risk }),
      });
      const aiBody = await aiResponse.json();
      if (aiBody?.ok) setAiRead((aiBody.data as { ai: AiRead }).ai);
      else setAiRead(null);
    } catch {
      setAiRead(null);
    } finally {
      setAnalyzing(false);
    }
  }, [loadRead, symbol, timeframe, risk]);

  /* ── calendar ─────────────────────────────────────────────────────── */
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

  useEffect(() => {
    void loadBars();
  }, [loadBars]);

  useEffect(() => {
    void loadCalendar();
    const id = window.setInterval(() => void loadCalendar(), 5 * 60_000);
    return () => window.clearInterval(id);
  }, [loadCalendar]);

  // Deterministic read on open and on instrument/timeframe change. No model here:
  // the narrative appears when the trader presses Analyze.
  useEffect(() => {
    void loadRead();
    setAiRead(null);
  }, [loadRead]);

  // Keep the chart tape moving without touching the reasoning panel.
  useEffect(() => {
    const id = window.setInterval(() => void loadBars(), 5_000);
    return () => window.clearInterval(id);
  }, [loadBars]);

  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 30_000);
    return () => window.clearInterval(id);
  }, []);

  const candles = payload?.candles ?? [];
  const decision = reasoning?.decision;

  const levels: ChartLevel[] = decision && decision.direction !== "NO TRADE"
    ? [
        { price: decision.entry, label: "entry", tone: "entry" },
        { price: decision.stop, label: "stop", tone: "stop" },
        { price: decision.tp1, label: "tp1", tone: "tp" },
        { price: decision.tp2, label: "tp2", tone: "tp" },
      ]
    : [];

  const upcoming = useMemo(() => {
    const order = { High: 3, Medium: 2, Low: 1 } as Record<string, number>;
    return events
      .filter((e) => e.ts >= now - 15 * 60_000 && (order[e.impact] ?? 0) >= 3)
      .sort((a, b) => a.ts - b.ts)
      .slice(0, 6);
  }, [events, now]);

  const visibleEvents: ChartEvent[] = useMemo(() => {
    if (!candles.length) return [];
    const from = candles[0].t;
    const to = candles[candles.length - 1].t;
    return events
      .filter((e) => e.ts >= from && e.ts <= to && (e.impact === "High" || e.impact === "Medium"))
      .map((e) => ({ t: e.ts, text: e.short || e.title.slice(0, 8), impact: e.impact }));
  }, [events, candles]);

  const markerPositions = useMemo(() => {
    if (!candles.length) return [];
    const from = candles[0].t;
    const to = candles[candles.length - 1].t;
    const span = to - from || 1;
    // One marker per release, de-duplicated by time, thinned so labels never
    // overlap: a chart with six readable news marks beats twenty unreadable ones.
    const seen = new Set<number>();
    const picked: { t: number; text: string; impact: string; pct: number; row: number }[] = [];
    const sorted = events
      .filter((e) => e.ts >= from && e.ts <= to && e.impact === "High")
      .sort((a, b) => a.ts - b.ts);
    for (const e of sorted) {
      const bucket = Math.round((e.ts - from) / (span / 40));
      if (seen.has(bucket)) continue;
      seen.add(bucket);
      const pct = ((e.ts - from) / span) * 100;
      if (pct < 4 || pct > 90) continue;
      picked.push({ t: e.ts, text: `${e.short || e.title.split(" ").slice(0, 2).join(" ")} ${e.country}`, impact: e.impact, pct, row: picked.length % 2 });
      if (picked.length >= 6) break;
    }
    return picked;
  }, [events, candles]);

  const last = candles.length ? candles[candles.length - 1].c : 0;
  const first = candles.length ? candles[0].c : 0;
  const rangePct = first ? ((last - first) / first) * 100 : 0;

  return (
    <div className="flex h-dvh min-h-0 flex-col overflow-hidden bg-[#05070C] text-[#E6EDF6]">
      <div className="flex min-h-0 flex-1">
        <SabayRail />

        <Watchlist
          ordered={SYMBOLS.map((s) => ({ id: s.id, label: s.label, digits: s.digits, session: s.session }))}
          quotes={market.quotes}
          selected={symbol}
          onSelect={setSymbol}
          live={market.live}
        />

        {/* The workspace is a workstation, not a document, but a screen reader still
            needs one landmark and one heading to say where it landed. */}
        <main className="flex min-w-0 flex-1 flex-col">
          <TopBar
            quotes={market.quotes}
            order={ORDER}
            onSelect={setSymbol}
            selected={symbol}
            live={market.live}
            onAnalyze={analyzeMarket}
            busy={analyzing}
          />

          <EconStrip upcoming={upcoming} now={now} available={calendarOk} />

          <div className="grid min-h-0 flex-1 grid-rows-[minmax(0,1fr)] xl:grid-cols-[minmax(0,1fr)_372px]">
            {/* ── chart workspace ─────────────────────────────────── */}
            <div className="flex min-h-0 min-w-0 flex-col">
              <div className="flex flex-wrap items-center gap-2 border-b border-white/[0.06] bg-[#080B12] px-3 py-1.5">
                <h1 className="font-display text-[16px] font-extrabold tracking-[-0.02em] text-white">{symbol}</h1>
                <span className="font-mono text-[11px] tracking-[0.14em] text-[#5c6a7b] uppercase">{meta.label}</span>
                <span className="font-mono text-[14px] tabular-nums text-[#e6edf6]">
                  {quote ? fmtPrice(quote.price, meta.digits) : payload?.quote ? fmtPrice(payload.quote.price, meta.digits) : "—"}
                </span>
                <span
                  className={cn(
                    "font-mono text-[12px]",
                    (quote?.change_pct ?? 0) >= 0 ? "text-[#0ecb81]" : "text-[#f6465d]",
                  )}
                >
                  {quote ? fmtChange(quote.change_pct) : "offline"}
                </span>
                <span className="ml-1 flex items-center gap-1 rounded border border-white/[0.08] px-1.5 py-[2px] font-mono text-[11px] tracking-[0.1em] text-[#a1a1aa] uppercase">
                  {payload?.live ? `${payload.source?.ticker ?? "live"} · ${payload.source?.provider}` : "desk tape"}
                </span>

                <div className="ml-auto flex items-center gap-1">
                  {TIMEFRAMES.map((tf) => (
                    <button
                      key={tf}
                      type="button"
                      onClick={() => setTimeframe(tf)}
                      className={cn(
                        "rounded border px-1.5 py-[2px] font-mono text-[11px] transition-colors",
                        timeframe === tf
                          ? "border-[#e3af35]/45 bg-[#e3af35]/12 text-[#ffe066]"
                          : "border-transparent text-[#6f7f92] hover:bg-white/[0.04] hover:text-[#c2cfdd]",
                      )}
                    >
                      {tf}
                    </button>
                  ))}
                  <span className="mx-1 h-3.5 w-px bg-white/[0.08]" />
                  <button
                    type="button"
                    onClick={() => void loadBars()}
                    aria-label="Refresh bars"
                    className="rounded border border-white/[0.08] p-1 text-[#6f7f92] hover:text-[#e6edf6]"
                  >
                    <RefreshCw className={cn("h-3 w-3", barsLoading && "animate-spin")} />
                  </button>
                </div>
              </div>

              {/* the chart itself fills the workspace */}
              <div className="relative min-h-0 flex-1 bg-[#06080D] px-1.5 pt-1.5">
                {/* Economic releases drawn on the time axis. Positioned from the
                    bar index so a marker always lines up with a candle. */}
                {markerPositions.length ? (
                  <div className="pointer-events-none absolute inset-x-1.5 top-1.5 bottom-8 z-[1]">
                    {markerPositions.map((m) => (
                      <div key={`${m.t}-${m.text}`} className="absolute inset-y-0" style={{ left: `${m.pct}%` }}>
                        <div
                          className={m.impact === "High" ? "h-full w-px bg-[#f6465d]/35" : "h-full w-px bg-[#ff9f43]/30"}
                          style={{ borderLeft: "1px dashed rgba(240,101,111,0.35)" }}
                        />
                        <span
                          className="absolute -translate-x-1/2 rounded-sm border border-[#f6465d]/35 bg-[#0A0E15]/90 px-1 py-[1px] font-mono text-[11px] tracking-[0.06em] whitespace-nowrap text-[#ffc9ce]"
                          style={{ top: m.row === 0 ? 2 : 16 }}
                        >
                          ◆ {m.text}
                        </span>
                      </div>
                    ))}
                  </div>
                ) : null}
                {candles.length ? (
                  <CandleChart
                    candles={candles}
                    forming={payload?.forming ?? null}
                    digits={meta.digits}
                    levels={levels}
                    events={visibleEvents}
                    zones={ict.zones}
                    zoneLines={ict.lines}
                    fill
                    className="!h-full !rounded-md !border-white/[0.05] !bg-transparent"
                  />
                ) : (
                  <div className="grid h-full place-items-center">
                    <div className="flex items-center gap-2 font-mono text-[12px] tracking-[0.12em] text-[#5c6a7b] uppercase">
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      {error ?? "loading live bars"}
                    </div>
                  </div>
                )}

                {decision && decision.direction !== "NO TRADE" ? (
                  <div className="pointer-events-none absolute top-3 left-3 flex items-center gap-1.5 rounded border border-white/[0.08] bg-[#080B12]/85 px-2 py-1 backdrop-blur">
                    <span
                      className={cn(
                        "h-1.5 w-1.5 rounded-full",
                        decision.direction === "BUY" ? "bg-[#0ecb81]" : "bg-[#f6465d]",
                      )}
                    />
                    <span className="font-mono text-[11px] tracking-[0.1em] text-[#c2cfdd] uppercase">
                      {decision.direction} · entry {fmtPrice(decision.entry, meta.digits)} · rr 1:{decision.rr}
                    </span>
                  </div>
                ) : null}
              </div>

              {/* actions under the chart */}
              <div className="flex flex-wrap items-center gap-2 border-t border-white/[0.06] bg-[#080B12] px-3 py-2">
                <button
                  type="button"
                  onClick={analyzeMarket}
                  disabled={analyzing}
                  className="flex items-center gap-2 rounded-md bg-gradient-to-b from-[#f6e6c8] to-[#c2820a] px-4 py-2 text-[14px] font-bold text-[#1a1d23] shadow-[0_8px_20px_-10px_rgba(240,185,11,0.6)] transition-transform hover:-translate-y-[1px] disabled:opacity-60"
                >
                  {analyzing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
                  {analyzing ? "Analyzing market…" : "Analyze market"}
                </button>

                <label className="flex items-center gap-1.5 rounded-md border border-white/[0.08] px-2 py-1.5">
                  <span className="font-mono text-[11px] tracking-[0.1em] text-[#5c6a7b] uppercase">Risk</span>
                  <select
                    aria-label="Risk"
                    value={risk}
                    onChange={(e) => setRisk(e.target.value)}
                    className="bg-transparent font-mono text-[12px] text-[#e6edf6] outline-none"
                  >
                    {RISKS.map((r) => (
                      <option key={r} value={r} className="bg-[#0C1018]">
                        {r}
                      </option>
                    ))}
                  </select>
                </label>

                <div className="hidden items-center gap-3 pl-1 sm:flex">
                  {[
                    ["Range", `${rangePct >= 0 ? "+" : ""}${rangePct.toFixed(2)}%`],
                    ["Bars", String(candles.length)],
                    ["ATR", decision ? fmtPrice(decision.atr, meta.digits) : "—"],
                    ["MTF", reasoning?.mtf_bias ?? "—"],
                  ].map(([k, v]) => (
                    <span key={k} className="flex items-baseline gap-1 font-mono text-[11px]">
                      <span className="tracking-[0.1em] text-[#4f5c6b] uppercase">{k}</span>
                      <span className="tabular-nums text-[#c2cfdd]">{v}</span>
                    </span>
                  ))}
                </div>

                <span className="ml-auto font-mono text-[11px] tracking-[0.1em] text-[#4f5c6b] uppercase">
                  {markerPositions.length} high-impact markers
                </span>
              </div>
            </div>

            {/* ── reasoning ───────────────────────────────────────── */}
            <aside className="flex min-h-0 min-w-0 flex-col border-t border-white/[0.06] bg-[#0A0E15] xl:border-t-0 xl:border-l">
              <ReasoningPanel data={reasoning} loading={analyzing} error={error} digits={meta.digits} ai={aiRead} />
            </aside>
          </div>

          <StatusBar
            provider={payload?.live ? `${payload.source?.ticker ?? ""} ${payload.source?.provider ?? ""}`.trim() : ""}
            symbol={symbol}
            timeframe={timeframe}
            bars={candles.length}
            live={market.live || Boolean(payload?.live)}
            updatedAt={reasoning?.computed_at ?? 0}
            decision={decision?.direction ?? "no read"}
          />
        </main>
      </div>
    </div>
  );
}

