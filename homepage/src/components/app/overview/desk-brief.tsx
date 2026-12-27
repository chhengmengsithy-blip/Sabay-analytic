"use client";

/**
 * Desk brief — what the market board adds up to.
 *
 * The board above lists each quote; this strip reads it: how many markets are
 * up against down (with a diverging bar per instrument), which one moved most,
 * what the engine's trend read says across symbols, and whether every feed
 * answered. Every number is derived from the same live quotes and pulse the
 * rest of the page already shows — nothing is pre-filled, and a missing feed
 * shows an explicit empty state instead of a zero.
 */

import Link from "next/link";
import { ArrowUpRight, Flame, Radio, Scale, TrendingUp } from "lucide-react";

import { PairMark } from "@/components/brand/pair";
import { Panel, SectionTitle } from "@/components/app/ui";
import { deskApi } from "@/lib/desk-api";
import { fmtChange, fmtPrice, useLiveMarket } from "@/lib/market";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

function biasTone(bias: string): "bull" | "bear" | "neutral" {
  const b = bias.toLowerCase();
  if (b === "up" || b === "bullish") return "bull";
  if (b === "down" || b === "bearish") return "bear";
  return "neutral";
}

const TONE = {
  bull: "var(--bull)",
  bear: "var(--bear)",
  neutral: "var(--d3-text-3)",
} as const;

function TileHead({ label, icon }: { label: string; icon?: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-2">
      <p className="d3-label text-[11px] tracking-[0.1em]">{label}</p>
      {icon ? <span className="text-[var(--d3-text-3)]">{icon}</span> : null}
    </div>
  );
}

function EmptyTile({ children }: { children: React.ReactNode }) {
  return <p className="mt-2 text-[12px] leading-relaxed text-[var(--d3-text-3)]">{children}</p>;
}

export function DeskBrief() {
  const market = useLiveMarket();
  const pulse = useApi(() => deskApi.pulse(), []);

  const quotes = market.order
    .map((symbol) => market.quotes[symbol])
    .filter((q): q is NonNullable<typeof q> => Boolean(q) && Number.isFinite(q.change_pct));

  const up = quotes.filter((q) => q.change_pct > 0.005).length;
  const down = quotes.filter((q) => q.change_pct < -0.005).length;
  const flat = quotes.length - up - down;
  const avgMove = quotes.length
    ? quotes.reduce((sum, q) => sum + Math.abs(q.change_pct), 0) / quotes.length
    : 0;
  const maxAbs = Math.max(0.5, ...quotes.map((q) => Math.abs(q.change_pct)));
  const mover = quotes.length
    ? quotes.reduce((best, q) => (Math.abs(q.change_pct) > Math.abs(best.change_pct) ? q : best))
    : null;

  const rows = pulse.data?.symbols ?? [];
  const biasCount = rows.reduce(
    (acc, row) => {
      acc[biasTone(row.bias)] += 1;
      return acc;
    },
    { bull: 0, bear: 0, neutral: 0 },
  );
  const biasTotal = Math.max(1, rows.length);

  const PROVIDER_ORDER = ["Binance", "Biquote", "Yahoo"] as const;
  const providerLabel = (id: string) => {
    const lower = id.toLowerCase();
    if (lower === "binance") return "Binance";
    if (lower === "biquote") return "Biquote";
    if (lower === "yahoo") return "Yahoo";
    return id;
  };
  const providers = new Map<string, { live: boolean; note?: string }>();
  for (const q of quotes) {
    const key = providerLabel(q.provider);
    const live = !q.data_status || q.data_status === "LIVE";
    const prev = providers.get(key);
    providers.set(key, { live: prev ? prev.live || live : live, note: prev?.note ?? q.note });
  }
  const providerRows = [
    ...PROVIDER_ORDER.filter((name) => providers.has(name)),
    ...[...providers.keys()].filter((name) => !(PROVIDER_ORDER as readonly string[]).includes(name)),
  ];
  const staleCount = quotes.filter((q) => q.data_status && q.data_status !== "LIVE").length;
  const asOf = market.updatedAt
    ? new Date(market.updatedAt).toLocaleTimeString("en-GB", {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        hour12: false,
      })
    : null;

  return (
    <Panel className="p-0">
      <div className="px-5 pt-5 sm:px-6">
        <SectionTitle
          right={
            <span className="flex items-center gap-3">
              {asOf ? (
                <span className="hidden font-mono text-[11px] text-[var(--d3-text-3)] tabular-nums sm:inline">
                  as of {asOf}
                </span>
              ) : null}
              <span className="inline-flex items-center gap-1.5 font-mono text-[11px] tracking-[0.12em] text-[var(--d3-text-3)] uppercase">
                <Scale aria-hidden className="h-3 w-3" /> board summary
              </span>
            </span>
          }
        >
          Desk brief
        </SectionTitle>
      </div>

      <div className="mt-3 grid grid-cols-2 gap-px border-t border-[var(--d3-line)] bg-[var(--d3-line)] lg:grid-cols-4">
        {/* ── breadth ─────────────────────────────────────────────── */}
        <div className="bg-[var(--d3-surface)] px-4 py-3.5 sm:px-5">
          <TileHead label="Breadth" icon={<TrendingUp aria-hidden className="h-3.5 w-3.5" />} />
          {quotes.length === 0 ? (
            <EmptyTile>The feed has not answered yet — breadth appears with the first tick.</EmptyTile>
          ) : (
            <>
              <p className="mt-2 flex items-baseline gap-2">
                <span className="d3-num text-[1.55rem] leading-none font-semibold text-[var(--bull)]">{up}</span>
                <span className="text-[12px] text-[var(--d3-text-3)]">up</span>
                <span className="text-[var(--d3-text-3)]">·</span>
                <span className="d3-num text-[1.55rem] leading-none font-semibold text-[var(--bear)]">{down}</span>
                <span className="text-[12px] text-[var(--d3-text-3)]">down{flat ? ` · ${flat} flat` : ""}</span>
              </p>

              {/* one diverging bar per instrument, centred on zero */}
              <div className="mt-3 flex h-10 items-stretch gap-1.5" aria-hidden>
                {quotes.map((q) => {
                  const positive = q.change_pct >= 0;
                  const height = 4 + (Math.abs(q.change_pct) / maxAbs) * 26;
                  return (
                    <span
                      key={q.symbol}
                      title={`${q.symbol} ${fmtChange(q.change_pct)}`}
                      className="relative flex h-full flex-1 items-center justify-center"
                    >
                      <span className="absolute inset-x-0 top-1/2 h-px bg-[var(--d3-line)]" />
                      <span
                        className="absolute left-1/2 w-[58%] max-w-[9px] -translate-x-1/2 rounded-[2px]"
                        style={{
                          height: `${height}px`,
                          background: positive ? "var(--bull)" : "var(--bear)",
                          bottom: positive ? "50%" : undefined,
                          top: positive ? undefined : "50%",
                          opacity: 0.85,
                        }}
                      />
                    </span>
                  );
                })}
              </div>

              <p className="mt-2 font-mono text-[11px] text-[var(--d3-text-3)] tabular-nums">
                average move ±{avgMove.toFixed(2)}%
              </p>
            </>
          )}
        </div>

        {/* ── top mover ───────────────────────────────────────────── */}
        <div className="bg-[var(--d3-surface)] px-4 py-3.5 sm:px-5">
          <TileHead label="Top mover" icon={<Flame aria-hidden className="h-3.5 w-3.5" />} />
          {mover ? (
            <>
              <div className="mt-2 flex items-center gap-2.5">
                <PairMark symbol={mover.symbol} size={26} />
                <div className="min-w-0">
                  <p className="truncate font-mono text-[13.5px] leading-none font-semibold text-[var(--d3-text)]">
                    {mover.symbol}
                  </p>
                  <p className="mt-1 truncate text-[11px] text-[var(--d3-text-3)]">{mover.label}</p>
                </div>
                <span
                  className="ml-auto shrink-0 rounded-md px-2 py-1 font-mono text-[12px] font-semibold tabular-nums"
                  style={{
                    color: mover.change_pct >= 0 ? "var(--bull)" : "var(--bear)",
                    background:
                      mover.change_pct >= 0
                        ? "color-mix(in srgb, var(--bull) 12%, transparent)"
                        : "color-mix(in srgb, var(--bear) 12%, transparent)",
                  }}
                >
                  {fmtChange(mover.change_pct)}
                </span>
              </div>
              <p className="mt-3 flex items-baseline justify-between gap-2">
                <span className="font-mono text-[12px] text-[var(--d3-text-3)] tabular-nums">
                  {fmtPrice(mover.price, mover.digits)}
                </span>
                <Link
                  href="/dashboard/terminal"
                  className="d3-focus group inline-flex items-center gap-1 text-[11.5px] text-[var(--d3-text-3)] transition-colors hover:text-[var(--accent)]"
                >
                  open chart
                  <ArrowUpRight
                    aria-hidden
                    className="h-3 w-3 transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5"
                  />
                </Link>
              </p>
            </>
          ) : (
            <EmptyTile>No quote has moved yet — the top mover needs a live tick.</EmptyTile>
          )}
        </div>

        {/* ── engine bias ─────────────────────────────────────────── */}
        <div className="bg-[var(--d3-surface)] px-4 py-3.5 sm:px-5">
          <TileHead label="Engine bias" icon={<Radio aria-hidden className="h-3.5 w-3.5" />} />
          {rows.length === 0 ? (
            <EmptyTile>The engine has no trend read to show yet.</EmptyTile>
          ) : (
            <>
              <p className="mt-2 flex items-baseline gap-2 font-mono text-[12px] tabular-nums">
                <span className="text-[var(--bull)]">{biasCount.bull} bullish</span>
                <span className="text-[var(--d3-text-3)]">·</span>
                <span className="text-[var(--bear)]">{biasCount.bear} bearish</span>
                {biasCount.neutral ? (
                  <>
                    <span className="text-[var(--d3-text-3)]">·</span>
                    <span className="text-[var(--d3-text-3)]">{biasCount.neutral} flat</span>
                  </>
                ) : null}
              </p>

              <div className="mt-3 flex h-2 w-full overflow-hidden rounded-full bg-[var(--d3-line)]" aria-hidden>
                {(["bull", "neutral", "bear"] as const).map((key) =>
                  biasCount[key] ? (
                    <span
                      key={key}
                      style={{
                        width: `${(biasCount[key] / biasTotal) * 100}%`,
                        background: TONE[key],
                        opacity: key === "neutral" ? 0.5 : 0.85,
                      }}
                    />
                  ) : null,
                )}
              </div>

              <div className="mt-3 flex flex-wrap gap-1.5">
                {rows.slice(0, 4).map((row) => (
                  <span
                    key={row.symbol}
                    title={`${row.symbol} · ${row.bias} · key ${fmtPrice(row.key_level, row.key_level < 10 ? 4 : 2)}`}
                    className="inline-flex items-center gap-1.5 rounded-[5px] border border-[var(--d3-line)] px-1.5 py-[2px] font-mono text-[11px] text-[var(--d3-text-3)]"
                  >
                    <i
                      aria-hidden
                      className="h-1.5 w-1.5 rounded-full"
                      style={{ background: TONE[biasTone(row.bias)] }}
                    />
                    {row.symbol}
                  </span>
                ))}
                {rows.length > 4 ? (
                  <span className="px-1 py-[2px] font-mono text-[11px] text-[var(--d3-text-3)]">
                    +{rows.length - 4} more
                  </span>
                ) : null}
              </div>
            </>
          )}
        </div>

        {/* ── feeds ───────────────────────────────────────────────── */}
        <div className="bg-[var(--d3-surface)] px-4 py-3.5 sm:px-5">
          <TileHead label="Data feeds" icon={<Radio aria-hidden className="h-3.5 w-3.5" />} />
          {quotes.length === 0 ? (
            <EmptyTile>No provider has answered yet. The desk reconnects on its own.</EmptyTile>
          ) : (
            <>
              <p className="mt-2 text-[13px] leading-snug font-semibold text-[var(--d3-text)]">
                {staleCount === 0 ? "Every feed is live" : `${staleCount} of ${quotes.length} quotes stale`}
              </p>
              <ul className="mt-2.5 flex flex-col gap-1.5">
                {providerRows.map((name) => {
                  const info = providers.get(name);
                  if (!info) return null;
                  return (
                    <li
                      key={name}
                      title={info.note}
                      className="flex items-center gap-2 font-mono text-[11px]"
                    >
                      <span
                        aria-hidden
                        className={cn("h-1.5 w-1.5 rounded-full")}
                        style={{ background: info.live ? "var(--bull)" : "var(--warn)" }}
                      />
                      <span className="text-[var(--d3-text-2)]">{name}</span>
                      <span className="ml-auto text-[var(--d3-text-3)] uppercase">
                        {info.live ? "live" : "delayed"}
                      </span>
                    </li>
                  );
                })}
              </ul>
              <p className="mt-3 font-mono text-[11px] text-[var(--d3-text-3)]">
                {market.live ? "stream connected" : "falling back to cache"}
              </p>
            </>
          )}
        </div>
      </div>
    </Panel>
  );
}
