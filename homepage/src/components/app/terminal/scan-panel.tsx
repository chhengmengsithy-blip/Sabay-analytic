"use client";

/**
 * The scan, made visible where the trader is already looking.
 *
 * A calm, three-stage instrument readout on the chart while the desk reads.
 * Every value comes from the page's real phase and clock: no invented progress.
 * The stage that is running is named, the finished stages are checked, and the
 * remaining stages stay quiet until they actually start.
 */

import { useEffect, useState } from "react";
import { Check, Radio } from "lucide-react";

import { cn } from "@/lib/utils";

export type ScanStage = "reading" | "scanning" | "writing";

const STEPS: { key: ScanStage; label: string; note: string }[] = [
  { key: "reading", label: "Reading the market", note: "structure, zones, 18 engines" },
  { key: "scanning", label: "Six desks review", note: "technical · macro · news · risk" },
  { key: "writing", label: "Writing the read", note: "one verdict, with its levels" },
];

function seconds(ms: number): string {
  return (ms / 1000).toFixed(1);
}

export function ScanPanel({
  stage,
  startedAt,
  symbol,
  timeframe,
  className,
}: {
  stage: ScanStage;
  /** When the scan was requested; the clock is `now - startedAt`. */
  startedAt: number | null;
  symbol: string;
  timeframe: string;
  className?: string;
}) {
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (!startedAt) return;
    const id = window.setInterval(() => setNow(Date.now()), 100);
    return () => window.clearInterval(id);
  }, [startedAt]);

  const elapsed = startedAt ? Math.max(0, now - startedAt) : 0;
  const activeIndex = Math.max(0, STEPS.findIndex((step) => step.key === stage));

  return (
    <div
      className={cn(
        "pointer-events-none w-[16.5rem] overflow-hidden rounded-2xl border border-[#f0b90b]/25 bg-[#111720]/[0.96] shadow-[0_24px_60px_-30px_rgba(0,0,0,0.9)] backdrop-blur-md",
        className,
      )}
    >
      {/* Announced once per stage, never once per tick. */}
      <span role="status" className="sr-only">
        Scanning {symbol} {timeframe} — {STEPS[activeIndex]?.label ?? "working"}
      </span>

      <div className="px-3.5 pt-3 pb-3">
        <div className="flex items-center gap-2">
          <span className="relative grid h-7 w-7 place-items-center rounded-lg bg-[#f0b90b]/[0.12] text-[#f0b90b]">
            <Radio className="h-3.5 w-3.5" aria-hidden />
            <span className="absolute -right-0.5 -top-0.5 h-1.5 w-1.5 animate-pulse rounded-full bg-[#f0b90b]" />
          </span>
          <div className="min-w-0 flex-1">
            <p className="font-mono text-[11px] tracking-[0.16em] text-[#f0b90b] uppercase">Analysis in progress</p>
            <p className="mt-0.5 truncate font-mono text-[11px] text-[#8d99a6]">
              {symbol} · {timeframe}
            </p>
          </div>
          <span
            className="rounded-lg border border-white/[0.1] bg-white/[0.03] px-2 py-1 font-mono text-[12px] tabular-nums text-[#d5dbd1]"
            title="Elapsed scan time"
            aria-hidden
          >
            {seconds(elapsed)}s
          </span>
        </div>

        <div className="relative mt-3.5 space-y-2.5">
          <span aria-hidden className="absolute bottom-4 left-[9px] top-4 w-px bg-white/[0.08]" />
          {STEPS.map((step, index) => {
            const done = index < activeIndex;
            const running = index === activeIndex;
            return (
              <div key={step.key} className="relative flex items-start gap-2.5">
                <span
                  aria-hidden
                  className={cn(
                    "relative z-10 mt-0.5 grid h-[19px] w-[19px] shrink-0 place-items-center rounded-full border",
                    done
                      ? "border-[#0ecb81]/45 bg-[#0ecb81]/15 text-[#25dca0]"
                      : running
                        ? "border-[#f0b90b]/55 bg-[#f0b90b]/15 text-[#fbd34d]"
                        : "border-white/[0.12] bg-[#141a26] text-[#6f7a8d]",
                  )}
                >
                  {done ? (
                    <Check className="h-2.5 w-2.5" strokeWidth={3} />
                  ) : (
                    <span className={cn("h-1.5 w-1.5 rounded-full", running ? "animate-pulse bg-[#fbd34d]" : "bg-white/25")} />
                  )}
                </span>
                <div className="min-w-0 flex-1">
                  <p
                    className={cn(
                      "text-[12px] font-medium leading-tight",
                      done ? "text-[#a9b4bd]" : running ? "text-[#f2f5f9]" : "text-[#7c8794]",
                    )}
                  >
                    {step.label}
                  </p>
                  <p className="mt-0.5 font-mono text-[11px] leading-snug text-[#6f7a8d]">{step.note}</p>
                </div>
                {running ? (
                  <span className="mt-0.5 shrink-0 rounded-full bg-[#f0b90b]/10 px-1.5 py-[1px] font-mono text-[11px] tracking-[0.1em] text-[#fbd34d] uppercase">
                    now
                  </span>
                ) : null}
              </div>
            );
          })}
        </div>
      </div>

      <p className="border-t border-white/[0.07] bg-white/[0.015] px-3.5 py-2 font-mono text-[11px] leading-relaxed text-[#7c8794]">
        The signal is published when every stage finishes.
      </p>
    </div>
  );
}
