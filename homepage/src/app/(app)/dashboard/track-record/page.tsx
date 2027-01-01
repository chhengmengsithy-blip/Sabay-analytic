"use client";

/**
 * Track record — the honest scoreboard.
 *
 * Live published trades only: unfilled entries and plans are reported apart and
 * never counted as wins. Every number comes from GET /track-record: sample size
 * (n), win rate read together with reward:risk and break-even, 7d/30d/all-time
 * windows, per-symbol and per-lane splits, and the last five closed results.
 */

import { useState } from "react";
import Link from "next/link";
import { ShieldCheck, TrendingDown, TrendingUp } from "lucide-react";

import { Async } from "@/components/app/async";
import { Badge, Empty, PageHead, Panel, SectionTitle, Select, Sparkline, Stat, Tabs } from "@/components/app/ui";
import { deskApi } from "@/lib/desk-api";
import { useApi } from "@/lib/use-api";
import { cn, formatPrice } from "@/lib/utils";

const WINDOWS = ["7d", "30d", "all"] as const;
const WINDOW_LABELS: Record<(typeof WINDOWS)[number], string> = { "7d": "7 days", "30d": "30 days", all: "All time" };
const SYMBOLS = ["All", "XAUUSD", "BTCUSDT", "ETHUSDT", "EURUSD", "GBPUSD", "NAS100", "USO"];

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
          <Badge tone="jade">
            <ShieldCheck className="h-2.5 w-2.5" /> open record
          </Badge>
        }
      />

      <div className="flex flex-wrap items-center gap-2">
        <Tabs
          tabs={WINDOWS.map((key) => WINDOW_LABELS[key])}
          active={WINDOW_LABELS[window]}
          onChange={(label) => {
            const next = WINDOWS.find((key) => WINDOW_LABELS[key] === label);
            if (next) setWindow(next);
          }}
        />
        <div className="w-[150px]">
          <Select value={symbol} options={SYMBOLS} onChange={setSymbol} ariaLabel="Symbol scope" />
        </div>
        <Link
          href="/dashboard/signals"
          className="ml-auto rounded-lg border border-[var(--d3-line-2)] px-3 py-2 text-[13px] text-[var(--d3-text-2)] transition-colors hover:text-[var(--d3-text)]"
        >
          Open the feed →
        </Link>
      </div>

      <Async query={record}>
        {(data) => {
          const n = data.closed_results;
          const sampleTone = n < 20 ? "warn" : n < 100 ? "neutral" : "jade";
          return (
            <>
              <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                <Stat
                  label="Closed results (n)"
                  value={n}
                  hint={
                    n < 20
                      ? "small sample — read with care"
                      : n < 100
                        ? "moderate sample"
                        : "large sample"
                  }
                  tone={n ? "gold" : undefined}
                />
                <Stat
                  label="Win rate"
                  value={n ? `${data.win_rate}%` : "—"}
                  hint={n ? `break-even needs ${data.break_even_actual.needed_win_rate}%` : "no closed results yet"}
                  tone={n ? (data.above_break_even ? "bull" : "bear") : undefined}
                />
                <Stat
                  label="Total R"
                  value={fmtR(data.total_r)}
                  hint={`expectancy ${fmtR(data.expectancy_r)} per trade`}
                  tone={data.total_r > 0 ? "bull" : data.total_r < 0 ? "bear" : undefined}
                />
                <Stat
                  label="Profit factor"
                  value={data.profit_factor ?? "—"}
                  hint={`avg win ${fmtR(data.avg_win_r)} · avg loss ${fmtR(-Math.abs(data.avg_loss_r))}`}
                  tone={data.profit_factor && data.profit_factor >= 1 ? "bull" : undefined}
                />
              </div>

              <div className="grid gap-3 sm:grid-cols-3">
                <Stat
                  label="Published trades"
                  value={data.published ?? 0}
                  hint={`${data.open ?? 0} still open · ${data.unfilled} unfilled (not counted)`}
                />
                <Stat
                  label="Break-even at 1:1.35"
                  value={`${data.break_even_at_rr.needed_win_rate}%`}
                  hint={`needs ${data.break_even_at_rr.needed_win_rate}% at R:R 1:${data.break_even_at_rr.rr} to break even`}
                />
                <Stat
                  label="Plans in the feed"
                  value={data.plans.closed_results}
                  hint={`${data.plans.win_rate}% touched target · not in the record above`}
                />
              </div>

              <Panel>
                <SectionTitle
                  right={
                    data.equity.length > 1 ? (
                      <span className="font-mono text-[11px] text-[var(--d3-text-3)]">
                        cumulative R · {data.equity.length} points
                      </span>
                    ) : null
                  }
                >
                  Equity curve (R)
                </SectionTitle>
                {data.equity.length > 1 ? (
                  <Sparkline points={data.equity} tone={data.total_r >= 0 ? "bull" : "bear"} className="h-16 w-full" />
                ) : (
                  <Empty>Not enough closed results to draw a curve yet.</Empty>
                )}
                <p className="mt-3 font-mono text-[11px] leading-relaxed text-[var(--d3-text-3)]">{data.rule}</p>
              </Panel>

              <div className="grid gap-4 lg:grid-cols-2">
                <Panel className="!p-0">
                  <div className="px-4 pt-4">
                    <SectionTitle>Scope honesty</SectionTitle>
                  </div>
                  <div className="space-y-2 border-b border-[var(--d3-line)] px-4 pb-4 text-[13px] leading-relaxed text-[var(--d3-text-2)]">
                    <p>
                      <Badge tone={sampleTone as "warn" | "neutral" | "jade"}>n = {n}</Badge>{" "}
                      A 20-trade sample is smaller than 1,000: the headline can swing on one or two results.
                    </p>
                    <p>
                      Read win rate with its reward:risk. At 1:1.35 the break-even win rate is{" "}
                      {data.break_even_at_rr.needed_win_rate}%; with this record&apos;s own average win and loss it is{" "}
                      {data.break_even_actual.needed_win_rate}%.
                    </p>
                    <p>
                      Plans whose target was touched ({data.plans.closed_results}) are kept apart — a plan is not a trade.
                      Demo rows are excluded from these numbers{data.demo.closed_results ? ` (${data.demo.closed_results} demo trades hidden)` : ""}.
                    </p>
                  </div>
                </Panel>

                <Panel className="!p-0">
                  <div className="px-4 pt-4">
                    <SectionTitle>Last 5 closed results</SectionTitle>
                  </div>
                  {data.recent_closed?.length ? (
                    <div className="divide-y divide-[var(--d3-line)]">
                      {data.recent_closed.map((row) => {
                        const win = (row.r_multiple ?? 0) > 0;
                        return (
                          <div key={row.id} className="flex items-center gap-3 px-4 py-2.5">
                            <span
                              className={cn(
                                "grid h-7 w-7 shrink-0 place-items-center rounded-md",
                                win ? "bg-[var(--bull)]/10 text-[var(--bull)]" : "bg-[var(--bear)]/10 text-[var(--bear)]",
                              )}
                            >
                              {win ? <TrendingUp className="h-3.5 w-3.5" /> : <TrendingDown className="h-3.5 w-3.5" />}
                            </span>
                            <div className="min-w-0 flex-1">
                              <p className="flex flex-wrap items-center gap-2 font-mono text-[13px]">
                                <span className="font-semibold">{row.symbol}</span>
                                <span className="text-[var(--d3-text-3)]">{row.timeframe}</span>
                                <span className={win ? "text-[var(--bull)]" : "text-[var(--bear)]"}>{row.direction}</span>
                                <span className="text-[var(--d3-text-3)]">
                                  {formatPrice(row.entry, 2)} → {formatPrice(row.target, 2)}
                                </span>
                              </p>
                              <p className="mt-0.5 font-mono text-[11px] text-[var(--d3-text-3)]">
                                {String(row.state).replace(/_/g, " ")} · closed {fmtWhen(row.closed_at)}
                              </p>
                            </div>
                            <span
                              className={cn(
                                "shrink-0 font-mono text-[14px] font-bold tabular-nums",
                                win ? "text-[var(--bull)]" : "text-[var(--bear)]",
                              )}
                            >
                              {fmtR(row.r_multiple)}
                            </span>
                          </div>
                        );
                      })}
                    </div>
                  ) : (
                    <div className="px-4 pb-4">
                      <Empty>No closed live trades yet.</Empty>
                    </div>
                  )}
                </Panel>
              </div>

              {data.by_symbol.length ? (
                <Panel className="!p-0">
                  <div className="px-4 pt-4">
                    <SectionTitle>By instrument · {WINDOW_LABELS[window].toLowerCase()}</SectionTitle>
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full min-w-[520px] text-left">
                      <thead>
                        <tr className="border-y border-[var(--d3-line)] font-mono text-[11px] tracking-[0.1em] text-[var(--d3-text-3)] uppercase">
                          <th className="px-4 py-2 font-medium">Symbol</th>
                          <th className="px-3 py-2 text-right font-medium">Trades</th>
                          <th className="px-3 py-2 text-right font-medium">Wins</th>
                          <th className="px-3 py-2 text-right font-medium">Win rate</th>
                          <th className="px-4 py-2 text-right font-medium">Total R</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[var(--d3-line)] font-mono text-[13px] tabular-nums">
                        {data.by_symbol.map((row) => (
                          <tr key={row.symbol}>
                            <td className="px-4 py-2 font-semibold">{row.symbol}</td>
                            <td className="px-3 py-2 text-right">{row.trades}</td>
                            <td className="px-3 py-2 text-right">{row.wins}</td>
                            <td className="px-3 py-2 text-right">{row.win_rate}%</td>
                            <td
                              className={cn(
                                "px-4 py-2 text-right font-semibold",
                                row.total_r > 0 ? "text-[var(--bull)]" : row.total_r < 0 ? "text-[var(--bear)]" : "",
                              )}
                            >
                              {fmtR(row.total_r)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </Panel>
              ) : null}
            </>
          );
        }}
      </Async>
    </div>
  );
}
