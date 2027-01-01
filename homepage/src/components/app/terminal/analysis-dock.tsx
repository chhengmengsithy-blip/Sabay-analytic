"use client";

/**
 * SABAY ANALYTICS — analysis dock.
 *
 * The working card under the chart: the plan bar and the scan controls. The
 * reason itself lives in the rail on the right, so the dock stays controls only.
 */

import { useState } from "react";
import { ChevronDown, ChevronUp, Loader2, Sparkles, Zap } from "lucide-react";
import styles from "@/components/app/terminal/analysis-dock.module.css";
import { cn } from "@/lib/utils";
import { fmtPrice } from "@/lib/market";
import type { EconEvent, Reasoning } from "@/lib/analysis-types";

export type ScanState = {
  playbook: string;
  risk: string;
  mode: string;
  target: string;
};

export type ScanRow = {
  id: string;
  symbol: string;
  timeframe: string;
  direction: string;
  confidence: number;
  at: number;
};

function until(ts: number, now: number) {
  const diff = ts - now;
  if (diff <= 0) return "released";
  const minutes = Math.round(diff / 60_000);
  if (minutes < 60) return `in ${minutes}m`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `in ${hours}h ${minutes % 60}m`;
  return `in ${Math.floor(hours / 24)}d ${hours % 24}h`;
}

/** The dock's one primary action: gold ramp, lit top edge, clear idle / busy / limit states. */
function AnalyzeButton({
  busy,
  blocked,
  onClick,
  wide = false,
}: {
  busy: boolean;
  blocked: boolean;
  onClick: () => void;
  wide?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={busy || blocked}
      aria-busy={busy}
      data-busy={busy ? "true" : undefined}
      title={
        blocked ? "Daily signal limit reached on your plan" : busy ? "Reading the chart…" : "Read this chart"
      }
      className={cn(styles.analyze, wide && styles.wide)}
    >
      {busy ? (
        <Loader2 aria-hidden className={cn(styles.spinner, "h-3.5 w-3.5")} />
      ) : (
        <Zap aria-hidden className="h-3.5 w-3.5" fill="currentColor" strokeWidth={1.75} />
      )}
      {busy ? "Scanning" : blocked ? "Limit" : "Analyze"}
          </button>
  );
}

export function AnalysisDock({
  symbol,
  timeframe,
  digits,
  onAnalyze,
  onBestSetup,
  quotaLeft,
  busy,
  reasoning,
  error,
  lastScan,
  events,
  now,
  open,
  onOpen,
  plan,
  readNote,
  freshNote,
  modelVerdict,
}: {
  symbol: string;
  timeframe: string;
  digits: number;
  onAnalyze: () => void;
  onBestSetup: () => void;
  /** Signals left on the plan today; 0 disables both scan buttons before the
   *  request is sent, so the limit is visible rather than a failed click.
   *  `null` means "not known yet" (or unlimited). */
  quotaLeft?: number | null;
  busy: boolean;
  reasoning: Reasoning | null;
  error: string | null;
  lastScan: { at: number; ms: number } | null;
  events: EconEvent[];
  now: number;
  open: boolean;
  onOpen: (next: boolean) => void;
  plan: {
    direction: string;
    entry: number;
    stop: number;
    tp1: number;
    tp2: number;
    tp3?: number | null;
    rr: number;
    confidence: number;
    order_type?: "MARKET" | "LIMIT" | "NONE";
    /** Last traded price: lets a resting limit say how far the fill still is. */
    spot?: number | null;
  } | null;
  readNote?: string | null;
  /** Honest freshness line: fresh answer time, or the same-candle note. */
  freshNote?: string | null;
  /** The models' own five-way answer, shown beside the desk card. */
  modelVerdict?: { label: string; tone: "buy" | "sell" | "none"; note: string | null } | null;
}) {
  // the ticket opens on demand: it sits over the plan bar, not over the chart
  // A plan at zero cannot start a scan at all: the button says why.
  const blocked = quotaLeft === 0;

  const ready = Boolean(reasoning);
  const decision = reasoning?.decision ?? null;
  const nextEvent = now
    ? events.filter((event) => event.ts > now).sort((a, b) => a.ts - b.ts)[0]
    : undefined;

  return (
    <section className="shrink-0 border-t border-[#f2f5f9]/[0.10] bg-[#141a26]">
      {/* controls only: the read itself (plan, gate, levels) lives in the rail */}
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5 px-3 py-2">
        <span className="flex items-center gap-1.5 font-mono text-[12px] tracking-[0.1em] text-[#8d99a6] uppercase">
          <Sparkles className="h-3 w-3 text-[#f0b90b]" />
          {symbol} · {timeframe}
        </span>

        {/* The models' answer, always visible — including when it disagrees with the
            card, and including NO SETUP, which has no levels to print. */}
        {modelVerdict ? (
          <span
            className={cn(
              "ml-auto shrink-0 rounded border px-1.5 py-[2px] font-mono text-[11px] tracking-[0.08em] uppercase",
              modelVerdict.tone === "buy"
                ? "border-[#0ecb81]/30 text-[#0ecb81]"
                : modelVerdict.tone === "sell"
                  ? "border-[#f6465d]/30 text-[#f6465d]"
                  : "border-[#f2f5f9]/[0.14] text-[#9aa6b5]",
            )}
            title={modelVerdict.note ?? "what the models answered on this scan"}
          >
            models · {modelVerdict.label}
          </span>
        ) : null}

        <div className={cn(styles.actions, modelVerdict ? "shrink-0" : "ml-auto shrink-0")}>
          <div className={styles.tools} role="group" aria-label="Chart tools">
            <button
              type="button"
              onClick={onBestSetup}
              disabled={busy || blocked}
              title={blocked ? "Daily signal limit reached on your plan" : "Scan three timeframes and keep the best"}
              className={styles.tool}
            >
              Best setup
                          </button>
          </div>
          <AnalyzeButton busy={busy} blocked={blocked} onClick={onAnalyze} />
        </div>
      </div>

      {/* status line: what the desk is doing, nothing to switch between */}
      <div className="flex items-center gap-2 border-t border-[#f2f5f9]/[0.08] px-3 py-1.5">
        <span className="flex items-center gap-1 rounded border border-[#f2f5f9]/[0.12] px-1 py-[1px] font-mono text-[12px] text-[#8d99a6]">
          <span className="bg-[#f0b90b] px-[3px] text-[#141a26]">Au</span>
          {symbol} · {timeframe}
        </span>
        {error ? (
          <span className="min-w-0 truncate font-mono text-[12px] text-[#f6465d]" title={error}>
            {error}
          </span>
        ) : (
          <span className="min-w-0 truncate font-mono text-[12px] text-[#8d99a6]" title={freshNote ?? undefined}>
            {busy
              ? "Reading the chart…"
              : freshNote
                ? freshNote
                : lastScan
                  ? `Read ${new Date(lastScan.at).toLocaleTimeString()}`
                  : "Press Analyze or Best setup."}
          </span>
        )}
        <span
          className={cn(
            "ml-auto flex items-center gap-1 font-mono text-[12px] tracking-[0.08em] uppercase",
            ready ? "text-[#0ecb81]" : "text-[#f0b90b]",
          )}
        >
          <span className={cn("h-1.5 w-1.5 rounded-full", ready ? "bg-[#0ecb81]" : "bg-[#f0b90b]")} />
          {busy ? "Scanning" : ready ? "Ready" : "Idle"}
        </span>
      </div>

      {/* footer hint */}
      <div className="flex items-center gap-1.5 border-t border-[#f2f5f9]/[0.09] px-2.5 py-1.5">
        <span className="font-mono text-[12px] tracking-[0.08em] text-[#8d99a6] uppercase">Session read</span>
        <span className="font-mono text-[12px] text-[#8d99a6]">
          {nextEvent ? `${nextEvent.country} ${nextEvent.short || nextEvent.title} ${until(nextEvent.ts, now)}` : "no release scheduled"}
        </span>
        <span className="ml-auto font-mono text-[12px] text-[#9aa6b5]">
          {lastScan ? `${lastScan.ms}ms · analysis, not advice` : "analysis, not advice"}
        </span>
      </div>
    </section>
  );
}
