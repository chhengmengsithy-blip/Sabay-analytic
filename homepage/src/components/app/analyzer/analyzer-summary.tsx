"use client";

import { AlertTriangle } from "lucide-react";

import { cn } from "@/lib/utils";

type Precision = {
  profile: string;
  label: string;
  trade_ready: boolean;
  reason: string | null;
  grade: string | null;
  score: number | null;
  tier: string | null;
} | null;

export type SummarySignal = {
  direction: "BUY" | "SELL";
  entry: number;
  stop: number;
  tp1: number | null;
  tp2: number | null;
  tp3?: number | null;
  tp4?: number | null;
  tp5?: number | null;
  rr_tp1?: number | null;
  rr_tp2?: number | null;
  rr_tp3?: number | null;
  rr_tp4?: number | null;
  rr_tp5?: number | null;
  trade_ready?: boolean | null;
  order_type?: "MARKET" | "LIMIT" | null;
  tier_label?: string | null;
  grade?: string | null;
  strength_score?: number | null;
  strength?: number | null;
  quality?: string | null;
  reasoning?: string | null;
  gold_precision?: Precision;
  warnings?: string[];
};

function price(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return value >= 1000
    ? value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
    : value.toFixed(5).replace(/0+$/, "").replace(/\.$/, "");
}

function rr(value: number | null | undefined): string {
  return typeof value === "number" && Number.isFinite(value) ? `1:${value}` : "—";
}

/**
 * The Chart Analyzer verdict summary: one clear answer, one compact level
 * strip, and only the warnings that matter. No radial dials, no duplicated
 * ladders, no truncation.
 */
export function AnalyzerSummary({
  signal,
  decision,
  confidence,
  withheld,
  noSetupReason,
}: {
  signal: SummarySignal | null;
  decision?: string | null;
  confidence?: number | null;
  withheld?: string | null;
  noSetupReason?: string | null;
}) {
  const side =
    signal?.direction ??
    (decision === "BUY" ? "BUY" : decision === "SELL" ? "SELL" : null);
  const ready = Boolean(signal && signal.direction && signal.trade_ready !== false);
  const precision = signal?.gold_precision ?? null;
  const isBuy = side === "BUY";
  const isSell = side === "SELL";
  const precisionNote = precision?.reason ?? null;
  const warnings = (signal?.warnings ?? []).filter((line) => line && line !== precisionNote);
  const showWarnings = warnings.slice(0, 3);
  const reason = withheld || noSetupReason || precisionNote || null;
  const score =
    typeof signal?.strength_score === "number"
      ? signal.strength_score
      : typeof signal?.strength === "number"
        ? Math.round(signal.strength * 100)
        : null;

  if (!signal || (!isBuy && !isSell)) {
    return (
      <div className="min-w-0">
        <div className="flex items-start gap-3">
          <span className="mt-0.5 grid h-9 w-9 shrink-0 place-items-center rounded-lg border border-[var(--d3-line)] bg-[var(--d3-surface-2)] text-[var(--d3-text-3)]">
            <AlertTriangle className="h-4 w-4" />
          </span>
          <div className="min-w-0">
            <p className="font-mono text-[10.5px] tracking-[0.14em] text-[var(--d3-text-3)] uppercase">Verdict</p>
            <h2 className="mt-1 text-[20px] leading-tight font-semibold tracking-[-0.02em] text-[var(--d3-text)]">
              No trade-ready setup
            </h2>
            <p className="mt-1 max-w-2xl text-[13px] leading-relaxed break-words text-[var(--d3-text-2)]">
              {reason || "The desk will not force a plan when the evidence is not there."}
            </p>
          </div>
        </div>
      </div>
    );
  }

  const cells: Array<{
    label: string;
    value: number | null | undefined;
    note?: string | null;
    tone: "entry" | "stop" | "target";
  }> = [
    { label: "Entry", value: signal.entry, note: signal.order_type === "LIMIT" ? "limit" : "market", tone: "entry" },
    { label: "Stop", value: signal.stop, note: "risk", tone: "stop" },
    { label: "TP 1", value: signal.tp1, note: rr(signal.rr_tp1), tone: "target" },
    { label: "TP 2", value: signal.tp2, note: rr(signal.rr_tp2), tone: "target" },
    { label: "TP 3", value: signal.tp3, note: rr(signal.rr_tp3), tone: "target" },
    { label: "TP 4", value: signal.tp4, note: rr(signal.rr_tp4), tone: "target" },
    { label: "TP 5", value: signal.tp5, note: rr(signal.rr_tp5), tone: "target" },
  ];

  return (
    <div className="min-w-0 space-y-4">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <span
              className={cn(
                "inline-flex items-center gap-1.5 rounded-md px-2 py-1 font-mono text-[11px] font-semibold tracking-[0.1em] uppercase",
                isBuy
                  ? "bg-[var(--d3-jade-soft)] text-[var(--d3-jade)]"
                  : "bg-[var(--d3-coral-soft)] text-[var(--d3-coral)]",
              )}
            >
              {isBuy ? "▲" : "▼"} {side}
            </span>
            <span
              className={cn(
                "rounded-md border px-2 py-1 font-mono text-[10px] tracking-[0.08em] uppercase",
                ready
                  ? "border-[var(--d3-jade)]/30 text-[var(--d3-jade)]"
                  : "border-[var(--d3-line-2)] text-[var(--d3-text-2)]",
              )}
            >
              {ready ? "Trade-ready" : "Plan only"}
            </span>
            {precision ? (
              <span
                className="rounded-md border border-[var(--d3-line)] px-2 py-1 font-mono text-[10px] tracking-[0.06em] text-[var(--d3-text-2)]"
                title={precision.reason ?? precision.label}
              >
                {precision.label}
              </span>
            ) : null}
          </div>
          <h2 className="mt-2.5 text-[22px] leading-tight font-semibold tracking-[-0.025em] text-[var(--d3-text)]">
            {ready ? `${side} setup is trade-ready` : `${side} plan — waiting for confirmation`}
          </h2>
          <p className="mt-1 max-w-2xl text-[13px] leading-relaxed break-words text-[var(--d3-text-2)]">
            {ready
              ? "Every gate agreed: entry, stop and target ladder are priced and audited."
              : reason || "The structural gate is not fully confirmed on this bar."}
          </p>
        </div>

        <div className="flex shrink-0 items-center gap-4 sm:gap-5">
          {typeof confidence === "number" && confidence > 0 ? (
            <div>
              <p className="font-mono text-[10px] tracking-[0.1em] text-[var(--d3-text-3)] uppercase">Confidence</p>
              <p className="mt-1 font-mono text-[18px] leading-none font-semibold tabular-nums text-[var(--d3-text)]">
                {Math.round(confidence * 100)}%
              </p>
            </div>
          ) : null}
          {signal.grade ? (
            <div>
              <p className="font-mono text-[10px] tracking-[0.1em] text-[var(--d3-text-3)] uppercase">Grade</p>
              <p className="mt-1 font-mono text-[18px] leading-none font-semibold text-[var(--d3-text)]">
                {signal.grade}
              </p>
            </div>
          ) : null}
          {score !== null ? (
            <div>
              <p className="font-mono text-[10px] tracking-[0.1em] text-[var(--d3-text-3)] uppercase">Strength</p>
              <p className="mt-1 font-mono text-[18px] leading-none font-semibold tabular-nums text-[var(--d3-text)]">
                {score}
                <span className="text-[11px] font-normal text-[var(--d3-text-3)]">/100</span>
              </p>
            </div>
          ) : null}
        </div>
      </div>

      <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-[var(--d3-line)] bg-[var(--d3-line)] sm:grid-cols-4 xl:grid-cols-7">
        {cells.map((cell) => (
          <div key={cell.label} className="min-w-0 bg-[var(--d3-surface-2)] px-3 py-2.5">
            <p className="font-mono text-[10px] tracking-[0.1em] text-[var(--d3-text-3)] uppercase">{cell.label}</p>
            <p
              className={cn(
                "mt-1 font-mono text-[14px] font-semibold tabular-nums",
                cell.tone === "stop"
                  ? "text-[var(--d3-coral)]"
                  : cell.tone === "target"
                    ? "text-[var(--d3-jade)]"
                    : "text-[var(--d3-text)]",
              )}
            >
              {price(cell.value)}
            </p>
            {cell.note ? (
              <p className="mt-0.5 font-mono text-[10px] text-[var(--d3-text-3)]">{cell.note}</p>
            ) : null}
          </div>
        ))}
      </div>

      {precisionNote && !ready ? (
        <p className="text-[12px] leading-relaxed break-words text-[var(--d3-text-2)]">{precisionNote}</p>
      ) : null}

      {showWarnings.length > 0 ? (
        <ul className="space-y-1.5 border-t border-[var(--d3-line)] pt-3">
          {showWarnings.map((line) => (
            <li key={line} className="flex gap-2 text-[12px] leading-relaxed break-words text-[var(--d3-text-2)]">
              <span aria-hidden className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-[var(--d3-text-3)]" />
              <span>{line}</span>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
