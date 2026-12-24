"use client";

import { Check, Loader2 } from "lucide-react";
import { cn } from "@/lib/utils";

export type RunStep = { key: string; label: string };
export type DoneStep = { key: string; label: string; at: number; detail: Record<string, unknown> };

const HINTS: Record<string, string> = {
  upload: "Screenshot received and queued for the vision pass.",
  vision: "Reading the price axis, candles and labels from your picture.",
  candles: "Turning the picture into an OHLC series.",
  agents: "Technical, fundamental, sentiment, news and risk desks read the same bars.",
  htf: "The higher timeframe confirms or contradicts the plan.",
  signal: "Building entry, stop and targets, then testing the risk gate.",
  verdict: "Writing the verdict and its evidence to the record.",
};

function clock(ms: number): string {
  const s = Math.max(0, Math.floor(ms / 1000));
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
}

function duration(ms: number): string | null {
  if (!Number.isFinite(ms) || ms <= 0) return null;
  if (ms < 950) return `${Math.round(ms)}ms`;
  return `${(ms / 1000).toFixed(1)}s`;
}

/**
 * The read, while it runs. A calm progress panel instead of a decorative
 * scanner: one clear stage, one real progress bar, and the honest backend steps
 * underneath. Every mark comes from the job payload.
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
  const latest = new Map<string, DoneStep>();
  for (const row of done) latest.set(row.key, row);

  const finished = new Set(done.map((step) => step.key));
  const total = steps.length || 1;
  const pendingIndex = steps.findIndex((step) => !finished.has(step.key));
  const currentIndex = pendingIndex === -1 ? Math.max(0, total - 1) : pendingIndex;
  const currentStep = steps[currentIndex];
  const currentKey = currentStep?.key ?? stage;
  const completed = steps.filter((step) => finished.has(step.key)).length;
  const active = completed < total;
  const pct = Math.round((active ? Math.min(1, (completed + 0.42) / total) : 1) * 100);
  const hint = HINTS[currentKey] ?? "Working through the chart…";

  const atFor = (index: number): number | null => {
    for (let i = index; i >= 0; i--) {
      const at = latest.get(steps[i]?.key)?.at;
      if (typeof at === "number" && at > 0) return at;
    }
    return null;
  };

  const chipFor = (step: RunStep): string | null => {
    const detail = latest.get(step.key)?.detail ?? {};
    if (step.key === "upload" && typeof detail.symbol === "string") {
      return `${detail.symbol}${typeof detail.timeframe === "string" ? ` · ${detail.timeframe}` : ""}`;
    }
    if (step.key === "candles" && typeof detail.count === "number") return `${detail.count} candles`;
    if (step.key === "vision" && detail.cached === true) return "cached";
    if (step.key === "agents" && typeof detail.source === "string") return String(detail.source);
    if (step.key === "verdict" && typeof detail.decision === "string") {
      return String(detail.decision).replace("_", " ");
    }
    return null;
  };

  return (
    <section
      className="rounded-2xl border border-[#f2f5f9]/[0.10] bg-[#121720] p-4 sm:p-5"
      role="status"
      aria-live="polite"
      aria-busy="true"
    >
      <div className="flex items-start gap-3.5">
        {thumbnail ? (
          <div className="h-[72px] w-[104px] shrink-0 overflow-hidden rounded-lg border border-[#f2f5f9]/[0.10] bg-[#0d1117]">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={thumbnail}
              alt="The screenshot being read"
              className="h-full w-full object-cover opacity-90"
            />
          </div>
        ) : null}
        <div className="min-w-0 flex-1">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <p className="font-mono text-[10.5px] tracking-[0.16em] text-[#2fbc92] uppercase">Reading chart</p>
              <h2 className="mt-1 truncate text-[17px] leading-tight font-semibold tracking-[-0.015em] text-[#f2f5f9]">
                {stageLabel || "Analysing"}
              </h2>
            </div>
            <div className="shrink-0 text-right">
              <div className="font-mono text-[18px] leading-none font-semibold tabular-nums text-[#f2f5f9]">
                {clock(elapsedMs)}
              </div>
              <div className="mt-1 font-mono text-[10px] tracking-[0.1em] text-[#7c8794] uppercase">elapsed</div>
            </div>
          </div>
          <p className="mt-2 text-[13px] leading-relaxed text-[#9aa6b5]">{hint}</p>
        </div>
      </div>

      <div className="mt-4">
        <div
          className="h-1.5 overflow-hidden rounded-full bg-[#f2f5f9]/[0.07]"
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={pct}
          aria-label="Chart analysis progress"
        >
          <div
            className="h-full rounded-full bg-[#2fbc92] transition-[width] duration-700 ease-out"
            style={{ width: `${Math.max(4, pct)}%` }}
          />
        </div>
        <div className="mt-2 flex items-center justify-between font-mono text-[11px] text-[#7c8794]">
          <span>
            Step {Math.min(currentIndex + 1, total)} of {total}
          </span>
          <span className="tabular-nums text-[#b3bbaf]">{pct}%</span>
        </div>
      </div>

      <ol className="mt-3 divide-y divide-[#f2f5f9]/[0.06] border-t border-[#f2f5f9]/[0.07]">
        {steps.map((step, index) => {
          const isDone = finished.has(step.key);
          const isCurrent = !isDone && index === currentIndex;
          const doneAt = atFor(index);
          const prevAt = index > 0 ? atFor(index - 1) : null;
          const took =
            isDone && doneAt !== null && prevAt !== null && doneAt > prevAt
              ? duration(doneAt - prevAt)
              : null;
          const chip = isDone ? chipFor(step) : null;

          return (
            <li key={`${step.key}-${index}`} className="flex min-h-[34px] items-center gap-2.5 py-1.5">
              <span className="grid h-4 w-4 shrink-0 place-items-center">
                {isDone ? (
                  <span className="grid h-4 w-4 place-items-center rounded-full bg-[#2fbc92]/[0.14] text-[#2fbc92]">
                    <Check className="h-2.5 w-2.5" strokeWidth={2.8} />
                  </span>
                ) : isCurrent ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-[#2fbc92]" />
                ) : (
                  <span className="h-1.5 w-1.5 rounded-full bg-[#f2f5f9]/[0.16]" />
                )}
              </span>
              <span
                className={cn(
                  "min-w-0 flex-1 truncate text-[13px]",
                  isCurrent ? "font-medium text-[#f2f5f9]" : isDone ? "text-[#b3bbaf]" : "text-[#5f6975]",
                )}
              >
                {step.label}
              </span>
              {chip ? (
                <span className="shrink-0 rounded-full bg-[#2fbc92]/[0.10] px-1.5 py-[1px] font-mono text-[10px] text-[#2fbc92]">
                  {chip}
                </span>
              ) : null}
              <span className="w-9 shrink-0 text-right font-mono text-[10.5px] tabular-nums text-[#5f6975]">
                {isDone ? (took ?? "done") : isCurrent ? "now" : ""}
              </span>
            </li>
          );
        })}
      </ol>

      <p className="mt-2 border-t border-[#f2f5f9]/[0.07] pt-3 text-[11.5px] leading-relaxed text-[#6d7783]">
        Usually 30–90 seconds. The desk waits for every stage it needs.
      </p>
    </section>
  );
}
