"use client";

/**
 * Track record — the honest scoreboard.
 *
 * Live published trades only: unfilled entries and plans are reported apart and
 * never counted as wins. Every number comes from GET /track-record: sample size
 * (n), win rate read together with reward:risk and break-even, 7d/30d/all-time
 * windows, per-symbol splits, and the last five closed results.
 */

import { useState } from "react";
import Link from "next/link";
import { ArrowUpRight, ShieldCheck, TrendingDown, TrendingUp } from "lucide-react";

import { Async } from "@/components/app/async";
import { Badge, Empty, PageHead, Panel, SectionTitle, Select, Tabs } from "@/components/app/ui";
import { BreakEvenBar, EquityCurve } from "@/components/app/record-charts";
import { PairMark } from "@/components/app/pair-mark";
import { SYMBOLS as SYMBOL_META } from "@/lib/desk-constants";
import { deskApi } from "@/lib/desk-api";
import { useApi } from "@/lib/use-api";
import { cn, formatPrice } from "@/lib/utils";

const WINDOWS = ["7d", "30d", "all"] as const;
const WINDOW_LABELS: Record<(typeof WINDOWS)[number], string> = { "7d": "7 days", "30d": "30 days", all: "All time" };
const SYMBOLS = ["All", "XAUUSD", "BTCUSDT", "ETHUSDT", "EURUSD", "GBPUSD", "NAS100", "USO"];
const SYMBOL_DIGITS = new Map<string, number>(SYMBOL_META.map((entry) => [entry.id, entry.digits]));

function digitsOf(symbol: string): number {
  return SYMBOL_DIGITS.get(symbol) ?? 2;
}

function fmtR(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${value > 0 ? "+" : ""}${value.toFixed(2)}R`;
}

function fmtWhen(ms: number | null | undefined): string {
  if (!ms) return "—";
  try {
    return new Date(ms).toLocaleDateString("en-GB", { day: "2-digit", month: "short" });
  } catch {
    return "—";
  }
}

function MiniMetric({ label, value, tone }: { label: string; value: string; tone?: "bull" | "bear" | "gold" }) {
  return (
    <div className="min-w-0 rounded-xl border border-[var(--d3-line)] bg-[var(--d3-surface-2)]/70 px-3 py-2.5">
      <p className="font-mono text-[10.5px] tracking-[0.12em] text-[var(--d3-text-3)] uppercase">{label}</p>
      <p
        className="mt-1 truncate font-mono text-[15px] font-semibold tabular-nums"
        style={{
          color: tone === "bull" ? "var(--bull)" : tone === "bear" ? "var(--bear)" : tone === "gold" ? "var(--accent)" : undefined,
        }}
      >
        {value}
      </p>
    </div>
  );
}

export default function TrackRecordPage() {
  const [window, setWindow] = useState<(typeof WINDOWS)[number]>("all");
  const [symbol, setSymbol] = useState("All");
  const scope = symbol === "All" ? undefined : symbol;
  const record = useApi(() => deskApi.trackRecord(window, scope), [window, symbol]);

  return (
    <div className="space-y-5">
      <PageHead
        eyebrow="Track record"
        title="The desk's real record"
        sub="Every published trade, including the losses. Only filled trades that reached a result are counted; unfilled entries and plans in the feed are reported beside the record, never inside it."
        right={
          <>
            <Badge tone="jade">
              <ShieldCheck className="h-2.5 w-2.5" /> open record
            </Badge>
            <Link
              href="/dashboard/signals"
              className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--d3-line-2)] px-3 py-2 text-[13px] text-[var(--d3-text-2)] transition-colors hover:border-[var(--accent)]/40 hover:text-[var(--d3-text)]"
            >
              Open the feed <ArrowUpRight className="h-3.5 w-3.5" />
            </Link>
          </>
        }
      />

      <div className="flex flex-wrap items-center gap-2.5">
        <Tabs
          tabs={WINDOWS.map((key) => WINDOW_LABELS[key])}
          active={WINDOW_LABELS[window]}
          onChange={(label) => {
            const next = WINDOWS.find((key) => WINDOW_LABELS[key] === label);
            if (next) setWindow(next);
          }}
        />
        <div className="w-[148px]">
          <Select value={symbol} options={SYMBOLS} onChange={setSymbol} ariaLabel="Symbol scope" />
        </div>
        <Async query={record}>
          {(data) => {
            const n = data.closed_results;
            return (
              <div className="ml-auto flex flex-wrap items-center gap-2">
                <span className="font-mono text-[11px] tracking-[0.08em] text-[var(--d3-text-3)] uppercase">
                  {WINDOW_LABELS[window]} · {data.symbol === "all" ? "all symbols" : data.symbol}
                </span>
                <Badge tone={n < 20 ? "warn" : n < 100 ? "neutral" : "jade"}>
                  n = {n}
                  {n < 20 ? " · small sample" : n < 100 ? " · moderate" : " · large sample"}
                </Badge>
              </div>
            );
          }}
        </Async>
      </div>

      <Async query={record}>
        {(data) => {
          const n = data.closed_results;
          const hasResults = n > 0;
          const above = hasResults && data.above_break_even;
          return (
            <>
              {/* hero: the curve and the win-rate contract sit side by side */}
              <div className="grid gap-4 lg:grid-cols-3">
                <Panel className="!p-0 lg:col-span-2">
                  <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[var(--d3-line)] px-5 pt-5 pb-4">
                    <div>
                      <p className="d3-label text-[var(--d3-text-3)]">Cumulative R</p>
                      <div className="mt-1.5 flex flex-wrap items-baseline gap-2.5">
                        <span
                          className="font-mono text-[2.4rem] leading-none font-bold tracking-tight tabular-nums"
                          style={{ color: data.total_r > 0 ? "var(--bull)" : data.total_r < 0 ? "var(--bear)" : "var(--d3-text)" }}
                        >
                          {fmtR(data.total_r)}
                        </span>
                        <span className="font-mono text-[12px] text-[var(--d3-text-3)]">
                          {hasResults ? `expectancy ${fmtR(data.expectancy_r)} / trade` : "no closed results yet"}
                        </span>
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <Badge tone={above ? "bull" : hasResults ? "bear" : "neutral"}>
                        {above ? <TrendingUp className="h-2.5 w-2.5" /> : hasResults ? <TrendingDown className="h-2.5 w-2.5" /> : null}
                        {hasResults ? (above ? "above break-even" : "below break-even") : "awaiting first close"}
                      </Badge>
                    </div>
                  </div>

                  <div className="px-5 pt-4 pb-5">
                    <EquityCurve
                      points={data.equity}
                      height={228}
                      emptyLabel="No closed live results in this window yet — the curve draws itself after the first closed trade."
                    />
                  </div>

                  <div className="grid grid-cols-2 gap-2.5 border-t border-[var(--d3-line)] px-5 py-4 sm:grid-cols-4">
                    <MiniMetric label="Profit factor" value={data.profit_factor != null ? `${data.profit_factor}` : "—"} tone={data.profit_factor && data.profit_factor >= 1 ? "bull" : undefined} />
                    <MiniMetric label="Avg win" value={fmtR(data.avg_win_r)} tone={data.avg_win_r > 0 ? "bull" : undefined} />
                    <MiniMetric label="Avg loss" value={fmtR(-Math.abs(data.avg_loss_r))} tone={data.avg_loss_r > 0 ? "bear" : undefined} />
                    <MiniMetric
                      label="Published / open"
                      value={`${data.published ?? 0} / ${data.open ?? 0}`}
                      tone="gold"
                    />
                  </div>
                </Panel>

                <div className="flex flex-col gap-4">
                  <Panel className="!p-0">
                    <div className="border-b border-[var(--d3-line)] px-5 pt-5 pb-4">
                      <SectionTitle
                        right={
                          <span className="font-mono text-[11px] tabular-nums text-[var(--d3-text-3)]">
                            n = {n}
                          </span>
                        }
                      >
                        Win rate vs break-even
                      </SectionTitle>
                      <div className="flex items-baseline gap-2">
                        <span
                          className="font-mono text-[2rem] leading-none font-bold tabular-nums"
                          style={{ color: hasResults ? (above ? "var(--bull)" : "var(--bear)") : "var(--d3-text-3)" }}
                        >
                          {hasResults ? `${data.win_rate}%` : "—"}
                        </span>
                        <span className="font-mono text-[11.5px] text-[var(--d3-text-3)]">
                          {hasResults ? `${data.wins}W · ${data.losses}L` : "no closed trades yet"}
                        </span>
                      </div>
                    </div>
                    <div className="space-y-4 px-5 py-4">
                      <BreakEvenBar
                        winRate={data.win_rate}
                        needed={hasResults ? data.break_even_actual.needed_win_rate : data.break_even_at_rr.needed_win_rate}
                        sample={n}
                      />
                      <div className="space-y-1.5 text-[12.5px] leading-relaxed text-[var(--d3-text-3)]">
                        <p>
                          At R:R 1:{data.break_even_at_rr.rr}, a trade needs{" "}
                          <span className="text-[var(--d3-text-2)]">{data.break_even_at_rr.needed_win_rate}%</span> just to
                          break even.
                        </p>
                        <p>
                          With this record&apos;s own average win/loss, break-even is{" "}
                          <span className="text-[var(--d3-text-2)]">{data.break_even_actual.needed_win_rate}%</span>.
                        </p>
                      </div>
                    </div>
                  </Panel>

                  <Panel className="!p-0 flex-1">
                    <div className="px-5 pt-5 pb-3">
                      <SectionTitle>What counts</SectionTitle>
                    </div>
                    <dl className="divide-y divide-[var(--d3-line)] border-t border-[var(--d3-line)] text-[13px]">
                      {[
                        ["Published trades", `${data.published ?? 0}`, "live signals all time in scope"],
                        ["Closed results", `${n}`, "filled and settled — the headline sample"],
                        ["Open", `${data.open ?? 0}`, "filled, still running"],
                        ["Unfilled entries", `${data.unfilled}`, "never filled — not counted"],
                        ["Plans", `${data.plans.closed_results}`, `${data.plans.win_rate}% touched target · kept apart`],
                      ].map(([label, value, hint]) => (
                        <div key={label} className="flex items-center justify-between gap-4 px-5 py-2">
                          <div className="min-w-0">
                            <dt className="text-[var(--d3-text-2)]">{label}</dt>
                            <dd className="font-mono text-[10.5px] text-[var(--d3-text-3)]">{hint}</dd>
                          </div>
                          <span className="shrink-0 font-mono text-[14px] font-semibold tabular-nums text-[var(--d3-text)]">
                            {value}
                          </span>
                        </div>
                      ))}
                    </dl>
                  </Panel>
                </div>
              </div>

              {/* recent closed + per-instrument */}
              <div className="grid gap-4 lg:grid-cols-2">
                <Panel className="!p-0">
                  <div className="flex items-center justify-between gap-3 px-5 pt-5 pb-3">
                    <SectionTitle>Last 5 closed results</SectionTitle>
                    <span className="font-mono text-[10.5px] tracking-[0.08em] text-[var(--d3-text-3)] uppercase">
                      newest close first
                    </span>
                  </div>
                  {data.recent_closed?.length ? (
                    <div className="divide-y divide-[var(--d3-line)] border-t border-[var(--d3-line)]">
                      {data.recent_closed.map((row, index) => {
                        const win = (row.r_multiple ?? 0) > 0;
                        return (
                          <div
                            key={row.id}
                            className="flex items-center gap-3 px-5 py-3 transition-colors hover:bg-[color-mix(in_srgb,var(--d3-text)_3%,transparent)]"
                          >
                            <PairMark symbol={row.symbol} size={34} status={win ? "win" : "loss"} />
                            <div className="min-w-0 flex-1">
                              <p className="flex flex-wrap items-center gap-2 font-mono text-[13px]">
                                <span className="font-semibold text-[var(--d3-text)]">{row.symbol}</span>
                                <span className="rounded border border-[var(--d3-line-2)] px-1.5 py-[1px] text-[10.5px] text-[var(--d3-text-3)]">
                                  {row.timeframe}
                                </span>
                                <span className={win ? "text-[var(--bull)]" : "text-[var(--bear)]"}>{row.direction}</span>
                                <span className="text-[var(--d3-text-3)]">
                                  {formatPrice(row.entry, digitsOf(row.symbol))} → {formatPrice(row.target, digitsOf(row.symbol))}
                                </span>
                              </p>
                              <p className="mt-0.5 font-mono text-[10.5px] text-[var(--d3-text-3)]">
                                #{index + 1} · {String(row.state).replace(/_/g, " ")} · closed {fmtWhen(row.closed_at)}
                              </p>
                            </div>
                            <span
                              className={cn(
                                "shrink-0 rounded-lg border px-2.5 py-1 font-mono text-[13px] font-bold tabular-nums",
                                win
                                  ? "border-[var(--bull)]/30 bg-[var(--bull)]/10 text-[var(--bull)]"
                                  : "border-[var(--bear)]/30 bg-[var(--bear)]/10 text-[var(--bear)]",
                              )}
                            >
                              {fmtR(row.r_multiple)}
                            </span>
                          </div>
                        );
                      })}
                    </div>
                  ) : (
                    <div className="border-t border-[var(--d3-line)] px-5 pb-5">
                      <Empty>No closed live trades in this window yet.</Empty>
                    </div>
                  )}
                </Panel>

                <Panel className="!p-0">
                  <div className="px-5 pt-5 pb-3">
                    <SectionTitle>By instrument</SectionTitle>
                  </div>
                  {data.by_symbol.length ? (
                    <div className="divide-y divide-[var(--d3-line)] border-t border-[var(--d3-line)]">
                      {data.by_symbol
                        .slice()
                        .sort((a, b) => b.trades - a.trades)
                        .map((row) => {
                          const rate = row.win_rate ?? (row.trades ? (row.wins / row.trades) * 100 : 0);
                          return (
                            <div key={row.symbol} className="px-5 py-3">
                              <div className="flex items-center justify-between gap-3 font-mono text-[13px]">
                                <span className="flex items-center gap-2.5">
                                  <PairMark symbol={row.symbol} size={24} />
                                  <span className="font-semibold text-[var(--d3-text)]">{row.symbol}</span>
                                  <span className="text-[11px] text-[var(--d3-text-3)]">
                                    {row.trades} trades · {row.wins}W
                                  </span>
                                </span>
                                <span
                                  className={cn(
                                    "font-semibold tabular-nums",
                                    row.total_r > 0 ? "text-[var(--bull)]" : row.total_r < 0 ? "text-[var(--bear)]" : "text-[var(--d3-text-3)]",
                                  )}
                                >
                                  {fmtR(row.total_r)}
                                </span>
                              </div>
                              <div className="mt-2 flex items-center gap-2.5">
                                <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-[var(--d3-surface-2)]">
                                  <div
                                    className="h-full rounded-full"
                                    style={{
                                      width: `${Math.max(0, Math.min(100, rate))}%`,
                                      background: rate >= 50 ? "var(--bull)" : "var(--bear)",
                                      opacity: 0.85,
                                    }}
                                  />
                                </div>
                                <span className="w-[42px] text-right font-mono text-[11px] tabular-nums text-[var(--d3-text-3)]">
                                  {rate.toFixed(0)}%
                                </span>
                              </div>
                            </div>
                          );
                        })}
                    </div>
                  ) : (
                    <div className="border-t border-[var(--d3-line)] px-5 pb-5">
                      <Empty>No instrument has a closed result in this window yet.</Empty>
                    </div>
                  )}
                </Panel>
              </div>

              {/* honesty footer */}
              <Panel className="!p-0">
                <div className="flex flex-col gap-3 px-5 py-4 sm:flex-row sm:items-start">
                  <span className="grid h-8 w-8 shrink-0 place-items-center rounded-lg border border-[var(--d3-line-2)] text-[var(--d3-text-3)]">
                    <ShieldCheck className="h-4 w-4" />
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="flex flex-wrap items-center gap-2 text-[13.5px] font-medium text-[var(--d3-text)]">
                      How this record is counted
                      <Badge tone="neutral">live published only</Badge>
                      {data.demo.closed_results ? (
                        <Badge tone="warn">{data.demo.closed_results} demo excluded</Badge>
                      ) : null}
                    </p>
                    <p className="mt-1 text-[12.5px] leading-relaxed text-[var(--d3-text-3)]">
                      {data.rule}. Unfilled entries and plans never enter these numbers. Past results do not guarantee
                      future outcomes — read sample size and reward:risk together, not win rate alone.
                    </p>
                  </div>
                </div>
              </Panel>
            </>
          );
        }}
      </Async>
    </div>
  );
}
