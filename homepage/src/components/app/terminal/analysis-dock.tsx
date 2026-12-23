"use client";

/**
 * SABAY ANALYTICS — analysis dock.
 *
 * The working card under the chart: the plan bar, the scan controls, and the
 * why-this-trade band. The deep reads live in the LLM rail, not here.
 */

import { useState } from "react";
import { ChevronDown, ChevronUp, Loader2, Sparkles, Zap } from "lucide-react";
import { SignalBrief } from "@/components/app/terminal/signal-brief";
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
    tp4?: number | null;
    tp5?: number | null;
    rr: number;
    confidence: number;
    order_type?: "MARKET" | "LIMIT" | "NONE";
    /** Last traded price: lets a resting limit say how far the fill still is. */
    spot?: number | null;
  } | null;
  readNote?: string | null;
  /** The models' own five-way answer, shown beside the desk card. */
  modelVerdict?: { label: string; tone: "buy" | "sell" | "none"; note: string | null } | null;
}) {
  // the ticket opens on demand: it sits over the plan bar, not over the chart
  // A plan at zero cannot start a scan at all: the button says why.
  const blocked = quotaLeft === 0;

  // Why this card exists (or why none does), straight from the engine's gate: the
  // trigger that fired, the higher timeframe that agreed and how far the stop sits.
  // A trader should never have to guess which of those was missing.
  const setup = reasoning?.setup ?? null;
  const why = setup
    ? setup.available
      ? {
          ok: true,
          facts: [
            { label: "trigger", value: setup.trigger ?? "structural" },
            ...(setup.trigger_note ? [{ label: "note", value: setup.trigger_note }] : []),
            ...(setup.htf_trend ? [{ label: "htf", value: setup.htf_trend }] : []),
            ...(setup.stop_atr ? [{ label: "stop", value: `${setup.stop_atr}×ATR` }] : []),
          ],
        }
      : { ok: false, facts: [{ label: "reason", value: setup.reason ?? "no gated setup on this bar" }] }
    : null;

  const ready = Boolean(reasoning);
  const decision = reasoning?.decision ?? null;
  const nextEvent = now
    ? events.filter((event) => event.ts > now).sort((a, b) => a.ts - b.ts)[0]
    : undefined;

  return (
    <section className="shrink-0 border-t border-[#f2f5f9]/[0.10] bg-[#141a26]">
      {/* plan bar: always visible, never covers the chart */}
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5 px-3 py-2">
        {plan ? (
          <>
            <span
              className={cn(
                "flex items-center gap-1.5 rounded-md px-2 py-1 font-mono text-[12px] tracking-[0.1em] uppercase",
                plan.direction === "BUY" ? "bg-[#0ecb81]/12 text-[#0ecb81]" : "bg-[#f6465d]/12 text-[#f6465d]",
              )}
            >
              {plan.direction === "BUY" ? "▲" : "▼"} {plan.direction === "BUY" ? "LONG" : "SHORT"}
              <span className="text-[#8d99a6]">{plan.confidence}%</span>
            </span>
            {/* Market or resting: the entry is a different order depending on it. */}
            <span
              className={cn(
                "shrink-0 rounded border px-1.5 py-[2px] font-mono text-[11px] tracking-[0.08em] uppercase",
                plan.order_type === "LIMIT"
                  ? "border-[#f0b90b]/35 text-[#f0b90b]"
                  : "border-[#f2f5f9]/[0.14] text-[#9aa6b5]",
              )}
              title={
                plan.order_type === "LIMIT"
                  ? "Price has to come to the entry before this fills"
                  : "Taken at the price when the order is placed"
              }
            >
              {plan.order_type === "LIMIT" ? "limit" : "market"}
            </span>
            {plan.order_type === "LIMIT" && typeof plan.spot === "number" && plan.spot > 0 ? (
              <span
                className="shrink-0 font-mono text-[11px] tabular-nums text-[#f0b90b]"
                title={`Last price ${fmtPrice(plan.spot, digits)} — the limit fills when price trades back to the entry`}
              >
                wait {Math.abs(((plan.entry - plan.spot) / plan.spot) * 100).toFixed(2)}%
              </span>
            ) : null}
            {decision?.quality ? (
              <span
                className={cn(
                  "shrink-0 rounded border px-1.5 py-[2px] font-mono text-[10.5px] tracking-[0.06em] uppercase",
                  decision.quality === "high"
                    ? "border-[#0ecb81]/35 text-[#0ecb81]"
                    : decision.quality === "medium"
                      ? "border-[#f0b90b]/35 text-[#f0b90b]"
                      : "border-[#ff9f43]/40 text-[#ff9f43]",
                )}
                title={decision.tier_label ?? undefined}
              >
                {decision.quality === "high" ? "full gate" : decision.quality === "medium" ? "partial gate" : "weak gate"}
              </span>
            ) : null}
            {decision?.grade || typeof decision?.strength === "number" ? (
              <span
                className="shrink-0 rounded border border-[#f2f5f9]/[0.14] px-1.5 py-[2px] font-mono text-[10.5px] text-[#c2c9d2]"
                title={decision?.tier_label ?? undefined}
              >
                {decision?.grade ? `grade ${decision.grade}` : ""}
                {typeof decision?.strength === "number"
                  ? `${decision.grade ? " · " : ""}${Math.round(decision.strength * 100)}/100`
                  : ""}
              </span>
            ) : null}
            {reasoning?.htf?.available ? (
              <span
                className={cn(
                  "shrink-0 rounded border px-1.5 py-[2px] font-mono text-[10.5px] tracking-[0.06em] uppercase",
                  reasoning.htf.agreement === "confirms"
                    ? "border-[#0ecb81]/30 text-[#0ecb81]"
                    : reasoning.htf.agreement === "conflicts"
                      ? "border-[#f6465d]/35 text-[#f6465d]"
                      : "border-[#f2f5f9]/[0.14] text-[#9aa6b5]",
                )}
                title={reasoning.htf.summary ?? undefined}
              >
                {reasoning.htf.timeframe} {reasoning.htf.agreement}
              </span>
            ) : null}
            {decision?.trade_ready === true ? (
              <span className="shrink-0 rounded border border-[#0ecb81]/35 bg-[#0ecb81]/[0.08] px-1.5 py-[2px] font-mono text-[10.5px] tracking-[0.06em] text-[#0ecb81] uppercase">
                trade ready
              </span>
            ) : null}
            <ul className="flex min-w-0 items-center gap-2 overflow-hidden font-mono text-[12px] text-[#8d99a6]">
              {[
                ["entry", plan.entry],
                ["stop", plan.stop],
                ["tp1", plan.tp1],
                ["tp2", plan.tp2],
                ...(plan.tp3 != null ? [["tp3", plan.tp3] as const] : []),
                ...(plan.tp4 != null ? [["tp4", plan.tp4] as const] : []),
                ...(plan.tp5 != null ? [["tp5", plan.tp5] as const] : []),
              ].map(([label, value]) => (
                <li key={String(label)} className="flex shrink-0 items-baseline gap-1">
                  <span className="tracking-[0.1em] text-[#8d99a6] uppercase">{label}</span>
                  <span className="tabular-nums text-[#c2c9d2]">{fmtPrice(Number(value), digits)}</span>
                </li>
              ))}
              <li className="shrink-0 font-mono text-[12px] text-[#8d99a6]">
                R:R 1:{plan.rr}
              </li>
            </ul>
          </>
        ) : readNote ? (
          <span className="flex min-w-0 items-center gap-1.5 font-mono text-[12px] tracking-[0.08em] text-[#f0b90b]">
            <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-[#f0b90b]" />
            <span className="shrink-0 uppercase">no trade</span>
            <span className="truncate text-[#8d99a6] normal-case">{readNote}</span>
          </span>
        ) : (
          <span className="flex items-center gap-1.5 font-mono text-[12px] tracking-[0.1em] text-[#8d99a6] uppercase">
            <Sparkles className="h-3 w-3 text-[#f0b90b]" />
            {symbol} · {timeframe}
          </span>
        )}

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
          <button
            type="button"
            onClick={() => onOpen(!open)}
            aria-label={open ? "Hide the signal brief" : "Show the signal brief"}
            aria-expanded={open}
            title={open ? "Hide the signal brief" : "Signal brief: setup, checks, levels and market read"}
            className={cn(
              "inline-flex h-8 shrink-0 items-center gap-1 rounded-[10px] border px-2 font-mono text-[10.5px] tracking-[0.08em] uppercase transition-colors",
              open
                ? "border-[#f0b90b]/45 bg-[#f0b90b]/[0.08] text-[#f0b90b]"
                : "border-[#f2f5f9]/[0.14] text-[#8d99a6] hover:border-[#f2f5f9]/[0.28] hover:text-[#f2f5f9]",
            )}
          >
            {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronUp className="h-3.5 w-3.5" />}
            {open ? "Hide" : "Brief"}
          </button>
        </div>
      </div>

      {/* The reason band: a tinted edge the eye catches first, then the facts as
          labelled pills — a trader scans TRIGGER / HTF / STOP, not prose. The
          tint follows the card's own side when there is one. */}
      {why ? (
        <div
          className={cn(
            "relative flex items-start gap-2.5 overflow-hidden border-t px-3 py-2",
            why.ok
              ? plan?.direction === "SELL"
                ? "border-[#f6465d]/25 bg-gradient-to-r from-[#f6465d]/[0.09] via-[#f6465d]/[0.03] to-transparent"
                : "border-[#0ecb81]/25 bg-gradient-to-r from-[#0ecb81]/[0.09] via-[#0ecb81]/[0.03] to-transparent"
              : "border-[#f0b90b]/25 bg-gradient-to-r from-[#f0b90b]/[0.09] via-[#f0b90b]/[0.03] to-transparent",
          )}
        >
          <span
            aria-hidden
            className={cn(
              "absolute inset-y-0 left-0 w-[3px]",
              why.ok
                ? plan?.direction === "SELL"
                  ? "bg-[#f6465d]/70"
                  : "bg-[#0ecb81]/70"
                : "bg-[#f0b90b]/70",
            )}
          />
          <span
            className={cn(
              "mt-[2px] shrink-0 rounded px-1.5 py-[2px] font-mono text-[9px] font-semibold tracking-[0.12em] uppercase",
              why.ok
                ? plan?.direction === "SELL"
                  ? "bg-[#f6465d]/[0.16] text-[#ff8ea0]"
                  : "bg-[#0ecb81]/[0.16] text-[#5ce0a8]"
                : "bg-[#f0b90b]/[0.16] text-[#fbd34d]",
            )}
          >
            {why.ok ? "why this trade" : "why no trade"}
          </span>
          <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-3 gap-y-1">
            {why.facts.map((fact) => (
              <span key={fact.label} className="flex min-w-0 items-baseline gap-1.5">
                <span className="shrink-0 font-mono text-[9px] tracking-[0.14em] text-[#7c8794] uppercase">
                  {fact.label}
                </span>
                <span className="min-w-0 truncate font-mono text-[11px] leading-snug text-[#d5dbd1]" title={fact.value}>
                  {fact.value}
                </span>
              </span>
            ))}
          </div>
        </div>
      ) : null}

      <div className={cn("min-h-0", open ? "deck-scroll flex max-h-[42vh] flex-col overflow-y-auto" : "hidden")}>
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
          <span className="font-mono text-[12px] text-[#8d99a6]">
            {busy
              ? "Reading the chart…"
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

      {/* the deterministic read behind the card: setup, checks, levels, market */}
      {reasoning ? <SignalBrief reasoning={reasoning} digits={digits} /> : null}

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
      </div>
    </section>
  );
}
