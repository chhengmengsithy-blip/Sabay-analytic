"use client";

/**
 * SABAY ANALYTICS — six agents panel.
 *
 * Read order, fixed: the decision first, then the six agents that fed it, then
 * the consensus behind it, then the facts and the risk gate. Everything that is
 * bookkeeping (the full strategy ledger, missing-data lists) is collapsed —
 * open only on demand, so the panel reads like a brief, not a log.
 *
 * One accent per meaning, desk-wide: jade = bull/agrees, coral = bear/against,
 * amber = caution, gold = the desk's own read. Status chips stay grey unless
 * the state itself is good or bad news.
 */

import { AlertTriangle, Brain, CheckCircle2, ChevronDown, CircleDashed, Minus, Newspaper, Scale, TrendingDown, TrendingUp, Wallet } from "lucide-react";
import { useState } from "react";
import { cn } from "@/lib/utils";
import { fmtPrice } from "@/lib/market";
import type { SixAgentOutcome, StrategyRowReport } from "@/lib/analysis-types";

const JADE = "#25dca0";
const CORAL = "#ff6b7d";
const AMBER = "#ff9f43";

const AGENT_ICON = {
  technical: TrendingUp,
  fundamental: Wallet,
  sentiment: Scale,
  news: Newspaper,
  risk: AlertTriangle,
  final: Brain,
} as const;

/** Engine vocabulary made readable: NOT_APPLICABLE -> not applicable. */
function tidy(text: string): string {
  return text
    .replace(/NOT_APPLICABLE/g, "not applicable")
    .replace(/INSUFFICIENT_DATA/g, "insufficient data")
    .replace(/NO_SETUP/g, "no setup")
    .replace(/_/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

/** One agent as a card: name + verdict up top, summary clamped to two lines,
    timing demoted to a muted meta line. A report is a finding, not a log row. */
function AgentCard({ agent }: { agent: SixAgentOutcome["technical"]["agent"] }) {
  const Icon = AGENT_ICON[agent.agent as keyof typeof AGENT_ICON] ?? CircleDashed;
  const ok = agent.status === "ok";
  const bull = agent.direction === "BULLISH";
  const bear = agent.direction === "BEARISH";
  const accent = bull ? JADE : bear ? CORAL : "#98a3b0";
  return (
    <div className="rounded-xl border border-white/[0.07] bg-[#10151c] p-2.5">
      <div className="flex items-center gap-1.5">
        <span
          className="grid h-6 w-6 shrink-0 place-items-center rounded-lg"
          style={{ background: ok ? "rgba(240,185,11,0.10)" : "rgba(246,70,93,0.10)" }}
        >
          <Icon className="h-3 w-3" style={{ color: ok ? "#fbd34d" : CORAL }} />
        </span>
        <span className="min-w-0 flex-1 truncate font-mono text-[11px] tracking-[0.1em] text-[#c2c9d2] uppercase">
          {agent.name}
        </span>
        {agent.direction !== "NEUTRAL" ? (
          <span className="font-mono text-[11px] font-semibold" style={{ color: accent }}>
            {bull ? "▲" : "▼"} {bull ? "bull" : "bear"}
          </span>
        ) : (
          <Minus className="h-3 w-3 text-[#7c8794]" />
        )}
      </div>
      <p className="mt-1.5 line-clamp-2 min-h-[2lh] font-mono text-[11px] leading-relaxed text-[#8d99a6]" title={tidy(agent.summary)}>
        {tidy(agent.summary) || "No report."}
      </p>
      <p className="mt-1.5 font-mono text-[11px] tracking-[0.08em] text-[#667484]">
        {agent.confidence > 0 ? `${Math.round(agent.confidence * 100)}% · ` : ""}
        {Math.round(agent.elapsed_ms)}ms
        {agent.error ? <span style={{ color: CORAL }}> · failed</span> : null}
      </p>
      {agent.error ? (
        <p className="mt-0.5 line-clamp-2 font-mono text-[11px] leading-relaxed" style={{ color: CORAL }}>
          {agent.error}
        </p>
      ) : agent.missing.length ? (
        <p className="mt-0.5 font-mono text-[11px] text-[#e8c79a]">missing {agent.missing.length} item{agent.missing.length === 1 ? "" : "s"}</p>
      ) : null}
    </div>
  );
}

/** Strategy consensus: a balance line plus supporting/against pills. The full
    ledger stays one click away, not on the page. */
function Consensus({
  strategies,
  noData,
  notApplicable,
  final,
}: {
  strategies: StrategyRowReport[];
  noData: StrategyRowReport[];
  notApplicable: StrategyRowReport[];
  final: SixAgentOutcome["final"];
}) {
  const [open, setOpen] = useState(false);
  const bullish = strategies.filter((row) => row.direction === "BULLISH").length;
  const bearish = strategies.filter((row) => row.direction === "BEARISH").length;
  const total = bullish + bearish || 1;
  return (
    <section className="px-3 py-2.5">
      <div className="flex items-baseline justify-between gap-2">
        <span className="font-mono text-[11px] tracking-[0.14em] text-[#8d99a6] uppercase">Strategy consensus</span>
        <span className="font-mono text-[11px] tabular-nums text-[#9aa6b5]">
          {strategies.length} with a reading
          {noData.length ? <span className="text-[#667484]"> · {noData.length} silent</span> : null}
          {notApplicable.length ? <span className="text-[#667484]"> · {notApplicable.length} n/a</span> : null}
        </span>
      </div>

      {/* one balance bar instead of a table of rows */}
      <div className="mt-2 flex h-[5px] overflow-hidden rounded-full bg-white/[0.07]">
        <span style={{ width: `${(bullish / total) * 100}%`, background: JADE, opacity: 0.85 }} />
        <span className="w-px bg-white/[0.25]" />
        <span style={{ width: `${(bearish / total) * 100}%`, background: CORAL, opacity: 0.85 }} />
      </div>
      <div className="mt-1 flex items-baseline justify-between font-mono text-[11px] tabular-nums">
        <span style={{ color: JADE }}>{bullish} bullish</span>
        <span style={{ color: CORAL }}>{bearish} bearish</span>
      </div>

      {final.supporting_strategies.length || final.conflicting_strategies.length ? (
        <div className="mt-2 space-y-1">
          {final.supporting_strategies.length ? (
            <p className="font-mono text-[11px] leading-relaxed">
              <span className="text-[#667484]">for it: </span>
              <span style={{ color: JADE }}>{final.supporting_strategies.slice(0, 4).join(", ")}</span>
            </p>
          ) : null}
          {final.conflicting_strategies.length ? (
            <p className="font-mono text-[11px] leading-relaxed">
              <span className="text-[#667484]">against: </span>
              <span style={{ color: CORAL }}>{final.conflicting_strategies.slice(0, 4).join(", ")}</span>
            </p>
          ) : null}
        </div>
      ) : null}

      {strategies.length ? (
        <button
          type="button"
          onClick={() => setOpen((value) => !value)}
          className="mt-2 flex items-center gap-1 font-mono text-[11px] tracking-[0.1em] text-[#667484] uppercase transition-colors hover:text-[#8d99a6]"
        >
          <ChevronDown className={cn("h-3 w-3 transition-transform", open && "rotate-180")} />
          full ledger · {strategies.length}
        </button>
      ) : null}
      {open ? (
        <ul className="mt-1.5 space-y-[3px]">
          {strategies.map((row) => {
            const bull = row.direction === "BULLISH";
            const bear = row.direction === "BEARISH";
            return (
              <li key={row.id} className="flex items-baseline gap-2 font-mono text-[11px]">
                <span className="w-[34px] shrink-0 font-semibold" style={{ color: bull ? JADE : bear ? CORAL : "#7c8794" }}>
                  {bull ? "▲" : bear ? "▼" : "·"}
                </span>
                <span className="w-[96px] shrink-0 truncate text-[#b9c2d4]" title={row.name}>
                  {row.name}
                </span>
                <span className="min-w-0 flex-1 truncate text-[#7c8794]" title={row.evidence[0] ?? row.note ?? row.confirmation_conditions}>
                  {row.evidence[0] ?? row.note ?? row.confirmation_conditions}
                </span>
              </li>
            );
          })}
        </ul>
      ) : null}
    </section>
  );
}

function Divider() {
  return <div className="border-t border-white/[0.06]" />;
}

export function SixAgentsPanel({
  data,
  busy,
  error,
  digits,
  onRetry,
}: {
  data: SixAgentOutcome | null;
  busy: boolean;
  error: string | null;
  digits: number;
  onRetry?: () => void;
}) {
  if (!data) {
    return (
      <div className="p-3">
        <p className="font-mono text-[12px] text-[#8d99a6]">
          {busy ? "Running the six agents…" : (error ?? "This tab runs the six agents on the current chart.")}
        </p>
        {!busy && onRetry ? (
          <button
            type="button"
            onClick={onRetry}
            className="mt-2 inline-flex min-h-6 items-center rounded border border-[#f2f5f9]/[0.14] px-2 py-[1px] font-mono text-[11px] text-[#ffd75e] hover:bg-[#f2f5f9]/[0.05]"
          >
            Run again
          </button>
        ) : null}
        <p className="mt-1.5 font-mono text-[11px] leading-relaxed text-[#667484]">
          Technical · Fundamental · Sentiment · News · Risk · Final decision. A missing report is never filled in with a guess.
        </p>
      </div>
    );
  }

  const { technical, fundamental, sentiment, news, risk, final } = data;
  const notApplicable = technical.strategies.filter((row) => row.status === "NOT_APPLICABLE");
  const noData = technical.strategies.filter((row) => row.status === "INSUFFICIENT_DATA");
  const strategies = technical.strategies.filter(
    (row) => row.status !== "NOT_APPLICABLE" && !noData.includes(row),
  );
  const priced = final.decision !== "NO_SETUP";
  const buy = final.decision.startsWith("BUY");
  const sell = final.decision.startsWith("SELL");
  const accent = buy ? JADE : sell ? CORAL : "#98a3b0";
  const agents = [technical, fundamental, sentiment, news, risk, final].map((part) => part.agent);

  return (
    <div className="pb-2">
      {/* ── the verdict first ──────────────────────────────────────── */}
      <div className={cn("relative overflow-hidden px-3.5 py-3", buy ? "bg-[#0ecb81]/[0.05]" : sell ? "bg-[#f6465d]/[0.05]" : "bg-white/[0.02]")}>
        <span aria-hidden className="absolute inset-y-0 left-0 w-[3px]" style={{ background: accent, opacity: 0.7 }} />
        <div className="relative flex items-center justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <span
              className="grid h-9 w-9 shrink-0 place-items-center rounded-lg border"
              style={{
                background: buy ? "rgba(14,203,129,0.12)" : sell ? "rgba(246,70,93,0.12)" : "rgba(255,255,255,0.05)",
                borderColor: buy ? "rgba(14,203,129,0.35)" : sell ? "rgba(246,70,93,0.35)" : "rgba(255,255,255,0.12)",
              }}
            >
              {buy ? <TrendingUp className="h-4 w-4" style={{ color: JADE }} /> : sell ? <TrendingDown className="h-4 w-4" style={{ color: CORAL }} /> : <Minus className="h-4 w-4 text-[#ccd3db]" />}
            </span>
            <div>
              <p className="font-display text-[20px] leading-none font-extrabold tracking-[-0.02em]" style={{ color: accent }}>
                {final.decision.replace(/_/g, " ")}
              </p>
              <p className="mt-1 font-mono text-[11px] tracking-[0.14em] text-[#7c8794] uppercase">
                {data.symbol} · {data.timeframe} · {data.status}
              </p>
            </div>
          </div>
          <div className="text-right">
            <p className="font-display text-[18px] leading-none font-extrabold tabular-nums" style={{ color: accent }}>
              {final.confidence > 0 ? `${Math.round(final.confidence * 100)}%` : "—"}
            </p>
            <p className="mt-1 font-mono text-[11px] tracking-[0.14em] text-[#7c8794] uppercase">{final.setup_type || "no setup"}</p>
          </div>
        </div>

        {priced ? (
          <div className="relative mt-2.5 grid grid-cols-4 gap-1.5">
            {[
              ["Entry", final.entry, "#e4e9ef"],
              ["Stop", final.stop, CORAL],
              ["TP 1", final.tp1, JADE],
              ["TP 2", final.tp2, JADE],
              ...(final.tp3 != null ? [["TP 3", final.tp3, JADE] as const] : []),
              ...(final.tp4 != null ? [["TP 4", final.tp4, JADE] as const] : []),
              ...(final.tp5 != null ? [["TP 5", final.tp5, JADE] as const] : []),
            ].map(([label, value, tone]) => (
              <div
                key={String(label)}
                className="rounded-lg border border-white/[0.07] bg-[#10151c] px-1.5 py-1"
                style={{ borderTopColor: tone as string, borderTopWidth: 2 }}
              >
                <p className="font-mono text-[11px] tracking-[0.12em] text-[#7c8794] uppercase">{label}</p>
                <p className="mt-0.5 font-mono text-[11px] font-semibold tabular-nums" style={{ color: tone as string }}>
                  {value === null || value === undefined ? "—" : fmtPrice(Number(value), digits)}
                </p>
              </div>
            ))}
          </div>
        ) : (
          <p className="relative mt-2 rounded-lg border border-[#ff9f43]/25 bg-[#ff9f43]/[0.06] px-2.5 py-2 font-mono text-[11px] leading-relaxed text-[#e8c79a]">
            {final.no_setup_reason ?? "No valid setup."}
          </p>
        )}
      </div>

      {/* ── the six agents ─────────────────────────────────────────── */}
      <Divider />
      <div className="grid grid-cols-2 gap-2 px-3 py-2.5 sm:grid-cols-3">
        {agents.map((agent) => (
          <AgentCard key={agent.agent} agent={agent} />
        ))}
      </div>

      {/* ── consensus ──────────────────────────────────────────────── */}
      <Divider />
      <Consensus strategies={strategies} noData={noData} notApplicable={notApplicable} final={final} />

      {/* ── facts on the tape ──────────────────────────────────────── */}
      {fundamental.evidence.length || news.events.length ? (
        <>
          <Divider />
          <div className="px-3 py-2.5">
            <p className="font-mono text-[11px] tracking-[0.14em] text-[#8d99a6] uppercase">Facts on the tape</p>
            <ul className="mt-1.5 space-y-1">
              {fundamental.evidence.slice(0, 3).map((line) => (
                <li key={line} className="flex gap-1.5 font-mono text-[11px] leading-relaxed text-[#9aa6b5]">
                  <span className="text-[#667484]">·</span>
                  {line}
                </li>
              ))}
              {news.events.slice(0, 3).map((event) => (
                <li
                  key={`${event.title}-${event.in_minutes}`}
                  className="flex gap-1.5 rounded-md border-l-2 border-[#ff9f43]/50 bg-white/[0.02] px-2 py-1 font-mono text-[11px] leading-relaxed text-[#e8c79a]"
                >
                  {event.title} ({event.country}) in {event.in_minutes}m
                </li>
              ))}
            </ul>
          </div>
        </>
      ) : null}

      {/* ── the risk gate ──────────────────────────────────────────── */}
      <Divider />
      <div className="px-3 py-2.5">
        <div className="flex items-center gap-2">
          <span className="font-mono text-[11px] tracking-[0.14em] text-[#8d99a6] uppercase">Risk gate</span>
          <span
            className="rounded-full px-2 py-[1px] font-mono text-[11px] tracking-[0.1em] uppercase"
            style={{
              color: risk.status === "APPROVED" ? JADE : risk.status === "REJECTED" ? CORAL : risk.status === "CONDITIONAL" ? AMBER : "#9aa6b5",
              background: risk.status === "APPROVED" ? "rgba(14,203,129,0.10)" : risk.status === "REJECTED" ? "rgba(246,70,93,0.10)" : risk.status === "CONDITIONAL" ? "rgba(255,159,67,0.10)" : "rgba(255,255,255,0.05)",
            }}
          >
            {tidy(risk.status)}
          </span>
          {risk.rr_tp1 !== null ? (
            <span className="ml-auto font-mono text-[11px] tabular-nums text-[#9aa6b5]">
              R:R {risk.rr_tp1}/{risk.rr_tp2 ?? "—"}/{risk.rr_tp3 ?? "—"}/{risk.rr_tp4 ?? "—"}/{risk.rr_tp5 ?? "—"}
            </span>
          ) : null}
        </div>
        {risk.rejection_reasons.length || risk.warnings.length ? (
          <ul className="mt-1.5 space-y-1">
            {risk.rejection_reasons.slice(0, 3).map((line) => (
              <li key={line} className="flex gap-1.5 rounded-md border-l-2 border-[#f6465d]/60 bg-[#f6465d]/[0.04] px-2 py-1 font-mono text-[11px] leading-relaxed text-[#d5dbd1]">
                {line}
              </li>
            ))}
            {risk.warnings.slice(0, 3).map((line) => (
              <li key={line} className="flex gap-1.5 rounded-md border-l-2 border-[#ff9f43]/60 bg-[#ff9f43]/[0.04] px-2 py-1 font-mono text-[11px] leading-relaxed text-[#d5dbd1]">
                {line}
              </li>
            ))}
          </ul>
        ) : null}
      </div>

      {/* ── the fine print, only when it matters ───────────────────── */}
      {final.missing_agents.length || final.models_used.length ? (
        <div className="px-3 pt-1">
          {final.missing_agents.length ? (
            <p className="font-mono text-[11px] leading-relaxed text-[#e8c79a]">
              missing reports: {tidy(final.missing_agents.join(", "))}
            </p>
          ) : null}
          {final.models_used.length ? (
            <p className="mt-0.5 font-mono text-[11px] text-[#667484]">models: {final.models_used.join(", ")}</p>
          ) : null}
        </div>
      ) : null}

      <div className="mt-2 border-t border-white/[0.06] px-3 pt-2">
        <p className="font-mono text-[11px] leading-relaxed text-[#667484]">
          {buy ? <CheckCircle2 className="mr-1 inline h-2.5 w-2.5" style={{ color: JADE }} /> : null}
          Six independent reads; the final agent prices the trade only when the risk gate allows it. Analysis, not advice.
        </p>
      </div>
    </div>
  );
}
