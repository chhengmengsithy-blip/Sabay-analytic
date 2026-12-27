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
 * The read, while it runs.
 *
 * One current stage, one ongoing timeline and one honest progress bar. Every
 * mark, timing and chip comes from the job payload — nothing is decorative.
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
  const currentKey = steps[currentIndex]?.key ?? stage;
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
      className="analyzer-run d3-card overflow-hidden p-4 sm:p-5"
      role="status"
      aria-live="polite"
      aria-busy="true"
    >
      <div className="flex items-start gap-3.5">
        {thumbnail ? (
          <div className="analyzer-scan-thumb relative h-[72px] w-[104px] shrink-0 overflow-hidden rounded-xl border border-[var(--d3-line)] bg-[var(--d3-surface-2)]">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={thumbnail} alt="The screenshot being read" className="h-full w-full object-cover opacity-90" />
            <span aria-hidden className="analyzer-scan-line" />
          </div>
        ) : (
          <div className="relative grid h-[72px] w-[104px] shrink-0 place-items-center overflow-hidden rounded-xl border border-[var(--d3-line)] bg-[var(--d3-surface-2)]">
            <Loader2 className="h-5 w-5 animate-spin text-[var(--accent)]" aria-hidden />
          </div>
        )}
        <div className="min-w-0 flex-1">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <p className="flex items-center gap-1.5 font-mono text-[10px] tracking-[0.16em] text-[var(--accent)] uppercase">
                <span className="relative flex h-1.5 w-1.5" aria-hidden>
                  <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-[var(--accent)] opacity-60" />
                  <span className="relative inline-flex h-1.5 w-1.5 rounded-full bg-[var(--accent)]" />
                </span>
                Scanning chart
              </p>
              <h2 className="mt-1.5 truncate text-[17px] leading-tight font-semibold tracking-[-0.015em] text-[var(--d3-text)]">
                {stageLabel || "Reading the chart"}
              </h2>
            </div>
            <div className="shrink-0 text-right">
              <div className="font-mono text-[18px] leading-none font-semibold tabular-nums text-[var(--d3-text)]">
                {clock(elapsedMs)}
              </div>
              <div className="mt-1 font-mono text-[9.5px] tracking-[0.12em] text-[var(--d3-text-3)] uppercase">
                elapsed
              </div>
            </div>
          </div>
          <p className="mt-2 text-[12.5px] leading-relaxed text-[var(--d3-text-2)]">{hint}</p>
        </div>
      </div>

      <div className="mt-4">
        <div
          className="relative h-1.5 overflow-hidden rounded-full bg-[var(--d3-line)]"
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={pct}
          aria-label="Chart analysis progress"
        >
          <div
            className="analyzer-progress-fill relative h-full rounded-full bg-[var(--accent)] transition-[width] duration-700 ease-out"
            style={{ width: `${Math.max(6, pct)}%` }}
          />
        </div>
        <div className="mt-2 flex items-center justify-between font-mono text-[11px] text-[var(--d3-text-3)]">
          <span>
            Stage {Math.min(currentIndex + 1, total)} of {total}
          </span>
          <span className="tabular-nums text-[var(--d3-text-2)]">{pct}%</span>
        </div>
      </div>

      <ol className="analyzer-timeline mt-3.5 border-t border-[var(--d3-line)] pt-3.5">
        {steps.map((step, index) => {
          const isDone = finished.has(step.key);
          const isCurrent = !isDone && index === currentIndex;
          const doneAt = atFor(index);
          const prevAt = index > 0 ? atFor(index - 1) : null;
          const took = isDone && doneAt !== null && prevAt !== null && doneAt > prevAt ? duration(doneAt - prevAt) : null;
          const chip = isDone ? chipFor(step) : null;

          return (
            <li key={`${step.key}-${index}`} data-state={isDone ? "done" : isCurrent ? "active" : "queued"}>
              <span className="analyzer-timeline-mark" aria-hidden>
                {isDone ? (
                  <Check className="h-3 w-3" strokeWidth={2.8} />
                ) : isCurrent ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <span className="font-mono text-[10px]">{index + 1}</span>
                )}
              </span>
              <div className="analyzer-timeline-body">
                <span
                  className={cn(
                    "min-w-0 flex-1 truncate text-[13px]",
                    isCurrent
                      ? "font-medium text-[var(--d3-text)]"
                      : isDone
                        ? "text-[var(--d3-text-2)]"
                        : "text-[var(--d3-text-3)]",
                  )}
                >
                  {step.label}
                </span>
                {chip ? (
                  <span className="shrink-0 rounded-full border border-[color-mix(in_srgb,var(--d3-jade)_25%,transparent)] bg-[var(--d3-jade-soft)] px-2 py-[1px] font-mono text-[10px] text-[var(--d3-jade)]">
                    {chip}
                  </span>
                ) : null}
                <span className="w-10 shrink-0 text-right font-mono text-[10.5px] tabular-nums text-[var(--d3-text-3)]">
                  {isDone ? (took ?? "done") : isCurrent ? "now" : ""}
                </span>
              </div>
            </li>
          );
        })}
      </ol>

      <p className="mt-3 border-t border-[var(--d3-line)] pt-3 text-[11.5px] leading-relaxed text-[var(--d3-text-3)]">
        Usually 30–90 seconds. The desk waits for every stage it needs.
      </p>
    </section>
  );
}
