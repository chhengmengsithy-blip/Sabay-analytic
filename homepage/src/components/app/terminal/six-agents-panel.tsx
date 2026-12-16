"use client";

import { AlertTriangle, Brain, CheckCircle2, CircleDashed, Newspaper, Scale, TrendingUp, Wallet } from "lucide-react";
import { cn } from "@/lib/utils";
import { fmtPrice } from "@/lib/market";
import type { SixAgentOutcome, StrategyRowReport } from "@/lib/analysis-types";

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
    .replace(/NOT_APPLICABLE/g, "not applicable")
    .replace(/INSUFFICIENT_DATA/g, "insufficient data")
    .replace(/NO_SETUP/g, "no setup")
    .replace(/_/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

const STATUS_TONE: Record<string, string> = {
  CONFIRMED: "text-[#0ecb81] border-[#0ecb81]/35",
  DETECTED: "text-[#e3af35] border-[#e3af35]/35",
  DEVELOPING: "text-[#e3af35] border-[#e3af35]/30",
  INVALIDATED: "text-[#f6465d] border-[#f6465d]/35",
  NO_SETUP: "text-[#a1a1aa] border-[#fafafa]/15",
  NOT_APPLICABLE: "text-[#a1a1aa] border-[#fafafa]/10",
  INSUFFICIENT_DATA: "text-[#eec163] border-[#eec163]/30",
};

function AgentRow({ agent }: { agent: SixAgentOutcome["technical"]["agent"] }) {
  const Icon = AGENT_ICON[agent.agent as keyof typeof AGENT_ICON] ?? CircleDashed;
  const ok = agent.status === "ok";
  return (
    <div className="flex items-start gap-2 border-b border-[#fafafa]/[0.06] px-3 py-1.5 last:border-b-0">
      <Icon className={cn("mt-[2px] h-3 w-3 shrink-0", ok ? "text-[#0ecb81]" : "text-[#f6465d]")} />
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-1.5">
          <span className="font-mono text-[12px] tracking-[0.08em] text-[#c2c9d2] uppercase">{agent.name}</span>
          <span
            className={cn(
              "rounded border px-1 font-mono text-[12px] tracking-[0.08em] uppercase",
              ok ? "border-[#0ecb81]/35 text-[#0ecb81]" : "border-[#f6465d]/35 text-[#f6465d]",
            )}
          >
            {agent.status}
          </span>
          {agent.direction !== "NEUTRAL" ? (
            <span
              className={cn(
                "font-mono text-[12px] uppercase",
                agent.direction === "BULLISH" ? "text-[#0ecb81]" : "text-[#f6465d]",
              )}
            >
              {agent.direction}
            </span>
          ) : null}
          {agent.confidence > 0 ? (
            <span className="font-mono text-[11px] text-[#a1a1aa]">{Math.round(agent.confidence * 100)}%</span>
          ) : null}
          <span className="ml-auto font-mono text-[11px] text-[#a1a1aa]">{Math.round(agent.elapsed_ms)}ms</span>
        </div>
        <p className="mt-0.5 font-mono text-[11px] leading-relaxed text-[#5C6055]">{tidy(agent.summary)}</p>
        {agent.error ? <p className="font-mono text-[11px] text-[#f6465d]">{agent.error}</p> : null}
        {agent.missing.length ? (
          <details className="mt-0.5">
            <summary className="cursor-pointer font-mono text-[11px] text-[#eec163] hover:text-[#f2c14e]">
              missing {agent.missing.length} item{agent.missing.length === 1 ? "" : "s"}
            </summary>
            <ul className="mt-0.5 space-y-[2px]">
              {agent.missing.map((item) => (
                <li key={item} className="font-mono text-[11px] leading-relaxed text-[#8d8a6f]">
                  · {tidy(item)}
                </li>
              ))}
            </ul>
          </details>
        ) : null}
      </div>
    </div>
  );
}

function StrategyLine({ row }: { row: StrategyRowReport }) {
  const tone = STATUS_TONE[row.status] ?? STATUS_TONE.NO_SETUP;
  const active = row.status === "CONFIRMED" || row.status === "DETECTED";
  return (
    <li className="flex items-start gap-1.5 py-[2px]">
      <span
        className={cn(
          "w-[86px] shrink-0 truncate font-mono text-[11px]",
          active ? "text-[#c2c9d2]" : "text-[#a1a1aa]",
        )}
        title={row.name}
      >
        {row.name}
      </span>
      <span className={cn("w-[74px] shrink-0 rounded border px-1 text-center font-mono text-[12px] uppercase", tone)}>
        {row.status.replace("_", " ")}
      </span>
      <span
        className={cn(
          "w-[42px] shrink-0 font-mono text-[12px] uppercase",
          row.direction === "BULLISH" ? "text-[#0ecb81]" : row.direction === "BEARISH" ? "text-[#f6465d]" : "text-[#a1a1aa]",
        )}
      >
        {row.direction === "NEUTRAL" ? "—" : row.direction.slice(0, 4)}
      </span>
      <span className="min-w-0 flex-1 font-mono text-[11px] leading-relaxed text-[#a1a1aa]">
        {(row.evidence[0] ?? row.note ?? row.confirmation_conditions).slice(0, 92)}
      </span>
    </li>
  );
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
        <div className="flex items-center gap-2">
          <p className="font-mono text-[12px] text-[#a1a1aa]">
            {busy ? "Running the six agents…" : (error ?? "This tab runs the six agents on the current chart.")}
          </p>
          {!busy && onRetry ? (
            <button
              type="button"
              onClick={onRetry}
              className="inline-flex min-h-6 items-center rounded border border-[#fafafa]/[0.14] px-2 py-[1px] font-mono text-[11px] text-[#f2c14e] hover:bg-[#fafafa]/[0.05]"
            >
              Run again
            </button>
          ) : null}
        </div>
        <p className="mt-1.5 font-mono text-[11px] leading-relaxed text-[#a1a1aa]">
          Technical · Fundamental · Sentiment · News · Risk · Final decision. Each agent reports what it could and could
          not see; a missing report is never filled in with a guess.
        </p>
      </div>
    );
  }
  const { technical, fundamental, sentiment, news, risk, final } = data;
  // Three buckets, because a wall of "insufficient data" tells a trader nothing:
  // the reads that had an opinion, the ones that could not compute, and the ones
  // that do not apply to this instrument.
  const notApplicable = technical.strategies.filter((row) => row.status === "NOT_APPLICABLE");
  const noData = technical.strategies.filter((row) => row.status === "INSUFFICIENT_DATA");
  const strategies = technical.strategies.filter(
    (row) => row.status !== "NOT_APPLICABLE" && !noData.includes(row),
  );
  const bullish = strategies.filter((row) => row.direction === "BULLISH").length;
  const bearish = strategies.filter((row) => row.direction === "BEARISH").length;
  const priced = final.decision !== "NO_SETUP";

  return (
    <div className="divide-y divide-[#fafafa]/[0.08]">
      <div className="flex flex-wrap items-center gap-1.5 border-b border-[#fafafa]/[0.10] px-3 py-1.5">
        <span className="font-mono text-[11px] tracking-[0.12em] text-[#a1a1aa] uppercase">Six agents</span>
        <span
          className={cn(
            "rounded border px-1.5 font-mono text-[12px] uppercase",
            data.status === "completed"
              ? "border-[#0ecb81]/35 text-[#0ecb81]"
              : data.status === "partial"
                ? "border-[#e3af35]/35 text-[#e3af35]"
                : "border-[#f6465d]/35 text-[#f6465d]",
          )}
        >
          {data.status}
        </span>
        <span className="ml-auto font-mono text-[11px] text-[#a1a1aa]">
          {data.symbol} · {data.timeframe}
        </span>
      </div>

      {[
        technical.agent,
        fundamental.agent,
        sentiment.agent,
        news.agent,
        risk.agent,
        final.agent,
      ].map((agent) => (
        <AgentRow key={agent.agent} agent={agent} />
      ))}

      <div className="px-3 py-2">
        <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
          <p className="font-mono text-[11px] tracking-[0.12em] text-[#a1a1aa] uppercase">Strategies</p>
          <span className="font-mono text-[11px] text-[#5C6055]">{technical.strategies.length} registered</span>
          {strategies.length ? (
            <>
              <span className="font-mono text-[11px] text-[#0ecb81]">{bullish} bullish</span>
              <span className="font-mono text-[11px] text-[#f6465d]">{bearish} bearish</span>
            </>
          ) : null}
          {noData.length ? <span className="font-mono text-[11px] text-[#eec163]">{noData.length} could not compute</span> : null}
          {notApplicable.length ? (
            <span className="font-mono text-[11px] text-[#5C6055]">{notApplicable.length} not applicable</span>
          ) : null}
        </div>

        {strategies.length ? (
          <ul className="mt-1">
            {strategies.map((row) => (
              <StrategyLine key={row.id} row={row} />
            ))}
          </ul>
        ) : (
          <p className="mt-1.5 font-mono text-[11px] leading-relaxed text-[#a1a1aa]">
            No strategy produced a reading on this series, so the decision rests on the indicators and the higher
            timeframe below. Nothing is filled in to look complete.
          </p>
        )}

        {noData.length ? (
          <details className="mt-1.5">
            <summary className="cursor-pointer font-mono text-[11px] text-[#eec163] hover:text-[#f2c14e]">
              {noData.length} strateg{noData.length === 1 ? "y" : "ies"} could not compute on this history
            </summary>
            <ul className="mt-1 space-y-[2px]">
              {noData.map((row) => (
                <li key={row.id} className="flex flex-wrap items-baseline gap-1.5 font-mono text-[11px] text-[#8d8a6f]">
                  <span className="text-[#b3bbaf]">{row.name}</span>
                  <span className="text-[#5C6055]">· {tidy(row.note || row.status)}</span>
                </li>
              ))}
            </ul>
          </details>
        ) : null}

        {notApplicable.length ? (
          <details className="mt-1">
            <summary className="cursor-pointer font-mono text-[11px] text-[#5C6055] hover:text-[#a1a1aa]">
              not applicable: {notApplicable.map((row) => row.name).join(", ")}
            </summary>
          </details>
        ) : null}

        {technical.conflicts.length ? (
          <p className="mt-1 font-mono text-[11px] leading-relaxed text-[#eec163]">{technical.conflicts[0]}</p>
        ) : null}
      </div>

      <div className="grid gap-x-3 gap-y-1 px-3 py-2 sm:grid-cols-2">
        {[
          ["Trend", technical.trend],
          ["Momentum", technical.momentum],
          ["Volatility", technical.volatility],
          ["HTF / LTF", `${technical.higher_timeframe_bias.toLowerCase()} / ${technical.lower_timeframe_bias.toLowerCase()}`],
          ["Macro regime", fundamental.macro_regime],
          ["News impact", news.impact],
        ].map(([label, value]) => (
          <p key={label} className="flex items-baseline gap-1.5 font-mono text-[11px]">
            <span className="text-[#a1a1aa] uppercase">{label}</span>
            <span className="truncate text-[#c2c9d2]">{value || "—"}</span>
          </p>
        ))}
      </div>

      {fundamental.evidence.length || news.events.length ? (
        <div className="px-3 py-2">
          <p className="font-mono text-[11px] tracking-[0.12em] text-[#a1a1aa] uppercase">Facts on the tape</p>
          <ul className="mt-1 space-y-[2px]">
            {fundamental.evidence.slice(0, 3).map((line) => (
              <li key={line} className="font-mono text-[11px] leading-relaxed text-[#5C6055]">
                · {line}
              </li>
            ))}
            {news.events.slice(0, 3).map((event) => (
              <li key={`${event.title}-${event.in_minutes}`} className="font-mono text-[11px] leading-relaxed text-[#eec163]">
                · {event.title} ({event.country}) in {event.in_minutes}m
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      <div className="px-3 py-2">
        <div className="flex items-center gap-2">
          <span className="font-mono text-[11px] tracking-[0.12em] text-[#a1a1aa] uppercase">Risk validator</span>
          <span
            className={cn(
              "rounded border px-1.5 font-mono text-[12px] uppercase",
              risk.status === "APPROVED"
                ? "border-[#0ecb81]/35 text-[#0ecb81]"
                : risk.status === "CONDITIONAL"
                  ? "border-[#e3af35]/35 text-[#e3af35]"
                  : risk.status === "REJECTED"
                    ? "border-[#f6465d]/35 text-[#f6465d]"
                    : "border-[#fafafa]/15 text-[#a1a1aa]",
            )}
          >
            {risk.status.replace("_", " ")}
          </span>
          {risk.rr_tp1 !== null ? (
            <span className="font-mono text-[11px] text-[#a1a1aa]">
              R:R TP1 {risk.rr_tp1} · TP2 {risk.rr_tp2 ?? "—"}
            </span>
          ) : null}
        </div>
        {risk.rejection_reasons.length ? (
          <ul className="mt-1">
            {risk.rejection_reasons.slice(0, 3).map((line) => (
              <li key={line} className="font-mono text-[11px] text-[#f6465d]">
                · {line}
              </li>
            ))}
          </ul>
        ) : null}
        {risk.warnings.length ? (
          <ul className="mt-1">
            {risk.warnings.slice(0, 3).map((line) => (
              <li key={line} className="font-mono text-[11px] text-[#eec163]">
                · {line}
              </li>
            ))}
          </ul>
        ) : null}
      </div>

      <div
        className={cn(
          "px-3 py-2.5",
          priced
            ? final.decision.startsWith("BUY")
              ? "bg-[#0ecb81]/[0.06]"
              : "bg-[#f6465d]/[0.06]"
            : "bg-[#fafafa]/[0.03]",
        )}
      >
        <div className="flex items-center justify-between">
          <span className="flex items-center gap-1.5 font-mono text-[11px] tracking-[0.12em] text-[#a1a1aa] uppercase">
            {priced ? <CheckCircle2 className="h-3 w-3 text-[#0ecb81]" /> : <CircleDashed className="h-3 w-3 text-[#a1a1aa]" />}
            Final decision
          </span>
          <span className="font-mono text-[11px] text-[#a1a1aa]">
            {final.confidence > 0 ? `${Math.round(final.confidence * 100)}% · ` : ""}
            {final.setup_type || "—"}
          </span>
        </div>
        <p
          className={cn(
            "mt-1 font-display text-[21px] leading-none font-extrabold tracking-[-0.02em]",
            final.decision.startsWith("BUY") ? "text-[#0ecb81]" : final.decision.startsWith("SELL") ? "text-[#f6465d]" : "text-[#c2c9d2]",
          )}
        >
          {final.decision.replace("_", " ")}
        </p>
        {priced ? (
          <div className="mt-2 grid grid-cols-4 gap-1">
            {[
              ["Entry", final.entry],
              ["SL", final.stop],
              ["TP1", final.tp1],
              ["TP2", final.tp2],
            ].map(([label, value]) => (
              <div key={String(label)} className="rounded border border-[#fafafa]/[0.10] bg-white/60 px-1.5 py-1">
                <p className="font-mono text-[11px] tracking-[0.1em] text-[#a1a1aa] uppercase">{label}</p>
                <p className="font-mono text-[11px] tabular-nums text-[#c2c9d2]">
                  {value === null || value === undefined ? "—" : fmtPrice(Number(value), digits)}
                </p>
              </div>
            ))}
          </div>
        ) : (
          <p className="mt-1 font-mono text-[11px] leading-relaxed text-[#5C6055]">{final.no_setup_reason ?? "No valid setup."}</p>
        )}
        {final.supporting_strategies.length ? (
          <p className="mt-1 font-mono text-[11px] text-[#0ecb81]">
            with: {final.supporting_strategies.slice(0, 4).join(", ")}
          </p>
        ) : null}
        {final.conflicting_strategies.length ? (
          <p className="font-mono text-[11px] text-[#f6465d]">
            against: {final.conflicting_strategies.slice(0, 4).join(", ")}
          </p>
        ) : null}
        {final.missing_agents.length ? (
          <p className="font-mono text-[11px] text-[#eec163]">missing reports: {tidy(final.missing_agents.join(", "))}</p>
        ) : null}
        {final.models_used.length ? (
          <p className="mt-1 font-mono text-[11px] text-[#a1a1aa]">model: {final.models_used.join(", ")}</p>
        ) : null}
      </div>
    </div>
  );
}
