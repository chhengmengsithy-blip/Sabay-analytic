"use client";

/**
 * The scan, made visible where the trader is already looking.
 *
 * Pressing Analyze used to give nothing but a small header chip: the chart sat
 * still for twenty seconds and the only clue that work was happening lived in the
 * dock. This panel sits on the left of the chart while the desk reads, with a
 * sweeping beam over the price area, the three real stages, and a clock that
 * counts the seconds the scan has actually taken.
 *
 * Nothing here is invented: the stages come from the same phase the page already
 * tracks (engines → six agents → written read), and the clock stops when the scan
 * stops.
 */

import { useEffect, useState } from "react";
import { Radio } from "lucide-react";

import { cn } from "@/lib/utils";

export type ScanStage = "reading" | "scanning" | "writing";

const STEPS: { key: ScanStage; label: string; note: string }[] = [
  { key: "reading", label: "Engines", note: "structure, zones, 18 desks" },
  { key: "scanning", label: "Six agents", note: "technical · macro · news" },
  { key: "writing", label: "Written read", note: "one model call" },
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

  // 100ms is fast enough for a tenth-of-a-second readout and cheap enough to run
  // while three model calls are in flight.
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
        "pointer-events-none w-[15.5rem] overflow-hidden rounded-xl border border-[#e3af35]/35 bg-[#151a22]/[0.92] backdrop-blur-[6px]",
        className,
      )}
    >
      {/* Announced once per stage, not once per tenth of a second: a live region
          around the clock would read out "4.7… 4.8… 4.9" to a screen reader. */}
      <span role="status" className="sr-only">
        Scanning {symbol} {timeframe} — {STEPS[activeIndex]?.label ?? "working"}
      </span>
      <div className="px-3 pt-2.5 pb-2.5">
        <div className="flex items-center gap-1.5">
          <Radio className="h-3 w-3 shrink-0 text-[#e3af35]" />
          <span className="font-mono text-[11px] tracking-[0.16em] text-[#e3af35] uppercase">
            scanning
          </span>
          <span
            className="ml-auto font-mono text-[12px] tabular-nums text-[#fafafa]"
            title="Elapsed scan time"
            aria-hidden
          >
            {seconds(elapsed)}s
          </span>
        </div>

        <p className="mt-0.5 font-mono text-[11px] text-[#a1a1aa]">
          {symbol} · {timeframe}
        </p>

        <ol className="mt-2 space-y-1.5">
          {STEPS.map((step, index) => {
            const done = index < activeIndex;
            const running = index === activeIndex;
            return (
              <li key={step.key} className="flex items-start gap-1.5">
                <span
                  className={cn(
                    "mt-[3px] grid h-3 w-3 shrink-0 place-items-center rounded-[4px] border",
                    done
                      ? "border-[#0ecb81]/50 bg-[#0ecb81]/15 text-[#0ecb81]"
                      : running
                        ? "border-[#e3af35]/60 bg-[#e3af35]/15 text-[#e3af35]"
                        : "border-[#fafafa]/[0.12] text-[#6f7a6c]",
                  )}
                  aria-hidden
                >
                  {done ? (
                    <span className="text-[8px] leading-none">✓</span>
                  ) : running ? (
                    <span className="h-1 w-1 rounded-full bg-[#e3af35]" />
                  ) : (
                    <span className="text-[8px] leading-none">{index + 1}</span>
                  )}
                </span>
                <span className="min-w-0 leading-tight">
                  <span
                    className={cn(
                      "block font-mono text-[11px]",
                      done ? "text-[#a5b1bd]" : running ? "text-[#fafafa]" : "text-[#6f7a6c]",
                    )}
                  >
                    {step.label}
                  </span>
                  <span className="block font-mono text-[10px] text-[#6f7a6c]">{step.note}</span>
                </span>
              </li>
            );
          })}
        </ol>

        <p className="mt-2 border-t border-[#fafafa]/[0.08] pt-1.5 font-mono text-[10px] leading-relaxed text-[#71717a]">
          the signal is published when the scan finishes
        </p>
      </div>
    </div>
  );
}
