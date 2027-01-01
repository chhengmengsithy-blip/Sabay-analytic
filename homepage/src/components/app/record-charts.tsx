"use client";

/**
 * Shared record visuals — the equity curve and the win-rate vs break-even bar.
 *
 * Used by Track record and My Trades → Performance so both pages read the same
 * way. Pure SVG, no chart library: the points are the cumulative R values the
 * API returned, nothing is smoothed into a different story.
 */

import { useId, useMemo, useState } from "react";
import { cn } from "@/lib/utils";

function fmtR(value: number): string {
  return `${value > 0 ? "+" : ""}${value.toFixed(2)}R`;
}

export function EquityCurve({
  points,
  className,
  emptyLabel = "Not enough closed results to draw a curve yet.",
  height = 220,
}: {
  points: number[];
  className?: string;
  emptyLabel?: string;
  height?: number;
}) {
  const uid = useId().replace(/[^a-zA-Z0-9]/g, "");
  const [hover, setHover] = useState<number | null>(null);

  const model = useMemo(() => {
    if (points.length < 2) return null;
    const W = 720;
    const H = 220;
    const padL = 8;
    const padR = 8;
    const padT = 18;
    const padB = 22;
    const minValue = Math.min(0, ...points);
    const maxValue = Math.max(0, ...points);
    const span = maxValue - minValue || 1;
    const x = (index: number) => padL + (index / (points.length - 1)) * (W - padL - padR);
    const y = (value: number) => padT + (1 - (value - minValue) / span) * (H - padT - padB);
    let line = `M ${x(0).toFixed(2)} ${y(points[0]).toFixed(2)}`;
    for (let i = 1; i < points.length; i += 1) {
      const cx = ((x(i - 1) + x(i)) / 2).toFixed(2);
      line += ` C ${cx} ${y(points[i - 1]).toFixed(2)}, ${cx} ${y(points[i]).toFixed(2)}, ${x(i).toFixed(2)} ${y(points[i]).toFixed(2)}`;
    }
    const area = `${line} L ${x(points.length - 1).toFixed(2)} ${(H - padB).toFixed(2)} L ${x(0).toFixed(2)} ${(H - padB).toFixed(2)} Z`;
    let peak = 0;
    let running = 0;
    let maxDd = 0;
    for (const value of points) {
      running = value;
      peak = Math.max(peak, running);
      maxDd = Math.max(maxDd, peak - running);
    }
    return {
      W,
      H,
      padL,
      padR,
      padT,
      padB,
      minValue,
      maxValue,
      x,
      y,
      line,
      area,
      maxDd,
    };
  }, [points]);

  if (!model) {
    return (
      <div
        className={cn(
          "grid place-items-center rounded-xl border border-dashed border-[var(--d3-line-2)] bg-[var(--d3-surface-2)]/50 px-4 text-center text-[13px] leading-relaxed text-[var(--d3-text-3)]",
          className,
        )}
        style={{ height }}
      >
        {emptyLabel}
      </div>
    );
  }

  const positive = (points.at(-1) ?? 0) >= 0;
  const stroke = positive ? "var(--bull)" : "var(--bear)";
  const last = points[points.length - 1];
  const first = points[0];
  const hoverIndex = hover === null ? null : Math.max(0, Math.min(points.length - 1, hover));
  const gridValues = [model.maxValue, (model.maxValue + model.minValue) / 2, model.minValue];

  return (
    <div className={cn("relative", className)} style={{ height }}>
      <svg
        viewBox={`0 0 ${model.W} ${model.H}`}
        preserveAspectRatio="none"
        role="img"
        aria-label={`Equity curve in R: starts ${fmtR(first)}, ends ${fmtR(last)}, max drawdown ${model.maxDd.toFixed(2)}R across ${points.length} closed results.`}
        className="h-full w-full overflow-visible"
        onMouseLeave={() => setHover(null)}
        onMouseMove={(event) => {
          const rect = event.currentTarget.getBoundingClientRect();
          const ratio = Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width));
          setHover(Math.round(ratio * (points.length - 1)));
        }}
      >
        <defs>
          <linearGradient id={`eq-fill-${uid}`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={stroke} stopOpacity="0.26" />
            <stop offset="100%" stopColor={stroke} stopOpacity="0" />
          </linearGradient>
        </defs>

        {gridValues.map((value, index) => {
          const gy = model.y(value);
          const isZero = Math.abs(value) < 1e-9;
          return (
            <g key={index}>
              <line
                x1={model.padL}
                x2={model.W - model.padR}
                y1={gy}
                y2={gy}
                stroke="var(--d3-line)"
                strokeWidth={isZero ? 1.3 : 1}
                strokeDasharray={isZero ? "4 4" : "2 5"}
                vectorEffect="non-scaling-stroke"
              />
              <text
                x={model.padL + 2}
                y={gy - 4}
                fontSize="10"
                fill="var(--d3-text-3)"
                className="font-mono"
              >
                {isZero ? "0R" : fmtR(value)}
              </text>
            </g>
          );
        })}

        <path d={model.area} fill={`url(#eq-fill-${uid})`} />
        <path
          d={model.line}
          fill="none"
          stroke={stroke}
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
          vectorEffect="non-scaling-stroke"
        />

        {/* end marker */}
        <circle cx={model.x(points.length - 1)} cy={model.y(last)} r="3.4" fill={stroke} />
        <circle cx={model.x(points.length - 1)} cy={model.y(last)} r="7" fill={stroke} opacity="0.16" />

        {hoverIndex !== null ? (
          <g>
            <line
              x1={model.x(hoverIndex)}
              x2={model.x(hoverIndex)}
              y1={model.padT - 8}
              y2={model.H - model.padB}
              stroke="var(--d3-line-2)"
              strokeWidth="1"
              strokeDasharray="3 3"
              vectorEffect="non-scaling-stroke"
            />
            <circle
              cx={model.x(hoverIndex)}
              cy={model.y(points[hoverIndex])}
              r="4"
              fill="var(--d3-surface)"
              stroke={stroke}
              strokeWidth="2"
              vectorEffect="non-scaling-stroke"
            />
          </g>
        ) : null}
      </svg>

      {hoverIndex !== null ? (
        <div
          className="pointer-events-none absolute top-1 z-10 -translate-x-1/2 rounded-lg border border-[var(--d3-line-2)] bg-[var(--d3-surface)] px-2.5 py-1.5 font-mono text-[11px] whitespace-nowrap text-[var(--d3-text)] shadow-[var(--shadow-2)]"
          style={{
            left: `${Math.min(90, Math.max(10, (hoverIndex / (points.length - 1)) * 100))}%`,
          }}
        >
          <span className="text-[var(--d3-text-3)]">trade {hoverIndex + 1} · </span>
          <span className={points[hoverIndex] >= 0 ? "text-[var(--bull)]" : "text-[var(--bear)]"}>
            {fmtR(points[hoverIndex])}
          </span>
        </div>
      ) : null}

      <div className="mt-1 flex items-center justify-between font-mono text-[10.5px] text-[var(--d3-text-3)]">
        <span>
          start <span className={first >= 0 ? "text-[var(--bull)]" : "text-[var(--bear)]"}>{fmtR(first)}</span>
        </span>
        <span>max drawdown {model.maxDd.toFixed(2)}R</span>
        <span>
          last <span className={last >= 0 ? "text-[var(--bull)]" : "text-[var(--bear)]"}>{fmtR(last)}</span>
        </span>
      </div>
    </div>
  );
}

export function BreakEvenBar({
  winRate,
  needed,
  sample,
}: {
  winRate: number;
  needed: number;
  sample: number;
}) {
  const actual = Math.max(0, Math.min(100, winRate));
  const target = Math.max(0, Math.min(100, needed));
  const above = sample > 0 && winRate >= needed;

  if (!sample) {
    return (
      <div className="rounded-xl border border-dashed border-[var(--d3-line-2)] bg-[var(--d3-surface-2)]/50 px-3 py-4 text-center text-[12.5px] text-[var(--d3-text-3)]">
        No closed results yet — this bar fills once the first trade closes.
      </div>
    );
  }

  return (
    <div className="space-y-2.5">
      <div className="relative h-2.5 overflow-visible rounded-full bg-[var(--d3-surface-2)]">
        <div
          className={cn(
            "absolute inset-y-0 left-0 rounded-full transition-[width] duration-500",
            above ? "bg-[var(--bull)]" : "bg-[var(--warn)]",
          )}
          style={{ width: `${actual}%` }}
        />
        <div
          className="absolute top-1/2 h-4 w-[2px] -translate-x-1/2 -translate-y-1/2 rounded-full bg-[var(--d3-text)]"
          style={{ left: `${target}%` }}
          title={`Break-even ${needed}%`}
        />
        <div
          className="absolute -top-1 h-4 w-4 -translate-x-1/2 rounded-full border-2 border-[var(--d3-surface)] shadow"
          style={{
            left: `${actual}%`,
            background: above ? "var(--bull)" : "var(--warn)",
          }}
          title={`Win rate ${winRate}%`}
        />
      </div>
      <div className="flex items-center justify-between font-mono text-[11px] text-[var(--d3-text-3)]">
        <span className="flex items-center gap-1.5">
          <span
            aria-hidden
            className="h-2 w-2 rounded-full"
            style={{ background: above ? "var(--bull)" : "var(--warn)" }}
          />
          win rate <span className="text-[var(--d3-text)]">{winRate}%</span>
        </span>
        <span className="flex items-center gap-1.5">
          <span aria-hidden className="h-3 w-[2px] rounded-full bg-[var(--d3-text)]" />
          break-even <span className="text-[var(--d3-text)]">{needed}%</span>
        </span>
      </div>
    </div>
  );
}
