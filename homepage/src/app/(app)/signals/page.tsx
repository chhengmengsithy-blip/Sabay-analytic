"use client";

import { useMemo, useState } from "react";
import { Filter, Radio } from "lucide-react";

import { Async } from "@/components/app/async";
import { Reveal } from "@/components/app/reveal";
import { DecisionHistory } from "@/components/app/terminal/decision-history";
import { Badge, Empty, PageHead, Panel, SectionTitle, Stat, Tabs } from "@/components/app/ui";
import { deskApi } from "@/lib/desk-api";
import { useApi } from "@/lib/use-api";
import { cn, formatPrice } from "@/lib/utils";

const OUTCOME_TABS = ["All", "Wins", "Losses", "Open", "Unfilled"];
const SYMBOL_TABS = ["All", "XAUUSD", "BTCUSDT", "EURUSD", "NAS100"];

export default function SignalsPage() {
  const [symbol, setSymbol] = useState("All");
  const [outcome, setOutcome] = useState("All");
  const query = useApi(() => deskApi.signals(100), []);
  const record = useApi(() => deskApi.trackRecord("all"), []);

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
        title="The desk feed"
        sub="Every published setup with its own outcome, including the ones that never filled. Unfilled entries are not results and are never counted as wins."
        right={
          <Badge tone="jade">
            <Radio className="h-2.5 w-2.5" /> live
          </Badge>
        }
      />

      <Reveal>
      <Async query={record}>
        {(data) => (
          <div className="grid gap-3 sm:grid-cols-4">
            <Stat label="Published" value={query.data?.count ?? 0} hint="All symbols, all time" />
            <Stat label="Closed results" value={data.closed_results} hint={`${data.wins} wins · ${data.losses} losses`} tone="bull" />
            <Stat
              label="Win rate"
              value={data.closed_results ? `${data.win_rate}%` : "—"}
              hint={`break-even ${data.break_even_actual.needed_win_rate}% · n=${data.closed_results}`}
              tone={data.above_break_even ? "bull" : "bear"}
            />
            <Stat label="Total R" value={`${data.total_r > 0 ? "+" : ""}${data.total_r}R`} hint="Sum of closed results" />
          </div>
        )}
      </Async>

      <div className="flex flex-wrap items-center gap-2">
        <Filter className="h-3.5 w-3.5 text-[#71717a]" />
        <Tabs tabs={SYMBOL_TABS} active={symbol} onChange={setSymbol} />
        <span className="mx-1 h-4 w-px bg-[#fafafa]/10" />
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
                return (
                  <Panel
                    key={row.id}
                    className={cn(
                      "!p-0 border-l-2 transition-colors hover:border-[#e3af35]/40",
                      row.direction === "BUY" ? "border-l-[#0ecb81]/60" : "border-l-[#f6465d]/60",
                    )}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#fafafa]/[0.08] px-4 py-2.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-[14px] text-[#fafafa]">{row.symbol}</span>
                        <span className="font-mono text-[13px] text-[#71717a]">{row.timeframe}</span>
                        <Badge tone="neutral">{row.playbook}</Badge>
                        <Badge tone={row.direction === "BUY" ? "bull" : "bear"}>{row.direction}</Badge>
                        {row.conviction === "High" ? <Badge tone="gold">High conviction</Badge> : null}
                      </div>
                      <Badge tone={closed ? (win ? "jade" : "bear") : row.filled ? "info" : "warn"}>
                        {closed ? `${win ? "Win" : "Loss"}${row.r_multiple !== null ? ` · ${row.r_multiple > 0 ? "+" : ""}${row.r_multiple}R` : ""}` : row.filled ? "Open" : "Not filled"}
                      </Badge>
                    </div>
                    <div className="grid grid-cols-3 gap-px bg-[#fafafa]/[0.03] sm:grid-cols-6">
                      {[
                        ["Entry", formatPrice(row.entry, 2)],
                        ["Target", formatPrice(row.target, 2)],
                        ["Stop", formatPrice(row.stop, 2)],
                        ["Opened", new Date(row.opened_at).toLocaleDateString("en-GB")],
                        ["Closed", row.closed_at ? new Date(row.closed_at).toLocaleDateString("en-GB") : "—"],
                        ["State", row.state],
                      ].map(([label, value]) => (
                        <div key={label} className="bg-[#17171b] px-3 py-2">
                          <p className="font-mono text-[11px] tracking-[0.12em] text-[#71717a] uppercase">{label}</p>
                          <p
                            className={cn(
                              "mt-0.5 truncate font-mono text-[13px] tabular-nums",
                              label === "State"
                                ? closed
                                  ? win
                                    ? "text-[#25dca0]"
                                    : "text-[#ff6b7d]"
                                  : "text-[#eec163]"
                                : "text-[#d5dbd1]",
                            )}
                          >
                            {value}
                          </p>
                        </div>
                      ))}
                    </div>
                    {row.cautions.length > 0 ? (
                      <ul className="space-y-1 px-4 py-2.5">
                        {row.cautions.map((caution) => (
                          <li key={caution} className="flex gap-1.5 text-[14px] leading-relaxed text-[#ff9f43]/90">
                            <span aria-hidden>•</span> {caution}
                          </li>
                        ))}
                      </ul>
                    ) : null}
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
        <p className="text-[14px] leading-relaxed text-[#9aa6b5]">
          A result is a trade whose target, stop or break-even the market touched. An entry that never filled, or a trade that timed
          out, is listed but never counted. Reaching TP1 alone is not a win in this record.
        </p>
      </Panel>
      </Reveal>
    </div>
  );
}
