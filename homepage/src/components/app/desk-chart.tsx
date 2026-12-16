"use client";

/**
 * The Terminal's chart.
 *
 * Source order, and nothing else:
 *   1. SMDI (`/api/desk/market-data/candles`) — the streaming layer's own bars,
 *      stamped with a real status (LIVE / PARTIAL / DELAYED / STALE …).
 *   2. The legacy desk feed, only when SMDI says it has no provider for this
 *      instrument, and visibly labelled as the fallback.
 *   3. Nothing. An empty plot with a reason beats a plausible dotted line.
 *
 * Levels come from the active card, so the chart and the card cannot disagree
 * about entry/stop/target. Per-bar pushes arrive over the gateway socket when one
 * is reachable; otherwise the chart polls.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { RefreshCw } from "lucide-react";
import { fmtChange, fmtPrice, useLiveMarket } from "@/lib/market";
import { SYMBOLS } from "@/lib/desk-constants";
import {
  ageLabel,
  badgeClass,
  describeFeed,
  utcClock,
  fetchSmdiCandles,
  type FeedBadge,
  type SmdiCandle,
  type SmdiFailure,
  type SmdiSeries,
} from "@/lib/smdi";
import { useSmdiStream } from "@/lib/use-smdi-stream";
import { useLiveFeed } from "@/lib/use-live-feed";
import { CandleChart, type Candle, type ChartLevel, type ChartMarker } from "./candles-chart";
import { useIctAnnotations } from "@/lib/use-ict-annotations";
import { FeedStatus } from "./feed-status";

export type DeskChartProps = {
  symbol: string;
  timeframe: string;
  levels?: ChartLevel[];
  height?: number;
  count?: number;
};

type LegacyResponse = {
  ok: boolean;
  data?: {
    candles: { t: number; o: number; h: number; l: number; c: number }[];
    live: boolean;
    digits: number;
    source: { provider: string; ticker?: string; note?: string };
  };
};

type Loaded = {
  candles: Candle[];
  series: SmdiSeries | null;
  failure: SmdiFailure | null;
  legacy: string | null;
};

const EMPTY: Loaded = { candles: [], series: null, failure: null, legacy: null };

export function DeskChart({ symbol, timeframe, levels = [], height = 340, count = 160 }: DeskChartProps) {
  // Same overlay the terminal draws, from the same endpoint: one chart read.
  const ict = useIctAnnotations(symbol, timeframe);
  const [loaded, setLoaded] = useState<Loaded>(EMPTY);
  const [loading, setLoading] = useState(true);
  const [refreshes, setRefreshes] = useState(0);
  const market = useLiveMarket();

  const meta = useMemo(() => SYMBOLS.find((s) => s.id === symbol) ?? SYMBOLS[0], [symbol]);
  const quote = market.quotes[symbol];

  const applyStreamCandle = useCallback((candle: SmdiCandle) => {
    setLoaded((current) => {
      if (!current.series) return current;
      const rows = current.candles;
      const index = rows.findIndex((row) => row.t === candle.t);
      const next =
        index >= 0
          ? rows.map((row, i) => (i === index ? { t: candle.t, o: candle.o, h: candle.h, l: candle.l, c: candle.c } : row))
          : [...rows, { t: candle.t, o: candle.o, h: candle.h, l: candle.l, c: candle.c }];
      return { ...current, candles: next.slice(-count) };
    });
  }, [count]);

  const stream = useSmdiStream({
    symbol,
    timeframe,
    enabled: true,
    onCandle: applyStreamCandle,
  });

  // The desk feed (Biquote for gold) is republished by our backend over SSE.
  // Crypto keeps its SMDI socket; everything else reads this stream so the chart
  // is never polling a provider directly.
  const smdiCrypto = symbol === "BTCUSDT" || symbol === "ETHUSDT";
  const live = useLiveFeed(symbol, timeframe, { enabled: !smdiCrypto });

  const load = useCallback(async () => {
    const controller = new AbortController();
    const timer = window.setTimeout(() => controller.abort(), 7000);
    // SMDI only serves the crypto adapter today (binance). Metals, FX, indices and
    // energy have no SMDI provider without credentials, so asking it first would
    // cost a guaranteed 409 round trip on every poll. Skip straight to the desk
    // feed for those symbols — one path, no wasted request.
    const smdiServesSymbol = symbol === "BTCUSDT" || symbol === "ETHUSDT";
    try {
      // 1) SMDI first, for the instruments it actually covers.
      const result = smdiServesSymbol
        ? await fetchSmdiCandles(symbol, timeframe, count, controller.signal)
        : { ok: false as const, failure: { code: "no_provider", message: "SMDI has no adapter for this instrument" } };
      if (result.ok) {
        setLoaded({
          candles: result.series.candles.map((c) => ({ t: c.t, o: c.o, h: c.h, l: c.l, c: c.c })),
          series: result.series,
          failure: null,
          legacy: null,
        });
        return;
      }

      // 2) The instrument may simply have no streaming adapter yet (the catalog
      //    says so explicitly). Fall back, but keep the reason on screen.
      if (!result.ok && (result.failure.code === "no_provider" || result.failure.code === "provider_unavailable")) {
        const response = await fetch(
          `/api/desk/markets/candles?symbol=${encodeURIComponent(symbol)}&timeframe=${encodeURIComponent(timeframe)}&count=${count}`,
          { cache: "no-store", signal: controller.signal },
        );
        const body = (await response.json()) as LegacyResponse;
        if (response.ok && body.ok && body.data && body.data.candles.length >= 5) {
          setLoaded({
            candles: body.data.candles.map((c) => ({ t: c.t, o: c.o, h: c.h, l: c.l, c: c.c })),
            series: null,
            failure: result.failure,
            legacy: body.data.source?.ticker
              ? `${body.data.source.ticker} · ${body.data.source.provider}`
              : (body.data.source?.provider ?? "legacy feed"),
          });
          return;
        }
      }

      // 3) Nothing was received: draw nothing.
      setLoaded({ candles: [], series: null, failure: result.failure, legacy: null });
    } catch {
      setLoaded((current) => (current.candles.length > 0 ? current : { ...EMPTY, failure: { code: "network", message: "market data unreachable" } }));
    } finally {
      window.clearTimeout(timer);
      setLoading(false);
    }
  }, [symbol, timeframe, count]);

  useEffect(() => {
    setLoading(true);
    void load();
  }, [load]);

  // Poll while the socket is not carrying this subscription. Once ticks arrive
  // the history is only re-fetched to catch up on closed bars, so the interval
  // backs off instead of hammering the endpoint five times a second.
  useEffect(() => {
    const period = stream.state === "live" ? 30_000 : live.connected ? 20_000 : 5_000;
    const id = window.setInterval(() => {
      setRefreshes((n) => n + 1);
      void load();
    }, period);
    return () => window.clearInterval(id);
  }, [load, stream.state, live.connected]);

  // A confirmed close from the stream replaces (or appends to) the HTTP history,
  // so the chart never shows a bar the provider has already closed behind a
  // stale copy, and never duplicates it either.
  const candles = useMemo<Candle[]>(() => {
    if (!live.closed || loaded.candles.length === 0) return loaded.candles;
    const rows = loaded.candles;
    const last = rows[rows.length - 1];
    const incoming: Candle = { t: live.closed.t, o: live.closed.o, h: live.closed.h, l: live.closed.l, c: live.closed.c };
    if (incoming.t === last.t) return [...rows.slice(0, -1), incoming];
    if (incoming.t > last.t) return [...rows, incoming].slice(-Math.max(count, 20));
    return rows;
  }, [loaded.candles, live.closed, count]);

  const badge: FeedBadge = loaded.legacy
    ? {
        tone: "partial",
        label: `legacy · ${loaded.legacy}`,
        title: `SMDI: ${loaded.failure?.message ?? "no streaming provider"}. These bars come from the older desk feed.`,
      }
    : describeFeed(loaded.series, loaded.failure);

  const last = quote?.price ?? (loaded.candles.length ? loaded.candles[loaded.candles.length - 1].c : undefined);
  const allLevels: ChartLevel[] = quote
    ? [...levels, { price: quote.price, label: "live", tone: "spot" }]
    : levels;

  const streamNote =
    stream.state === "live"
      ? " · stream connected"
      : stream.state === "connecting"
        ? " · connecting stream"
        : live.connected
          ? ` · live ticks (${live.status?.data_status ?? "LIVE"})`
          : "";

  // When the live provider is the source of truth, say so instead of keeping a
  // "legacy" label that only described the HTTP fallback.
  const liveBadge: FeedBadge | null =
    !loaded.series && live.connected && live.status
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
          title: `${live.status.provider} ${symbol} · source ${live.status.feed_source ?? "—"} · market ${live.status.market_state} · last tick ${live.status.last_tick_age_ms ?? "—"}ms ago`,
        }
      : null;
  const effectiveBadge = liveBadge ?? badge;

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-mono text-[13px] tracking-[0.12em] text-[#a1a1aa] uppercase">
            {symbol} · {timeframe} · close
          </span>
          <span
            className={`rounded-full border px-1.5 py-[2px] font-mono text-[12px] tracking-[0.1em] uppercase ${badgeClass(effectiveBadge.tone)}`}
            title={effectiveBadge.title}
          >
            {effectiveBadge.label}
          </span>
          {loaded.series && loaded.series.gaps.length > 0 ? (
            <span
              className="rounded-full border border-[#ff9f43]/30 bg-[#ff9f43]/10 px-1.5 py-[2px] font-mono text-[12px] tracking-[0.1em] text-[#ff9f43] uppercase"
              title={`${loaded.series.gaps.length} gap(s) in this window — reported, never filled`}
            >
              {loaded.series.gaps.length} gap{loaded.series.gaps.length > 1 ? "s" : ""}
            </span>
          ) : null}
        </div>
        <div className="flex items-center gap-2">
          <span className="font-mono text-[13px] tabular-nums text-[#d5dbd1]">{fmtPrice(last, meta.digits)}</span>
          {quote ? (
            <span className={quote.change_pct >= 0 ? "font-mono text-[12px] text-[#0ecb81]" : "font-mono text-[12px] text-[#f6465d]"}>
              {fmtChange(quote.change_pct)}
            </span>
          ) : null}
          <button
            type="button"
            onClick={() => void load()}
            className="rounded-md border border-[#fafafa]/[0.12] p-1.5 text-[#9aa6b5] transition-colors hover:border-[#e3af35]/40 hover:text-[#eec163]"
            aria-label="Refresh candles"
          >
            <RefreshCw className="h-3 w-3" />
          </button>
        </div>
      </div>

      <CandleChart
        candles={candles}
        forming={live.forming ?? null}
        digits={meta.digits}
        markers={[] as ChartMarker[]}
        levels={allLevels}
        zones={ict.zones}
        zoneLines={ict.lines}
        seriesKey={`${symbol}:${timeframe}:${loaded.series?.provider ?? live.source ?? loaded.legacy ?? "none"}`}
        loading={loading && candles.length === 0}
        height={height}
        empty={loaded.failure?.message ?? "Waiting for candles…"}
      />

      {!smdiCrypto ? <FeedStatus feed={live} symbol={symbol} digits={meta.digits} /> : null}

      <p className="font-mono text-[12px] tracking-[0.08em] text-[#71717a]">
        {levels.length > 0
          ? "Entry dashed gold · stop solid red · targets dashed green"
          : "Scroll to zoom · drag to pan"}
        {` · ${loaded.series ? loaded.series.provider : loaded.legacy ? "legacy feed" : "no source"}${streamNote}`}
        {loaded.candles.length
          ? ` · last bar ${utcClock(loaded.candles[loaded.candles.length - 1].t)} (${ageLabel(loaded.candles[loaded.candles.length - 1].t)})`
          : ""}
        {refreshes > 0 ? ` · ${refreshes} refresh${refreshes > 1 ? "es" : ""}` : ""}
      </p>
    </div>
  );
}
