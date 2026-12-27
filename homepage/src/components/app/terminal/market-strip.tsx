"use client";

/**
 * Market strip — the one-line market read under the instrument header.
 *
 * Everything here is measured from data the terminal already holds: the visible
 * candle series (24h range, ATR, ATR vs its 60-bar median), the live quote, the
 * environment snapshot (regime, fear & greed) and the economic calendar (next
 * release). Nothing is fetched for this strip and nothing is invented: a value
 * whose input is missing prints "—".
 */

import type { EconEvent } from "@/lib/analysis-types";
import type { FeedBadge } from "@/lib/smdi";
import { fmtPrice } from "@/lib/market";
import { cn } from "@/lib/utils";

type Candle = { t: number; o: number; h: number; l: number; c: number };

export type MarketSentiment = {
  fear_greed: { available: boolean; value: number | null; label: string; stale: boolean };
  volatility: { available: boolean; state: string; atr_pct: number | null };
  regime: { available: boolean; state: string };
  crypto_24h: { BTCUSDT: number | null; ETHUSDT: number | null };
};

const SESSIONS: Array<{ id: string; label: string; from: number; to: number; color: string }> = [
  { id: "asia", label: "Asia", from: 0, to: 7, color: "#a06bff" },
  { id: "london", label: "London", from: 7, to: 12, color: "#4aa3ff" },
  { id: "new_york", label: "New York", from: 12, to: 21, color: "#f0b90b" },
  { id: "late", label: "Late session", from: 21, to: 24, color: "#8d99a6" },
];

function sessionFor(ms: number) {
  const hour = new Date(ms).getUTCHours();
  return SESSIONS.find((s) => hour >= s.from && hour < s.to) ?? SESSIONS[3];
}

function median(values: number[]): number | null {
  if (!values.length) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

/** True-range ATR and its ratio against the median of the last 60 bars. */
function atrStats(candles: Candle[]): { atr: number | null; ratio: number | null } {
  if (candles.length < 20) return { atr: null, ratio: null };
  const trs: number[] = [];
  for (let i = 1; i < candles.length; i += 1) {
    const cur = candles[i];
    const prev = candles[i - 1];
    trs.push(Math.max(cur.h - cur.l, Math.abs(cur.h - prev.c), Math.abs(cur.l - prev.c)));
  }
  const mean = (end: number, n = 14): number | null => {
    if (end < n) return null;
    let sum = 0;
    for (let i = end - n; i < end; i += 1) sum += trs[i];
    return sum / n;
  };
  const atr = mean(trs.length);
  const recent: number[] = [];
  const from = Math.max(14, trs.length - 60);
  for (let end = from; end <= trs.length; end += 1) {
    const v = mean(end);
    if (v !== null) recent.push(v);
  }
  const med = median(recent);
  return { atr, ratio: atr && med ? atr / med : null };
}

function countdown(ts: number, now: number): string {
  const diff = ts - now;
  if (diff <= 0) return "released";
  const minutes = Math.round(diff / 60_000);
  if (minutes < 60) return `in ${minutes}m`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `in ${hours}h ${minutes % 60}m`;
  return `in ${Math.floor(hours / 24)}d ${hours % 24}h`;
}

function tidyState(state: string | null | undefined): string {
  return (state ?? "").replace(/_/g, " ").trim();
}

function Cell({
  label,
  children,
  title,
  className,
}: {
  label: string;
  children: React.ReactNode;
  title?: string;
  className?: string;
}) {
  return (
    <div
      title={title}
      className={cn(
        "flex shrink-0 items-center gap-1.5 border-r border-[var(--line-1)] px-3 py-1.5 font-mono text-[11px] whitespace-nowrap last:border-r-0",
        className,
      )}
    >
      <span className="text-[11px] tracking-[0.12em] text-[var(--text-4)] uppercase">{label}</span>
      {children}
    </div>
  );
}

export function MarketStrip({
  candles,
  digits,
  spot,
  changePct,
  feed,
  sentiment,
  events,
  now,
  timeframe,
}: {
  candles: Candle[];
  digits: number;
  spot: number | null;
  changePct: number | null;
  feed: FeedBadge | null;
  sentiment: MarketSentiment | null;
  events: EconEvent[];
  now: number;
  timeframe: string;
}) {
  const last = candles.length ? candles[candles.length - 1] : null;
  const anchor = last?.t ?? now;

  // ── 24h range ──
  const dayStart = anchor - 86_400_000;
  const day = candles.filter((bar) => bar.t >= dayStart);
  const dayHigh = day.length ? Math.max(...day.map((bar) => bar.h)) : null;
  const dayLow = day.length ? Math.min(...day.map((bar) => bar.l)) : null;
  const dayPos =
    dayHigh !== null && dayLow !== null && spot !== null && dayHigh > dayLow
      ? Math.max(0, Math.min(100, ((spot - dayLow) / (dayHigh - dayLow)) * 100))
      : null;

  // ── ATR ──
  const { atr, ratio } = atrStats(candles);
  const atrPct = atr !== null && spot ? (atr / spot) * 100 : null;
  const volTone =
    ratio === null ? "text-[#8d99a6]" : ratio >= 1.05 ? "text-[#0ecb81]" : ratio < 0.95 ? "text-[#f0b90b]" : "text-[#c2c9d2]";
  const volWord = ratio === null ? "—" : ratio >= 1.05 ? "expanding" : ratio < 0.95 ? "contracting" : "steady";

  // ── session ──
  const session = sessionFor(now || anchor);

  // ── next release ──
  const nextEvent = now
    ? [...events].filter((event) => event.ts > now).sort((a, b) => a.ts - b.ts)[0]
    : undefined;

  // ── regime / sentiment ──
  const regime = sentiment?.regime?.available ? tidyState(sentiment.regime.state) : null;
  const fear = sentiment?.fear_greed?.available ? sentiment.fear_greed : null;

  return (
    // One reading line, not three. On a phone the wrapped version stacked into
    // a block of mono text that read like a debug dump and pushed the chart
    // below the fold; the row now scrolls sideways so it stays one line tall.
    <div
      className="deck-scroll flex shrink-0 flex-nowrap items-stretch overflow-x-auto border-b border-[var(--line-1)] bg-[var(--deck-1)] text-[var(--text-2)]"
      aria-label="Market context"
    >
      <Cell label="Session" title="Current trading session (UTC hour buckets)">
        <span className="h-1.5 w-1.5 shrink-0 rounded-full" style={{ background: session.color }} />
        <span className="text-[#d5dbd1]">{session.label}</span>
      </Cell>

      <Cell
        label="24h"
        title={
          dayHigh !== null && dayLow !== null
            ? `24h range ${fmtPrice(dayLow, digits)} – ${fmtPrice(dayHigh, digits)}${dayPos !== null ? ` · price at ${Math.round(dayPos)}% of the range` : ""}`
            : "No 24h range in the loaded bars"
        }
      >
        <span className="tabular-nums text-[#c2c9d2]">
          <span className="text-[#8d99a6]">{dayLow !== null ? fmtPrice(dayLow, digits) : "—"}</span>
          <span className="mx-1 text-[#4b5563]">–</span>
          <span className="text-[#8d99a6]">{dayHigh !== null ? fmtPrice(dayHigh, digits) : "—"}</span>
        </span>
        {dayPos !== null ? (
          <span className="relative hidden h-1 w-12 overflow-hidden rounded-full bg-[#f2f5f9]/[0.10] sm:inline-block" aria-hidden>
            <span className="absolute inset-y-0 left-0 rounded-full bg-[#4aa3ff]/60" style={{ width: `${dayPos}%` }} />
            <span
              className="absolute top-1/2 h-2 w-[2px] -translate-y-1/2 rounded bg-[#f2f5f9]"
              style={{ left: `calc(${dayPos}% - 1px)` }}
            />
          </span>
        ) : null}
      </Cell>

      <Cell
        label="ATR"
        title={
          atr !== null
            ? `ATR(14) ${fmtPrice(atr, digits)}${atrPct !== null ? ` = ${atrPct.toFixed(2)}% of price` : ""}${
                ratio !== null ? ` · ${ratio.toFixed(2)}× its 60-bar median (${volWord})` : ""
              }`
            : "Not enough bars for ATR(14)"
        }
      >
        <span className="tabular-nums text-[#d5dbd1]">{atr !== null ? fmtPrice(atr, digits) : "—"}</span>
        {atrPct !== null ? <span className="tabular-nums text-[#7c8794]">{atrPct.toFixed(2)}%</span> : null}
        <span className={cn("tracking-[0.04em]", volTone)} title={`ATR is ${volWord} — ${ratio !== null ? ratio.toFixed(2) : "—"}× its 60-bar median`}>
          {ratio !== null ? `×${ratio.toFixed(2)} ${volWord === "expanding" ? "exp" : volWord === "contracting" ? "con" : "flat"}` : ""}
        </span>
      </Cell>

      <Cell label="Regime" title="Volatility / trend regime measured by the desk snapshot">
        <span className="text-[#d5dbd1]">{regime ? regime.toLowerCase() : "—"}</span>
      </Cell>

      <Cell label="F&amp;G" title={fear ? `Fear & Greed ${fear.value ?? "—"} · ${fear.label}` : "Sentiment snapshot unavailable"}>
        <span className="tabular-nums text-[#d5dbd1]">{fear?.value ?? "—"}</span>
        <span className="text-[#8d99a6]">{fear ? fear.label.toLowerCase() : ""}</span>
      </Cell>

      <Cell
        label="Next"
        title={nextEvent ? `${nextEvent.country} ${nextEvent.title} · impact ${nextEvent.impact} · ${countdown(nextEvent.ts, now)}` : "No scheduled release in the calendar"}
      >
        {nextEvent ? (
          <>
            <span
              className="max-w-[120px] truncate text-[#d5dbd1]"
            >
              {nextEvent.country} {nextEvent.short || nextEvent.title}
            </span>
            <span
              className={cn(
                "tabular-nums",
                nextEvent.impact === "High" ? "text-[#f0b90b]" : "text-[#8d99a6]",
              )}
            >
              {countdown(nextEvent.ts, now).replace("in ", "")}
            </span>
          </>
        ) : (
          <span className="text-[#7c8794]">no release</span>
        )}
      </Cell>

      <Cell label="Feed" title={feed?.title ?? "Data source for the bars on this chart"}>
        <span
          className={cn(
            "h-1.5 w-1.5 shrink-0 rounded-full",
            feed?.tone === "live" ? "bg-[#0ecb81]" : feed?.tone === "delayed" ? "bg-[#f0b90b]" : "bg-[#f6465d]",
          )}
        />
        <span className="text-[#c2c9d2]">{feed?.label ?? "—"}</span>
      </Cell>
    </div>
  );
}
