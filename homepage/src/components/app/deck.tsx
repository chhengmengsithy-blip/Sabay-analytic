"use client";

/**
 * Deck v2 primitives — the trading workspace's second design layer.
 *
 * Everything here is presentational and dependency-free: plain SVG, CSS custom
 * properties and a few transform-based transitions. No chart library, no
 * animation library, no layout thrash — a panel with twelve of these still
 * paints in one frame.
 */

import { useEffect, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { ArrowDownRight, ArrowUpRight, Circle } from "lucide-react";
import { cn } from "@/lib/utils";

/* ═══════════════ chrome ═══════════════ */

export function DeckHead({
  eyebrow,
  title,
  sub,
  right,
  meta,
}: {
  eyebrow: string;
  title: string;
  sub?: string;
  right?: ReactNode;
  meta?: { k: string; v: string }[];
}) {
  return (
    <div className="flex flex-col gap-5 lg:flex-row lg:items-end lg:justify-between">
      <div className="min-w-0">
        <p className="d3-label text-[#e3af35]">{eyebrow}</p>
        <h1 className="d3-h1 mt-2">{title}</h1>
        {sub ? <p className="d3-body mt-2.5 max-w-[68ch]">{sub}</p> : null}
      </div>
      <div className="flex shrink-0 flex-wrap items-center gap-2.5">
        {meta?.map((m) => (
          <div key={m.k} className="d3-chip flex-col items-start gap-0.5 py-1.5">
            <span className="text-[13px] tracking-[0.12em] text-[#a1a1aa] uppercase">{m.k}</span>
            <span className="d3-tick text-[14px] text-[#fafafa]">{m.v}</span>
          </div>
        ))}
        {right}
      </div>
    </div>
  );
}

export function DeckPanel({
  children,
  className,
  hero,
  title,
  right,
  tight,
}: {
  children: ReactNode;
  className?: string;
  hero?: boolean;
  title?: ReactNode;
  right?: ReactNode;
  tight?: boolean;
}) {
  return (
    <section className={cn(hero ? "d3-hero" : "d3-card", tight ? "p-5" : "p-6", className)}>
      {title || right ? (
        <div className="mb-4 flex items-center justify-between gap-3">
          <h2 className="d3-h2">{title}</h2>
          {right}
        </div>
      ) : null}
      {children}
    </section>
  );
}

/* ═══════════════ data viz ═══════════════ */

function smoothPath(values: number[], w: number, h: number, pad: number) {
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const x = (i: number) => pad + (i / Math.max(1, values.length - 1)) * (w - pad * 2);
  const y = (v: number) => h - pad - ((v - min) / span) * (h - pad * 2);

  const pts = values.map((v, i) => [x(i), y(v)] as const);
  let d = `M ${pts[0][0]} ${pts[0][1]}`;
  for (let i = 1; i < pts.length; i += 1) {
    const [x0, y0] = pts[i - 1];
    const [x1, y1] = pts[i];
    const cx = (x0 + x1) / 2;
    d += ` C ${cx} ${y0}, ${cx} ${y1}, ${x1} ${y1}`;
  }
  return { d, pts, min, max };
}

export function AreaChart({
  points,
  height = 150,
  tone = "gold",
  grid = true,
  axis = true,
  xLabels = [],
  className,
  label,
}: {
  points: number[];
  height?: number;
  tone?: "gold" | "jade" | "ice" | "coral";
  grid?: boolean;
  axis?: boolean;
  xLabels?: string[];
  className?: string;
  label?: string;
}) {
  const W = 600;
  const PAD = axis ? 22 : 8;
  const color =
    tone === "jade" ? "var(--bull)" : tone === "ice" ? "var(--info)" : tone === "coral" ? "var(--bear)" : "var(--accent)";
  const id = `grad-${tone}-${points.length}-${Math.round(points[0] * 1000)}`;
  const { d, pts, min, max } = smoothPath(points, W, height, PAD);
  const area = `${d} L ${pts[pts.length - 1][0]} ${height - PAD} L ${pts[0][0]} ${height - PAD} Z`;
  const last = pts[pts.length - 1];

  return (
    <div className={cn("deck-chart", className)}>
      <svg viewBox={`0 0 ${W} ${height}`} preserveAspectRatio="none" role="img" aria-label={label ?? "chart"}>
        <defs>
          <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={color} stopOpacity="0.3" />
            <stop offset="60%" stopColor={color} stopOpacity="0.07" />
            <stop offset="100%" stopColor={color} stopOpacity="0" />
          </linearGradient>
        </defs>

        {grid
          ? [0.25, 0.5, 0.75].map((f) => (
              <line
                key={f}
                x1={PAD}
                x2={W - PAD}
                y1={PAD + f * (height - PAD * 2)}
                y2={PAD + f * (height - PAD * 2)}
                stroke="rgba(174,203,235,0.07)"
                strokeDasharray="2 6"
                vectorEffect="non-scaling-stroke"
              />
            ))
          : null}

        <path d={area} fill={`url(#${id})`} />
        <path
          d={d}
          fill="none"
          stroke={color}
          strokeWidth="1.7"
          strokeLinecap="round"
          vectorEffect="non-scaling-stroke"
        />
        <circle cx={last[0]} cy={last[1]} r="2.6" fill={color} className="deck-lastdot" style={{ color }} />
        <circle cx={last[0]} cy={last[1]} r="3" fill="none" stroke={color} strokeWidth="1" className="deck-ping" />
      </svg>

      {axis ? (
        <div className="pointer-events-none absolute inset-0">
          <span className="absolute top-[26%] right-1.5 font-mono text-[12px] text-[#71717a]">{max.toFixed(1)}</span>
          <span className="absolute right-1.5 bottom-[18%] font-mono text-[12px] text-[#71717a]">{min.toFixed(1)}</span>
        </div>
      ) : null}
      {xLabels.length ? (
        <div className="pointer-events-none absolute inset-x-2 bottom-1 flex justify-between">
          {xLabels.map((l) => (
            <span key={l} className="font-mono text-[12px] text-[#71717a]">
              {l}
            </span>
          ))}
        </div>
      ) : null}
    </div>
  );
}

export function Spark({ points, tone = "jade" }: { points: number[]; tone?: "jade" | "coral" | "gold" | "ice" }) {
  const color = tone === "coral" ? "var(--bear)" : tone === "gold" ? "var(--accent)" : tone === "ice" ? "var(--info)" : "var(--bull)";
  const min = Math.min(...points);
  const span = Math.max(...points) - min || 1;
  const d = points
    .map((p, i) => `${i === 0 ? "M" : "L"} ${(i / (points.length - 1)) * 68} ${18 - ((p - min) / span) * 14}`)
    .join(" ");
  return (
    <svg viewBox="0 0 68 20" className="h-5 w-[68px]" aria-hidden>
      <path d={d} fill="none" stroke={color} strokeWidth="1.3" strokeLinecap="round" opacity="0.9" />
    </svg>
  );
}

export function Metric({
  label,
  value,
  delta,
  hint,
  points,
  tone = "gold",
  footer,
}: {
  label: string;
  value: ReactNode;
  delta?: number;
  hint?: string;
  points?: number[];
  tone?: "gold" | "jade" | "ice" | "coral";
  footer?: ReactNode;
}) {
  const up = (delta ?? 0) >= 0;
  return (
    <div className="d3-card group p-5">
      <div className="flex items-start justify-between gap-3">
        <p className="d3-label text-[13px]">{label}</p>
        {points ? <Spark points={points} tone={tone} /> : null}
      </div>
      <div className="mt-3 flex items-end gap-2">
        <p className="d3-num text-[2rem]">{value}</p>
        {delta !== undefined ? (
          <span
            className={cn(
              "mb-0.5 inline-flex items-center gap-0.5 font-mono text-[13px]",
              up ? "text-[#0ecb81]" : "text-[#f6465d]",
            )}
          >
            {up ? <ArrowUpRight className="h-3 w-3" /> : <ArrowDownRight className="h-3 w-3" />}
            {up ? "+" : ""}
            {delta}%
          </span>
        ) : null}
      </div>
      {hint ? <p className="d3-small mt-1.5 text-[14px]">{hint}</p> : null}
      {footer}
    </div>
  );
}

export function Gauge({
  value,
  max = 100,
  label,
  sub,
  size = 108,
  tone = "ice",
}: {
  value: number;
  max?: number;
  label: string;
  sub?: string;
  size?: number;
  tone?: "ice" | "gold" | "jade" | "coral";
}) {
  const pct = Math.max(0, Math.min(1, value / max));
  const r = size / 2 - 7;
  const c = 2 * Math.PI * r;
  const color = tone === "gold" ? "var(--accent)" : tone === "jade" ? "var(--bull)" : tone === "coral" ? "var(--bear)" : "var(--info)";
  return (
    <div className="relative grid place-items-center" style={{ width: size, height: size }}>
      <svg width={size} height={size} className="-rotate-90">
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" strokeWidth="4" className="deck-gauge-track" />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          strokeWidth="4"
          stroke={color}
          strokeDasharray={c}
          strokeDashoffset={c * (1 - pct)}
          className="deck-gauge-fill"
          style={{ filter: `drop-shadow(0 0 5px ${color}66)` }}
        />
      </svg>
      <div className="absolute inset-0 grid place-content-center text-center">
        <p className="deck-metric text-[1.35rem]">{label}</p>
        {sub ? <p className="mt-0.5 font-mono text-[12px] tracking-[0.12em] text-[#a1a1aa] uppercase">{sub}</p> : null}
      </div>
    </div>
  );
}

/* ═══════════════ market furniture ═══════════════ */

function useTapeLoop(ref: React.RefObject<HTMLDivElement | null>, copies: number) {
  // One copy has to be wider than the strip, otherwise a -50% shift shows a gap.
  // Measuring beats guessing: the same tape runs on a 1280 laptop and a 2560 monitor.
  const [duration, setDuration] = useState(46);
  useEffect(() => {
    const track = ref.current;
    if (!track) return;
    const measure = () => {
      const copyWidth = track.scrollWidth / copies;
      if (!copyWidth) return;
      // constant px/second (~42 px/s reads comfortably), bounded so a long list
      // never crawls and a short one never flies
      const seconds = Math.min(120, Math.max(18, Math.round(copyWidth / 42)));
      setDuration(seconds);
    };
    measure();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    observer?.observe(track.parentElement ?? track);
    window.addEventListener("resize", measure);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [ref, copies]);
  return duration;
}

export function TickerTape({
  items,
}: {
  items: { id: string; price: string; change: number | null; tone?: "fx" | "crypto" | "metal" }[];
}) {
  const track = useRef<HTMLDivElement>(null);
  const strip = useRef<HTMLDivElement>(null);
  // Two copies is the minimum for a seamless -50% loop; a narrow strip needs more
  // so the first copy alone already covers the visible width.
  const [copies, setCopies] = useState(2);
  const duration = useTapeLoop(track, copies);

  useEffect(() => {
    const el = strip.current;
    if (!el) return;
    const fit = () => {
      const trackEl = track.current;
      if (!trackEl) return;
      const copyWidth = trackEl.scrollWidth / copies;
      if (!copyWidth) return;
      const needed = Math.max(2, Math.ceil((el.clientWidth * 2) / copyWidth));
      if (needed !== copies) setCopies(needed);
    };
    fit();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(fit);
    observer?.observe(el);
    return () => observer?.disconnect();
  }, [copies, items.length]);

  const row = Array.from({ length: copies }, () => items).flat();
  return (
    <div className="flex items-stretch border-y border-[#fafafa]/[0.07] bg-[#17171b]">
      <div
        ref={strip}
        className="deck-tape min-w-0 flex-1 py-2.5"
        style={{
          maskImage: "linear-gradient(to right, #000 calc(100% - 56px), transparent)",
          WebkitMaskImage: "linear-gradient(to right, #000 calc(100% - 56px), transparent)",
        }}
      >
        <div ref={track} className="deck-tape-track" style={{ ["--tape-duration" as string]: `${duration}s` }}>
          {row.map((it, i) => {
            const up = (it.change ?? 0) >= 0;
            return (
              <span key={`${it.id}-${i}`} className="flex items-center gap-2 border-r border-[#fafafa]/[0.07] px-3.5">
                <span className="font-mono text-[12px] tracking-[0.06em] text-[#9aa6b5]">{it.id}</span>
                <span className="deck-num text-[13px] text-[#d5dbd1]">{it.price}</span>
                {it.change === null ? (
                  <span className="font-mono text-[12px] text-[#71717a]">—</span>
                ) : (
                  <span className={cn("font-mono text-[12px]", up ? "text-[#0ecb81]" : "text-[#f6465d]")}>
                    {up ? "▲" : "▼"} {Math.abs(it.change).toFixed(2)}%
                  </span>
                )}
              </span>
            );
          })}
        </div>
      </div>
    </div>
  );
}

export function Heat({
  id,
  price,
  change,
  meta,
  active,
  wide,
  onClick,
}: {
  id: string;
  price: string;
  change: number;
  meta?: string;
  active?: boolean;
  wide?: boolean;
  onClick?: () => void;
}) {
  const up = change >= 0;
  const fill = Math.min(1, Math.abs(change) / 2.5);
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "deck-heat text-left transition-colors",
        wide && "col-span-2",
        active ? "border-[#e3af35]/40 bg-[#fafafa]/[0.07]" : "hover:border-[#fafafa]/[0.18] hover:bg-[#fafafa]/[0.03]",
      )}
      style={
        {
          "--heat": up ? "var(--bull)" : "var(--bear)",
          "--fill": Math.max(0.08, fill).toString(),
        } as React.CSSProperties
      }
    >
      <div className="flex items-center justify-between gap-2">
        <span className="d3-tick text-[14px] text-[#aab3a7]">{id}</span>
        <span className={cn("d3-tick text-[13px]", up ? "text-[#0ecb81]" : "text-[#f6465d]")}>
          {up ? "+" : ""}
          {change.toFixed(2)}%
        </span>
      </div>
      <p className="d3-tick mt-2 text-[15px] text-[#fafafa]">{price}</p>
      {meta ? <p className="d3-small mt-1 text-[13px]">{meta}</p> : null}
    </button>
  );
}

export function Ladder({
  rows,
}: {
  rows: { k: string; v: string; tone?: "stop" | "entry" | "tp" | "spot"; note?: string }[];
}) {
  const dot = { stop: "var(--bear)", entry: "var(--accent)", tp: "var(--bull)", spot: "var(--info)" };
  return (
    <div className="deck-ladder">
      {rows.map((r) => (
        <div key={r.k} className="deck-ladder-row" style={{ "--dot": dot[r.tone ?? "spot"] } as React.CSSProperties}>
          <span className="text-[13px] tracking-[0.12em] text-[#a1a1aa] uppercase">{r.k}</span>
          <span className="d3-tick text-[15px] text-[#fafafa]">{r.v}</span>
        </div>
      ))}
    </div>
  );
}

export function Bars({ rows }: { rows: { k: string; v: number; label?: string; tone?: "ice" | "jade" | "coral" | "gold" }[] }) {
  const max = Math.max(...rows.map((r) => r.v), 1);
  return (
    <div className="space-y-2">
      {rows.map((r) => (
        <div key={r.k} className="flex items-center gap-2">
          <span className="w-[86px] shrink-0 text-[14px] text-[#9aa6b5]">{r.k}</span>
          <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-[#fafafa]/[0.04]">
            <div
              className="h-full rounded-full"
              style={{
                width: `${(r.v / max) * 100}%`,
                background:
                  r.tone === "jade"
                    ? "linear-gradient(90deg,#1b9b77,#0ecb81)"
                    : r.tone === "coral"
                      ? "linear-gradient(90deg,#b4404a,#f6465d)"
                      : r.tone === "gold"
                        ? "linear-gradient(90deg,#c2820a,#e3af35)"
                        : "linear-gradient(90deg,#4a6c8f,#4aa3ff)",
              }}
            />
          </div>
          <span className="d3-tick w-10 shrink-0 text-right text-[14px] text-[#aab3a7]">{r.label ?? r.v}</span>
        </div>
      ))}
    </div>
  );
}

export function DeckLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Link
      href={href}
      className="inline-flex items-center gap-1.5 text-[14px] text-[#e3af35] transition-colors hover:text-[#eec163]"
    >
      {children}
      <span aria-hidden>→</span>
    </Link>
  );
}

export function LiveDot({ tone = "jade" }: { tone?: "jade" | "amber" | "ice" }) {
  const color = tone === "amber" ? "text-[#ff9f43]" : tone === "ice" ? "text-[#4aa3ff]" : "text-[#0ecb81]";
  return (
    <span className={cn("relative inline-flex h-1.5 w-1.5", color)}>
      <Circle className="h-1.5 w-1.5 fill-current" />
      <span className="absolute inset-[-4px] animate-ping rounded-full border border-current opacity-30" />
    </span>
  );
}

/* ═══════════════ v2.1 — cockpit furniture ═══════════════ */

function level(v: number, digits: number) {
  return v.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

/**
 * Risk / reward bar.
 *
 * One horizontal band that puts stop, entry and both targets on the same axis,
 * so the distance a trade has to travel is legible before any number is read.
 * Works for longs and shorts: the risk zone is always the span between stop and
 * entry, and the reward zone runs from entry toward TP2.
 */
export function RiskBar({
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
  const at = (v: number) => Math.max(8, Math.min(92, ((v - lo) / span) * 100));
  const risk = Math.abs(entry - stop) || 1;
  const rr = (v: number) => (Math.abs(v - entry) / risk).toFixed(1);

  const entryX = at(entry);
  const stopX = at(stop);
  const tp2X = at(tp2);

  const marks = [
    { k: "stop", v: stop, x: stopX, color: "var(--bear)" },
    { k: "entry", v: entry, x: entryX, color: "var(--accent)" },
    { k: "tp1", v: tp1, x: at(tp1), color: "#7fe3c0" },
    { k: "tp2", v: tp2, x: tp2X, color: "var(--bull)" },
  ];

  return (
    <div
      className="deck-riskbar"
      role="img"
      aria-label={`Risk to reward: ${rr(tp1)}R to TP1 and ${rr(tp2)}R to TP2`}
    >
      <div className="deck-riskbar-track">
        <div
          className="deck-riskbar-zone deck-riskbar-risk"
          style={{ left: `${Math.min(entryX, stopX)}%`, width: `${Math.abs(entryX - stopX)}%` }}
        />
        <div
          className="deck-riskbar-zone deck-riskbar-reward"
          style={{ left: `${Math.min(entryX, tp2X)}%`, width: `${Math.abs(entryX - tp2X)}%` }}
        />
      </div>

      {marks.map((m) => (
        <span
          key={m.k}
          className="deck-riskbar-mark"
          style={{ left: `${m.x}%`, "--mark": m.color } as React.CSSProperties}
          aria-hidden
        />
      ))}

      {marks.map((m) => (
        <span key={`${m.k}-l`} className="deck-riskbar-label" style={{ left: `${m.x}%` }}>
          {m.k}
          <span className="v">{level(m.v, digits)}</span>
        </span>
      ))}

      <span className="deck-riskbar-caption">
        reward {rr(tp1)}R · {rr(tp2)}R
      </span>
    </div>
  );
}

/** Twenty-four bars of desk activity. Quiet hours stay visible so the shape of
 *  a session reads as a rhythm rather than as a sparse chart. */
export function SessionStrip({
  values,
  now = 13,
  label = "Desk activity · 24h",
}: {
  values: number[];
  now?: number;
  label?: string;
}) {
  return (
    <div>
      <div className="mb-1.5 flex items-center justify-between">
        <p className="deck-label text-[12px]">{label}</p>
        <p className="font-mono text-[12px] text-[#a1a1aa]">
          now <span className="text-[#eec163]">{String(now).padStart(2, "0")}:00</span>
        </p>
      </div>
      <div className="deck-session">
        {values.slice(0, 24).map((v, i) => (
          <span
            key={i}
            className={cn("deck-session-cell", i === now && "is-on", v < 0.25 && i !== now && "is-quiet")}
            style={{ height: `${Math.max(10, Math.min(100, v * 100))}%` }}
            aria-hidden
          />
        ))}
      </div>
    </div>
  );
}

/** A small, dense number tile. Labels stay quiet; the value carries the weight. */
export function Tile({
  label,
  value,
  sub,
  tone = "ice",
}: {
  label: string;
  value: ReactNode;
  sub?: string;
  tone?: "ice" | "gold" | "jade" | "coral";
}) {
  const tint =
    tone === "gold"
      ? "rgba(240,185,11,0.5)"
      : tone === "jade"
        ? "rgba(53,199,154,0.5)"
        : tone === "coral"
          ? "rgba(240,101,111,0.5)"
          : "rgba(158,200,240,0.45)";
  return (
    <div className="deck-tile" style={{ "--tone": tint } as React.CSSProperties}>
      <p className="d3-label text-[13px]">{label}</p>
      <p className="d3-tick mt-1.5 text-[15px] text-[#fafafa]">{value}</p>
      {sub ? <p className="d3-small mt-1 text-[13px]">{sub}</p> : null}
    </div>
  );
}

/** Inline note with a semantic tint — guard rails, refusals, next steps. */
export function Callout({
  icon,
  title,
  children,
  tone = "ice",
}: {
  icon?: ReactNode;
  title?: string;
  children: ReactNode;
  tone?: "ice" | "gold" | "jade" | "coral";
}) {
  const frame =
    tone === "gold"
      ? { line: "rgba(240,185,11,0.28)", bg: "rgba(240,185,11,0.06)" }
      : tone === "jade"
        ? { line: "rgba(53,199,154,0.26)", bg: "rgba(53,199,154,0.05)" }
        : tone === "coral"
          ? { line: "rgba(240,101,111,0.26)", bg: "rgba(240,101,111,0.05)" }
          : { line: "rgba(158,200,240,0.22)", bg: "rgba(158,200,240,0.04)" };
  return (
    <div
      className="deck-callout flex items-start gap-2"
      style={{ "--callout-line": frame.line, "--callout-bg": frame.bg } as React.CSSProperties}
    >
      {icon ? <span className="mt-[1px] shrink-0">{icon}</span> : null}
      <div className="min-w-0">
        {title ? <p className="text-[13px] tracking-[0.12em] text-[#9aa6b5] uppercase">{title}</p> : null}
        <p className="d3-small mt-1 text-[14px]">{children}</p>
      </div>
    </div>
  );
}
