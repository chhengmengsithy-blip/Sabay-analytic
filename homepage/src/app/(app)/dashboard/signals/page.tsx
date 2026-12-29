"use client";

import { useMemo, useState } from "react";
import { Filter, Radio, ShieldCheck } from "lucide-react";

import { Async } from "@/components/app/async";
import { Reveal } from "@/components/app/reveal";
import { DecisionHistory } from "@/components/app/terminal/decision-history";
import { Badge, Empty, PageHead, Panel, SectionTitle, Stat, Tabs } from "@/components/app/ui";
import { deskApi } from "@/lib/desk-api";
import { useApi } from "@/lib/use-api";
import { cn, formatPrice } from "@/lib/utils";

const OUTCOME_TABS = ["All", "Wins", "Losses", "Open", "Unfilled"];
const SYMBOL_TABS = ["All", "XAUUSD", "BTCUSDT", "ETHUSDT", "EURUSD", "GBPUSD", "NAS100", "USO"];

export default function SignalsPage() {
  const [symbol, setSymbol] = useState("All");
  const [outcome, setOutcome] = useState("All");
  const scope = symbol === "All" ? undefined : symbol;
  // Both the feed and the record follow the selected symbol: choosing XAUUSD
  // shows XAUUSD's signals, win rate, closed, open and published counts instead
  // of the desk-wide totals, while All keeps every instrument together.
  const query = useApi(() => deskApi.signals(100, scope), [symbol]);
  const record = useApi(() => deskApi.trackRecord("all", scope), [symbol]);

  const rows = useMemo(() => {
    const list = query.data?.signals ?? [];
    return list.filter((row) => {
      if (symbol !== "All" && row.symbol !== symbol) return false;
      if (outcome === "All") return true;
      const closed = row.filled && row.closed_at !== null;
      if (outcome === "Open") return !closed && row.filled;
      if (outcome === "Unfilled") return !row.filled;
      if (outcome === "Wins") return closed && (row.r_multiple ?? 0) > 0;
      if (outcome === "Losses") return closed && (row.r_multiple ?? 0) <= 0;
      return true;
    });
  }, [query.data, symbol, outcome]);

  return (
    <div className="space-y-5">
      <PageHead
        eyebrow="Signals"
        title={symbol === "All" ? "The desk feed · all symbols" : `The desk feed · ${symbol}`}
        sub={
          symbol === "All"
            ? "SABAY Engine v26.0 · Every published setup across every symbol, with its own outcome, including the ones that never filled. Unfilled entries are not results and are never counted as wins."
            : `SABAY Engine v26.0 · Published setups, win rate, closed, open and unfilled results for ${symbol} only.`
        }
        right={
          <Badge tone="jade">
            <Radio className="h-2.5 w-2.5" /> live
          </Badge>
        }
      />

      <Reveal>
      <Async query={record}>
        {(data) => (
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
            <Stat
              label="Published"
              value={data.published ?? query.data?.live_total ?? query.data?.count ?? 0}
              hint={`live, all time · ${query.data?.total ?? 0} rows incl. demo`}
            />
            <Stat label="Closed results" value={data.closed_results} hint={`${data.wins} wins · ${data.losses} losses`} tone="bull" />
            <Stat label="Open" value={data.open ?? 0} hint="filled trades still running" />
            <Stat
              label="Win rate"
              value={data.closed_results ? `${data.win_rate}%` : "—"}
              hint={`break-even ${data.break_even_actual.needed_win_rate}% · n=${data.closed_results}`}
              tone={data.above_break_even ? "bull" : "bear"}
            />
            <div className="col-span-2 lg:col-span-1">
              <Stat
                label="Total R"
                value={`${data.total_r > 0 ? "+" : ""}${data.total_r}R`}
                hint="sum of closed results"
                tone="gold"
              />
            </div>
          </div>
        )}
      </Async>

      <Async query={record}>
        {(data) => {
          const notes: string[] = [];
          const gate = data.since_gate;
          if (gate?.closed_results) {
            notes.push(
              `gate-era trades: n=${gate.closed_results} · ${gate.win_rate}% win · ${gate.total_r > 0 ? "+" : ""}${gate.total_r}R (${gate.expectancy_r > 0 ? "+" : ""}${gate.expectancy_r}R per trade)`,
            );
          } else {
            notes.push("no gate-era trade has closed yet — the all-time numbers above include signals from the old ungated engine");
          }
          if (data.plans?.closed_results) {
            notes.push(
              `${data.plans.closed_results} plans (${data.plans.win_rate}% of their targets touched, ${data.plans.total_r > 0 ? "+" : ""}${data.plans.total_r}R) are in the feed but not in these numbers — only a published TRADE NOW is a trade.`,
            );
          }
          if (data.demo?.closed_results) {
            notes.push(
              `${data.demo.closed_results} demo trades (${data.demo.win_rate}% win, ${data.demo.total_r > 0 ? "+" : ""}${data.demo.total_r}R) are excluded.`,
            );
          }
          return notes.length ? (
            <div className="flex items-start gap-2 rounded-xl border border-[color-mix(in_srgb,var(--d3-text)_0.08%,transparent)] bg-[color-mix(in_srgb,var(--d3-text)_0.02%,transparent)] px-3 py-2.5">
              <ShieldCheck className="mt-[2px] h-3.5 w-3.5 shrink-0 text-[var(--d3-text-3)]" />
              <p className="font-mono text-[12px] leading-relaxed text-[var(--d3-text-3)]">Live published signals only · {notes.join(" ")}</p>
            </div>
          ) : null;
        }}
      </Async>

      <div className="flex flex-wrap items-center gap-2">
        <Filter className="h-3.5 w-3.5 text-[var(--d3-text-3)]" />
        <Tabs tabs={SYMBOL_TABS} active={symbol} onChange={setSymbol} />
        <span className="mx-1 h-4 w-px bg-[#f2f5f9]/10" />
        <Tabs tabs={OUTCOME_TABS} active={outcome} onChange={setOutcome} />
      </div>

      <Async query={query}>
        {(data) =>
          rows.length === 0 ? (
            <Panel>
              <Empty>
                {data.count === 0
                  ? "No signals yet. Carry a card from the terminal to publish the first one."
                  : "No signals match these filters."}
              </Empty>
            </Panel>
          ) : (
            <div className="space-y-3">
              {rows.map((row) => {
                const closed = row.closed_at !== null;
                const win = closed && (row.r_multiple ?? 0) > 0;
                const buy = row.direction === "BUY";
                // One accent per meaning, same as everywhere else on the desk:
                // jade bull / coral bear / amber caution. The outcome badge is the
                // row's loudest element because the outcome is the row's point.
                const dir = buy ? "#25dca0" : "#ff6b7d";
                const outcome = closed
                  ? { label: win ? "Win" : "Loss", r: row.r_multiple, color: win ? "#25dca0" : "#ff6b7d" }
                  : row.filled
                    ? { label: "Open", r: null, color: "#c9970d" }
                    : { label: "Not filled", r: null, color: "#ff9f43" };
                return (
                  <Panel key={row.id} className="!p-0 overflow-hidden transition-colors hover:border-[#f0b90b]/40">
                    <div className="flex">
                      {/* the side of the trade, as an edge the eye anchors on */}
                      <span aria-hidden className="w-[3px] shrink-0" style={{ background: dir, opacity: 0.75 }} />
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/[0.07] px-4 py-2.5">
                          <div className="flex min-w-0 flex-wrap items-center gap-2">
                            <span className="font-mono text-[15px] font-semibold text-[var(--d3-text)]">{row.symbol}</span>
                            <span className="font-mono text-[13px] text-[var(--d3-text-3)]">{row.timeframe}</span>
                            <Badge tone={buy ? "bull" : "bear"}>{row.direction}</Badge>
                            <span className="rounded-full border border-white/[0.09] bg-white/[0.03] px-2 py-[2px] font-mono text-[11px] tracking-[0.08em] text-[var(--d3-text-2)] uppercase">
                              {row.playbook}
                            </span>
                            {row.conviction === "High" ? (
                              <span
                                className="rounded-full border px-2 py-[2px] font-mono text-[11px] tracking-[0.08em] uppercase"
                                style={{ color: "#fbd34d", borderColor: "rgba(251,211,77,0.35)" }}
                              >
                                high conviction
                              </span>
                            ) : null}
                            {/* A published trade and a plan share the feed; they must not look alike. */}
                            {row.kind === "TRADE_NOW" ? <Badge tone="jade">Trade now</Badge> : null}
                            {row.kind === "PLAN" ? <Badge tone="neutral">Plan</Badge> : null}
                            {row.kind === "RESTING" ? <Badge tone="info">Waiting</Badge> : null}
                            {row.grade ? (
                              <span className="rounded-full border border-white/[0.09] px-2 py-[2px] font-mono text-[11px] tracking-[0.08em] text-[var(--d3-text-2)] uppercase">
                                grade {row.grade}
                              </span>
                            ) : null}
                            {typeof row.strength === "number" ? (
                              <span className="rounded-full border border-white/[0.09] px-2 py-[2px] font-mono text-[11px] tracking-[0.08em] text-[var(--d3-text-2)] uppercase">
                                strength {Math.min(100, Math.round(row.strength <= 1 ? row.strength * 100 : row.strength))}%
                              </span>
                            ) : null}
                            {row.trade_ready === false ? (
                              <span className="rounded-full border border-[#ff9f43]/35 px-2 py-[2px] font-mono text-[11px] tracking-[0.08em] text-[#e8c79a] uppercase">
                                plan only
                              </span>
                            ) : null}
                            {/* The shipped demo history sits in the same list; it has to say so. */}
                            {row.source === "seed" ? <Badge tone="warn">Demo</Badge> : null}
                          </div>
                          {/* the outcome, as a number: the reason this row exists */}
                          <span
                            className="inline-flex shrink-0 items-baseline gap-1.5 rounded-lg border px-2.5 py-1"
                            style={{
                              color: outcome.color,
                              borderColor: outcome.color + "44",
                              background: outcome.color + "14",
                            }}
                          >
                            <span className="font-mono text-[11px] tracking-[0.14em] uppercase" style={{ opacity: 0.85 }}>
                              {outcome.label}
                            </span>
                            {outcome.r !== null && outcome.r !== undefined ? (
                              <span className="font-mono text-[15px] font-bold tabular-nums">
                                {outcome.r > 0 ? "+" : ""}
                                {outcome.r}R
                              </span>
                            ) : null}
                          </span>
                        </div>
                        <div className="grid grid-cols-3 gap-2 p-2.5 sm:grid-cols-6">
                          {[
                            /* Neutral values go through classes, not inline styles: the
                               generated light theme remaps the class colours to dark
                               ink, and an inline style would bypass that and vanish. */
                            ["Entry", formatPrice(row.entry, 2), "text-[#e4e9ef]"],
                            ["Target", formatPrice(row.target, 2), "text-[#25dca0]"],
                            ["Stop", formatPrice(row.stop, 2), "text-[#ff6b7d]"],
                            [
                              "Opened",
                              new Date(row.opened_at).toLocaleDateString("en-GB", { day: "2-digit", month: "short" }),
                              "text-[var(--d3-text-2)]",
                            ],
                            [
                              "Closed",
                              row.closed_at
                                ? new Date(row.closed_at).toLocaleDateString("en-GB", { day: "2-digit", month: "short" })
                                : "—",
                              "text-[var(--d3-text-2)]",
                            ],
                            // The engine's enum is snake_case; printing it raw read
                            // as a bug ("not_filled") rather than a plain word.
                            ["State", String(row.state).replace(/_/g, " "), "text-[var(--accent)]"],
                          ].map(([label, value, tone]) => (
                            <div
                              key={label as string}
                              className="rounded-lg border border-white/[0.07] bg-[var(--d3-surface-2)] px-2.5 py-1.5"
                              style={{ borderTopWidth: 2, borderTopColor: "rgba(255,255,255,0.18)" }}
                            >
                              <p className="font-mono text-[11px] tracking-[0.12em] text-[var(--d3-text-3)] uppercase">{label}</p>
                              <p className={cn("mt-0.5 truncate font-mono text-[13px] font-semibold tabular-nums", tone as string)}>
                                {value}
                              </p>
                            </div>
                          ))}
                        </div>
                        {row.exit_policy || row.tp2 != null ? (
                          <p className="px-4 pb-2 font-mono text-[11px] leading-relaxed text-[var(--d3-text-3)]">
                            exit: {row.exit_policy ?? "scale out TP1-TP4, runner to TP5"}
                            {row.tp2 != null ? ` · TP2 ${formatPrice(row.tp2, 2)}` : ""}
                            {row.tp3 != null ? ` · TP3 ${formatPrice(row.tp3, 2)}` : ""}
                            {row.tp4 != null ? ` · TP4 ${formatPrice(row.tp4, 2)}` : ""}
                            {row.tp5 != null ? ` · TP5 ${formatPrice(row.tp5, 2)}` : ""}
                            {row.tier_label ? ` · ${row.tier_label}` : ""}
                          </p>
                        ) : null}
                        {row.cautions.length > 0 ? (
                          <ul className="space-y-1 px-4 pb-3">
                            {row.cautions.map((caution) => (
                              <li
                                key={caution}
                                className="flex gap-1.5 rounded-md border-l-2 border-[#ff9f43]/60 bg-white/[0.02] px-2 py-1 text-[13px] leading-relaxed text-[#e8c79a]"
                              >
                                {caution}
                              </li>
                            ))}
                          </ul>
                        ) : null}
                      </div>
                    </div>
                  </Panel>
                );
              })}
            </div>
          )
        }
      </Async>

      </Reveal>
      <Reveal delay={140}>
      <Panel className="!p-0">
        <div className="px-4 pt-3">
          <SectionTitle>Decisions the desk made</SectionTitle>
        </div>
        <DecisionHistory symbol={symbol === "All" ? undefined : symbol} digits={2} />
      </Panel>

      </Reveal>
      <Reveal delay={180}>
      <Panel>
        <SectionTitle>How this page counts</SectionTitle>
        <p className="text-[14px] leading-relaxed text-[var(--d3-text-2)]">
          A result is a trade whose target, stop or break-even the market touched. An entry that never filled, or a trade that timed
          out, is listed but never counted. Reaching TP1 alone is not a win in this record.
        </p>
      </Panel>
      </Reveal>
    </div>
  );
}
