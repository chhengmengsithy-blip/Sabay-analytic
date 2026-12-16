"use client";

/**
 * Provider status strip (Phase 7).
 *
 * Every value here is measured, not decorative: the connection state comes from
 * the backend socket, the data status from the provider tick timestamp, and the
 * market state from the provider's own verdict. A connected socket with old
 * ticks shows STALE — never LIVE.
 */

import type { LiveFeed } from "@/lib/use-live-feed";

const TONE: Record<string, string> = {
  LIVE: "border-[#0ecb81]/35 bg-[#0ecb81]/10 text-[#0ecb81]",
  DELAYED: "border-[#ff9f43]/35 bg-[#ff9f43]/10 text-[#ff9f43]",
  STALE: "border-[#f6465d]/35 bg-[#f6465d]/10 text-[#f6465d]",
  OFFLINE: "border-[#a1a1aa]/35 bg-[#a1a1aa]/10 text-[#9aa6b5]",
  CONNECTED: "border-[#0ecb81]/35 bg-[#0ecb81]/10 text-[#0ecb81]",
  CONNECTING: "border-[#ff9f43]/35 bg-[#ff9f43]/10 text-[#ff9f43]",
  DISCONNECTED: "border-[#f6465d]/35 bg-[#f6465d]/10 text-[#f6465d]",
  OPEN: "border-[#0ecb81]/35 text-[#0ecb81]",
  CLOSED: "border-[#a1a1aa]/35 text-[#9aa6b5]",
  UNKNOWN: "border-[#a1a1aa]/35 text-[#9aa6b5]",
};

function pill(value: string | null | undefined) {
  const label = (value ?? "—").toUpperCase();
  return `rounded-full border px-1.5 py-[1px] font-mono text-[12px] tracking-[0.1em] uppercase ${TONE[label] ?? TONE.OFFLINE}`;
}

function age(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "—";
  if (ms < 1_000) return `${Math.round(ms)}ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)}s`;
  return `${Math.round(ms / 60_000)}m`;
}

function clock(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toISOString().slice(11, 19) + "Z";
}

function price(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  return value.toFixed(digits);
}

export function FeedStatus({
  feed,
  symbol,
  digits,
}: {
  feed: LiveFeed;
  symbol: string;
  digits: number;
}) {
  const status = feed.status;
  const tick = feed.tick;
  const mid = status?.mid ?? tick?.mid ?? null;
  const provider = status?.provider ?? (feed.source ? feed.source.split(" ")[0] : "—");

  const cells: { label: string; node: React.ReactNode }[] = [
    { label: "Provider", node: <span className="font-mono text-[13px] text-[#d5dbd1]">{provider.toUpperCase()}</span> },
    { label: "Symbol", node: <span className="font-mono text-[13px] text-[#d5dbd1]">{symbol}</span> },
    {
      label: "Feed source",
      node: <span className="font-mono text-[13px] text-[#d5dbd1]">{status?.feed_source ?? "—"}</span>,
    },
    {
      label: "Connection",
      node: (
        <span className={pill(feed.connected ? (status?.connection ?? "CONNECTED") : "DISCONNECTED")}>
          {feed.connected ? (status?.connection ?? "CONNECTED") : "DISCONNECTED"}
        </span>
      ),
    },
    { label: "Market", node: <span className={pill(status?.market_state)}>{status?.market_state ?? "UNKNOWN"}</span> },
    {
      label: "Data",
      node: (
        <span className={pill(feed.connected ? (status?.data_status ?? "OFFLINE") : "OFFLINE")}>
          {feed.connected ? (status?.data_status ?? "OFFLINE") : "OFFLINE"}
        </span>
      ),
    },
    {
      label: "Last tick",
      node: (
        <span className="font-mono text-[13px] tabular-nums text-[#d5dbd1]">
          {clock(status?.last_tick_at ?? (tick ? new Date(tick.ts).toISOString() : null))}
          <span className="ml-1 text-[#71717a]">({age(status?.last_tick_age_ms ?? tick?.provider_age_ms)})</span>
        </span>
      ),
    },
    {
      label: "Bid / Ask",
      node: (
        <span className="font-mono text-[13px] tabular-nums text-[#d5dbd1]">
          {price(status?.bid ?? tick?.bid, digits)} / {price(status?.ask ?? tick?.ask, digits)}
        </span>
      ),
    },
    {
      label: "Mid",
      node: <span className="font-mono text-[13px] font-semibold tabular-nums text-[#d5dbd1]">{price(mid, digits)}</span>,
    },
    {
      label: "Spread",
      node: (
        <span className="font-mono text-[13px] tabular-nums text-[#9aa6b5]">
          {status?.spread !== null && status?.spread !== undefined
            ? status.spread.toFixed(digits)
            : tick
              ? (tick.ask - tick.bid).toFixed(digits)
              : "—"}
        </span>
      ),
    },
  ];

  return (
    <div className="grid grid-cols-2 gap-x-4 gap-y-1 rounded-lg border border-[#fafafa]/[0.09] bg-white/[0.03] px-3 py-2 sm:grid-cols-3 lg:grid-cols-5">
      {cells.map((cell) => (
        <div key={cell.label} className="flex flex-col gap-[1px]">
          <span className="font-mono text-[12px] tracking-[0.14em] text-[#71717a] uppercase">{cell.label}</span>
          {cell.node}
        </div>
      ))}
    </div>
  );
}
