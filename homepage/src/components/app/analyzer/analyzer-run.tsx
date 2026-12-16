"use client";

import { Check, CircleDashed, Loader2, ScanLine } from "lucide-react";
import { cn } from "@/lib/utils";

export type RunStep = { key: string; label: string };
export type DoneStep = { key: string; label: string; at: number; detail: Record<string, unknown> };

/**
 * The read, while it runs.
 *
 * Every row here is a step the backend actually reported — the animation decorates
 * real progress, it does not stand in for it. A step that has not been reported yet
 * stays grey, so the page never claims work that is not happening.
 */
export function AnalyzerRun({
  steps,
  done,
  stage,
  stageLabel,
  elapsedMs,
  thumbnail,
}: {
  steps: RunStep[];
  done: DoneStep[];
  stage: string;
  stageLabel: string;
  elapsedMs: number;
  thumbnail?: string | null;
}) {
  const finished = new Set(done.map((step) => step.key));
  // The step being worked on is the first one that has not been reported yet: a
  // stage that just finished is still the "current" stage in the job payload.
  const pendingIndex = steps.findIndex((step) => !finished.has(step.key));
  const currentIndex = pendingIndex === -1 ? Math.max(0, steps.length - 1) : pendingIndex;
  const completed = steps.filter((step) => finished.has(step.key)).length;
  const progress = steps.length ? Math.min(1, completed / steps.length) : 0;
  const seconds = Math.floor(elapsedMs / 1000);

  return (
    <div className="overflow-hidden rounded-xl border border-[#fafafa]/[0.10] bg-[#151a22]">
      <div className="relative flex items-stretch gap-3 border-b border-[#fafafa]/[0.08] p-3">
        {thumbnail ? (
          <div className="relative h-[74px] w-[112px] shrink-0 overflow-hidden rounded-lg border border-[#fafafa]/[0.12]">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={thumbnail} alt="The screenshot being read" className="h-full w-full object-cover opacity-80" />
            <span className="ax-scanline" />
            <span className="absolute inset-0 ring-1 ring-inset ring-[#2fbc92]/20" />
          </div>
        ) : null}

        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span className="relative flex h-2 w-2">
              <span className="absolute inline-flex h-full w-full rounded-full bg-[#2fbc92]/60" style={{ animation: "pulse-ring 1.8s cubic-bezier(0.4,0,0.6,1) infinite" }} />
              <span className="relative inline-flex h-2 w-2 rounded-full bg-[#2fbc92]" />
            </span>
            <p className="truncate font-mono text-[12px] tracking-[0.12em] text-[#2fbc92] uppercase">
              {stageLabel || "Analysing"}
            </p>
            <span className="ml-auto font-mono text-[12px] text-[#71717a]">
              {String(Math.floor(seconds / 60)).padStart(2, "0")}:{String(seconds % 60).padStart(2, "0")}
            </span>
          </div>

          <div className="mt-1 flex items-baseline gap-2">
            <p className="font-mono text-[12px] text-[#5C6055]">
              step {Math.min(currentIndex + 1, steps.length)} of {steps.length}
            </p>
            <p className="font-mono text-[12px] text-[#5C6055]">·</p>
            <p className="font-mono text-[12px] text-[#5C6055]">
              {done.length} reported
            </p>
          </div>

          <div className="mt-2 h-[3px] w-full overflow-hidden rounded-full bg-[#fafafa]/[0.08]">
            <div
              className="h-full rounded-full bg-gradient-to-r from-[#1f8f6f] to-[#2fbc92] transition-[width] duration-700 ease-out"
              style={{ width: `${Math.max(6, progress * 100)}%` }}
            />
          </div>
          <p className="mt-1.5 font-mono text-[12px] leading-relaxed text-[#5C6055]">
            A full read transcribes the candles, runs six agents and checks the higher timeframe. It can take a
            minute — nothing here times out.
          </p>
        </div>
      </div>

      <ul className="divide-y divide-[#fafafa]/[0.06]">
        {steps.map((step, index) => {
          const isDone = finished.has(step.key);
          const isCurrent = !isDone && step.key === stage;
          const isFuture = !isDone && !isCurrent;
          const detail = done.find((row) => row.key === step.key)?.detail ?? {};
          return (
            <li
              key={step.key}
              className={cn(
                "flex items-center gap-2.5 px-3 py-2",
                isCurrent && "bg-[#2fbc92]/[0.05]",
                isDone && "ax-step-done",
              )}
            >
              <span
                className={cn(
                  "grid h-5 w-5 shrink-0 place-items-center rounded-full border",
                  isDone
                    ? "border-[#2fbc92]/45 bg-[#2fbc92]/12 text-[#2fbc92]"
                    : isCurrent
                      ? "border-[#f2c14e]/40 text-[#f2c14e]"
                      : "border-[#fafafa]/12 text-[#3f4540]",
                )}
              >
                {isDone ? (
                  <Check className="h-3 w-3" />
                ) : isCurrent ? (
                  <Loader2 className="h-3 w-3 animate-spin" />
                ) : (
                  <CircleDashed className="h-3 w-3" />
                )}
              </span>

              <span
                className={cn(
                  "min-w-0 flex-1 truncate text-[14px]",
                  isDone ? "text-[#b3bbaf]" : isCurrent ? "text-[#f2c14e]" : "text-[#5C6055]",
                )}
              >
                {step.label}
              </span>

              {step.key === "candles" && typeof detail.count === "number" ? (
                <span className="font-mono text-[12px] text-[#2fbc92]">{detail.count} candles</span>
              ) : null}
              {step.key === "vision" && detail.cached === true ? (
                <span className="font-mono text-[12px] text-[#71717a]">cached</span>
              ) : null}
              {step.key === "agents" && typeof detail.source === "string" ? (
                <span className="font-mono text-[12px] text-[#71717a]">{String(detail.source)}</span>
              ) : null}
              {step.key === "verdict" && typeof detail.decision === "string" ? (
                <span className="font-mono text-[12px] text-[#2fbc92]">{String(detail.decision).replace("_", " ")}</span>
              ) : null}

              {isCurrent ? (
                <ScanLine className="h-3 w-3 shrink-0 text-[#f2c14e]/70 ax-breathe" />
              ) : null}
              <span className="w-4 shrink-0 text-right font-mono text-[11px] text-[#3f4540]">{index + 1}</span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
