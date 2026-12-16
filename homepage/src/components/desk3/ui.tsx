"use client";

/**
 * Desk v3 primitives.
 *
 * Deliberately small and boring: these exist so every product screen shares one
 * type scale (11px labels, 13.5px body, 20–44px numbers), one card radius and
 * one accent. The v2 widgets were denser than they were legible; these replace
 * them page by page instead of re-skinning the old set.
 */

import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

export function Card({
  children,
  className,
  hero,
}: {
  children: ReactNode;
  className?: string;
  hero?: boolean;
}) {
  return <section className={cn("min-w-0", hero ? "d3-hero" : "d3-card", className)}>{children}</section>;
}

export function SectionHead({
  title,
  hint,
  right,
  className,
}: {
  title: string;
  hint?: string;
  right?: ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("flex items-end justify-between gap-3", className)}>
      <div>
        <h2 className="d3-h2">{title}</h2>
        {hint ? <p className="d3-small mt-1">{hint}</p> : null}
      </div>
      {right}
    </div>
  );
}

export function Stat({
  label,
  value,
  sub,
  tone = "default",
  className,
}: {
  label: string;
  value: ReactNode;
  sub?: string;
  tone?: "default" | "jade" | "coral" | "gold";
  className?: string;
}) {
  const color =
    tone === "jade" ? "var(--bull)" : tone === "coral" ? "var(--bear)" : tone === "gold" ? "var(--accent)" : undefined;
  return (
    <div className={className}>
      <p className="d3-label text-[12px]">{label}</p>
      <p className="d3-num mt-1.5 text-[1.5rem]" style={color ? { color } : undefined}>
        {value}
      </p>
      {sub ? <p className="d3-small mt-1 text-[13px]">{sub}</p> : null}
    </div>
  );
}

/**
 * Stop → entry → targets on a single axis.
 *
 * Label positions are clamped to 10–90% so the first and last stay inside the
 * band at hero size; the R figures are absolute, so a short reads "1.5R" rather
 * than "-1.5R".
 */
export function RiskBand({
  stop,
  entry,
  tp1,
  tp2,
  digits = 2,
}: {
  stop: number;
  entry: number;
  tp1: number;
  tp2: number;
  digits?: number;
}) {
  const lo = Math.min(stop, entry, tp1, tp2);
  const hi = Math.max(stop, entry, tp1, tp2);
  const span = hi - lo || 1;
  const at = (v: number) => Math.max(10, Math.min(90, ((v - lo) / span) * 100));
  const risk = Math.abs(entry - stop) || 1;
  const r = (v: number) => (Math.abs(v - entry) / risk).toFixed(1);
  const fmt = (v: number) =>
    v.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });

  const entryX = at(entry);
  const stopX = at(stop);
  const tp2X = at(tp2);

  const marks = [
    { k: "stop", v: stop, x: stopX, color: "var(--bear)" },
    { k: "entry", v: entry, x: entryX, color: "var(--accent)" },
    { k: "tp1", v: tp1, x: at(tp1), color: "var(--bull)" },
    { k: "tp2", v: tp2, x: tp2X, color: "var(--bull)" },
  ];

  return (
    <div className="d3-band" role="img" aria-label={`Stop ${fmt(stop)}, entry ${fmt(entry)}, targets ${fmt(tp1)} and ${fmt(tp2)}`}>
      <div className="d3-band-track">
        <div
          className="absolute inset-y-0 opacity-90"
          style={{
            left: `${Math.min(entryX, stopX)}%`,
            width: `${Math.abs(entryX - stopX)}%`,
            background: "linear-gradient(90deg, rgba(255,107,120,0.25), rgba(255,107,120,0.6))",
          }}
        />
        <div
          className="absolute inset-y-0 opacity-90"
          style={{
            left: `${Math.min(entryX, tp2X)}%`,
            width: `${Math.abs(entryX - tp2X)}%`,
            background: "linear-gradient(90deg, rgba(61,214,163,0.55), rgba(61,214,163,0.18))",
          }}
        />
      </div>

      {marks.map((m) => (
        <span
          key={m.k}
          className="d3-band-mark"
          style={{ left: `${m.x}%`, "--mark": m.color } as React.CSSProperties}
          aria-hidden
        />
      ))}

      {marks.map((m) => (
        <span key={`${m.k}-l`} className="d3-band-label" style={{ left: `${m.x}%` }}>
          <span className="k">{m.k}</span>
          <span className="v">{fmt(m.v)}</span>
        </span>
      ))}

      <span className="absolute top-0 left-0 text-[12px] text-[#a1a1aa]">
        reward <span className="d3-tick text-[#d5dbd1]">{r(tp1)}R</span> ·{" "}
        <span className="d3-tick text-[#d5dbd1]">{r(tp2)}R</span>
      </span>
    </div>
  );
}

/** 24 columns of desk activity. Quiet hours keep a visible floor. */
export function ActivityStrip({ values, now }: { values: number[]; now: number }) {
  return (
    <div>
      <div className="mb-2 flex items-center justify-between">
        <p className="d3-label text-[12px]">Desk activity</p>
        <p className="d3-small text-[12px]">
          now <span className="d3-tick text-[#e3af35]">{String(now).padStart(2, "0")}:00</span>
        </p>
      </div>
      <div className="d3-strip">
        {values.slice(0, 24).map((v, i) => (
          <span
            key={i}
            className={cn("d3-strip-cell", i === now && "is-now")}
            style={{ height: `${Math.max(9, Math.min(100, v * 100))}%` }}
            aria-hidden
          />
        ))}
      </div>
    </div>
  );
}

/** Area chart with a real baseline grid — the v3 chart is read, not glanced at. */
export function AreaChart({
  points,
  height = 180,
  tone = "gold",
  labels = [],
  className,
}: {
  points: number[];
  height?: number;
  tone?: "gold" | "jade" | "ice";
  labels?: string[];
  className?: string;
}) {
  const W = 720;
  const PAD = 26;
  const color = tone === "jade" ? "var(--bull)" : tone === "ice" ? "var(--info)" : "var(--accent)";
  const min = Math.min(...points);
  const max = Math.max(...points);
  const span = max - min || 1;
  const x = (i: number) => PAD + (i / Math.max(1, points.length - 1)) * (W - PAD * 2);
  const y = (v: number) => height - PAD - ((v - min) / span) * (height - PAD * 2);

  const line = points.map((p, i) => `${i === 0 ? "M" : "L"} ${x(i).toFixed(1)} ${y(p).toFixed(1)}`).join(" ");
  const area = `${line} L ${x(points.length - 1)} ${height - PAD} L ${x(0)} ${height - PAD} Z`;
  const id = `d3-${tone}-${points.length}-${Math.round(points[0] * 100)}`;

  return (
    <div className={cn("relative", className)}>
      <svg viewBox={`0 0 ${W} ${height}`} preserveAspectRatio="none" className="block w-full" role="img">
        <defs>
          <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={color} stopOpacity="0.22" />
            <stop offset="100%" stopColor={color} stopOpacity="0" />
          </linearGradient>
        </defs>
        {[0, 0.5, 1].map((f) => (
          <line
            key={f}
            x1={PAD}
            x2={W - PAD}
            y1={PAD + f * (height - PAD * 2)}
            y2={PAD + f * (height - PAD * 2)}
            stroke="rgba(255,255,255,0.06)"
            strokeDasharray="2 6"
            vectorEffect="non-scaling-stroke"
          />
        ))}
        <path d={area} fill={`url(#${id})`} />
        <path d={line} fill="none" stroke={color} strokeWidth="1.8" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
        <circle cx={x(points.length - 1)} cy={y(points[points.length - 1])} r="3" fill={color} />
      </svg>
      {labels.length ? (
        <div className="pointer-events-none absolute inset-x-1 bottom-0 flex justify-between">
          {labels.map((l) => (
            <span key={l} className="text-[12px] text-[#8a948a]">
              {l}
            </span>
          ))}
        </div>
      ) : null}
    </div>
  );
}

/** Small trend line for a KPI card. */
export function Spark({ points, tone = "jade" }: { points: number[]; tone?: "jade" | "gold" | "coral" }) {
  const color = tone === "gold" ? "var(--accent)" : tone === "coral" ? "var(--bear)" : "var(--bull)";
  const min = Math.min(...points);
  const span = Math.max(...points) - min || 1;
  const d = points
    .map((p, i) => `${i === 0 ? "M" : "L"} ${(i / (points.length - 1)) * 76} ${22 - ((p - min) / span) * 16}`)
    .join(" ");
  return (
    <svg viewBox="0 0 76 24" className="h-6 w-[76px]" aria-hidden>
      <path d={d} fill="none" stroke={color} strokeWidth="1.5" strokeLinecap="round" opacity="0.85" />
    </svg>
  );
}
