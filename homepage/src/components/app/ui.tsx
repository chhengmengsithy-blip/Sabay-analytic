"use client";

import { cn } from "@/lib/utils";
import type { ReactNode } from "react";
import { useState } from "react";

/**
 * Page primitives — Desk v3.
 *
 * One type scale for every product screen: 11px labels, 13.5px body, 20–32px
 * numbers, 15px card titles. The earlier version ran at 8–10px across the board
 * (164 declarations under 11px in the app), which flattened hierarchy and made
 * every page read as a debug panel. These components are the single place that
 * scale is defined, so a page that uses them cannot drift.
 */

/* ── layout ─────────────────────────────────────────────────────────── */

export function Panel({
  children,
  className,
  as: As = "section",
}: {
  children: ReactNode;
  className?: string;
  as?: "section" | "div" | "article";
}) {
  return (
    <As className={cn("relative overflow-hidden d3-card p-6", className)}>
      {/* one gold hairline across every panel's top edge — the brand's mark */}
      <span
        aria-hidden
        className="pointer-events-none absolute inset-x-6 top-0 h-px bg-gradient-to-r from-transparent via-[#e3af35]/35 to-transparent"
      />
      {children}
    </As>
  );
}

export function PageHead({
  eyebrow,
  title,
  sub,
  right,
}: {
  eyebrow: string;
  title: string;
  sub?: string;
  right?: ReactNode;
}) {
  // The action row sits on the title baseline, not the paragraph baseline:
  // `items-end` pushed the primary button down beside the description text and
  // made it read as if it belonged to the paragraph.
  return (
    <header className="app-enter relative flex flex-col gap-5 border-b border-[#fafafa]/[0.08] pb-5 lg:flex-row lg:items-start lg:justify-between">
      <div className="min-w-0">
        <p className="flex items-center gap-2.5 d3-label text-[#e3af35]">
          <span aria-hidden className="h-px w-6 bg-gradient-to-r from-[#e3af35]/70 to-transparent" />
          {eyebrow}
        </p>
        <h1 className="d3-h1 mt-2">{title}</h1>
        {sub ? <p className="d3-body mt-2.5 max-w-[68ch]">{sub}</p> : null}
      </div>
      {right ? <div className="flex shrink-0 flex-wrap items-center gap-2.5 lg:pt-6">{right}</div> : null}
    </header>
  );
}

export function SectionTitle({ children, right }: { children: ReactNode; right?: ReactNode }) {
  return (
    <div className="mb-4 flex items-center justify-between gap-3">
      <h2 className="flex items-center gap-2.5 d3-h2">
        {/* the tick marks the panel as a desk section, matching the LLM rail */}
        <span aria-hidden className="h-3.5 w-[3px] shrink-0 rounded-full bg-gradient-to-b from-[#e3af35] to-[#e3af35]/30" />
        {children}
      </h2>
      {right}
    </div>
  );
}

/* ── atoms ──────────────────────────────────────────────────────────── */

const TONES: Record<string, string> = {
  neutral: "border-[#fafafa]/[0.14] bg-[#fafafa]/[0.035] text-[#b3bbaf]",
  gold: "border-[#e3af35]/32 bg-[#e3af35]/10 text-[#eec163]",
  bull: "border-[#0ecb81]/32 bg-[#0ecb81]/10 text-[#7fe8c4]",
  bear: "border-[#f6465d]/32 bg-[#f6465d]/10 text-[#ffa8b0]",
  jade: "border-[#0ecb81]/32 bg-[#0ecb81]/10 text-[#7fe8c4]",
  warn: "border-[#e3af35]/32 bg-[#e3af35]/10 text-[#eec163]",
  info: "border-[#4aa3ff]/32 bg-[#4aa3ff]/10 text-[#c2ddf5]",
  violet: "border-[#a06bff]/32 bg-[#a06bff]/10 text-[#cfc4ff]",
};

export function Badge({
  children,
  tone = "neutral",
  className,
}: {
  children: ReactNode;
  tone?: keyof typeof TONES | string;
  className?: string;
}) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[13px] font-medium whitespace-nowrap",
        TONES[tone] ?? TONES.neutral,
        className,
      )}
    >
      <span aria-hidden className="h-1.5 w-1.5 shrink-0 rounded-full bg-current" />
      {children}
    </span>
  );
}

export function Stat({
  label,
  value,
  hint,
  tone,
}: {
  label: string;
  value: ReactNode;
  hint?: string;
  tone?: "bull" | "bear" | "gold";
}) {
  // Fixed rhythm: the label, the value and the hint each own a row of the same
  // height, so four tiles in a row keep their baselines even when one value is
  // a name with an email under it and the next is a single word.
  return (
    <div className="d3-card-quiet flex min-h-[7.25rem] flex-col p-4">
      <p className="d3-label text-[13px]">{label}</p>
      <p
        className="d3-num mt-2 text-[1.75rem]"
        style={{ color: tone === "bull" ? "var(--bull)" : tone === "bear" ? "var(--bear)" : tone === "gold" ? "var(--accent)" : undefined }}
      >
        {value}
      </p>
      <p className="d3-small mt-auto pt-1.5 text-[14px]">{hint ?? "\u00a0"}</p>
    </div>
  );
}

export function Meter({
  value,
  max,
  tone = "gold",
}: {
  value: number;
  max: number;
  tone?: "gold" | "bull" | "bear" | "jade";
}) {
  const pct = Math.max(0, Math.min(100, (value / Math.max(1, max)) * 100));
  const fill = tone === "bull" ? "var(--bull)" : tone === "bear" ? "var(--bear)" : tone === "jade" ? "var(--bull)" : "var(--accent)";
  return (
    <div className="h-2 w-full overflow-hidden rounded-full bg-[#fafafa]/[0.09]">
      <div
        className="h-full rounded-full transition-[width] duration-500"
        style={{
          width: `${pct}%`,
          background: fill,
          boxShadow: tone === "bear" ? "0 0 10px rgba(246,70,93,.35)" : "0 0 10px rgba(240,185,11,.30)",
        }}
      />
    </div>
  );
}

export function Tabs({
  tabs,
  active,
  onChange,
}: {
  tabs: readonly string[];
  active: string;
  onChange: (t: string) => void;
}) {
  return (
    <div className="deck-scroll inline-flex max-w-full gap-1 overflow-x-auto rounded-xl border border-[#fafafa]/[0.10] bg-[#17171b] p-1">
      {tabs.map((t) => (
        <button
          key={t}
          type="button"
          onClick={() => onChange(t)}
          className={cn(
            "d3-focus rounded-[9px] px-3 py-1.5 text-[15px] transition-colors",
            active === t
              ? "border border-[#e3af35]/25 bg-[#e3af35]/12 font-medium text-[#f6e9cf]"
              : "border border-transparent text-[#a1a1aa] hover:text-[#c3cabf]",
          )}
        >
          {t}
        </button>
      ))}
    </div>
  );
}

export function Toggle({
  label,
  hint,
  on,
  onToggle,
}: {
  label: string;
  hint?: string;
  on: boolean;
  onToggle: () => void;
}) {
  return (
    <div className="flex items-start justify-between gap-6 border-b border-[#fafafa]/[0.08] py-4 last:border-0">
      <div>
        <p className="text-[15px] font-medium text-[#fafafa]">{label}</p>
        {hint ? <p className="d3-small mt-1 max-w-[52ch]">{hint}</p> : null}
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={on}
        aria-label={label}
        onClick={onToggle}
        className={cn(
          "d3-focus relative mt-0.5 h-[26px] w-[44px] shrink-0 rounded-full border transition-colors",
          on ? "border-[#e3af35]/45 bg-[#e3af35]/70" : "border-[#fafafa]/[0.14] bg-[#fafafa]/[0.05]",
        )}
      >
        <span
          className={cn(
            "absolute top-[3px] h-[18px] w-[18px] rounded-full bg-[#17171b] transition-[left] duration-200",
            on ? "left-[22px]" : "left-[3px]",
          )}
        />
      </button>
    </div>
  );
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block">
      <span className="d3-label mb-1.5 block text-[13px]">{label}</span>
      {children}
    </label>
  );
}

export function Select({
  value,
  options,
  onChange,
  ariaLabel,
}: {
  value: string;
  options: readonly string[];
  onChange: (v: string) => void;
  ariaLabel: string;
}) {
  return (
    <select
      aria-label={ariaLabel}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      className="d3-focus h-10 w-full appearance-none rounded-xl border border-white/[0.1] bg-[#17171b] px-3 text-[15px] text-[#d5dbd1] outline-none hover:border-[#fafafa]/[0.20]"
    >
      {options.map((o) => (
        <option key={o} value={o} className="bg-[#17171b]">
          {o}
        </option>
      ))}
    </select>
  );
}

export function Sparkline({ points, tone = "gold", className }: { points: number[]; tone?: "gold" | "bull" | "bear"; className?: string }) {
  const min = Math.min(...points);
  const span = Math.max(...points) - min || 1;
  const d = points
    .map((p, i) => `${i === 0 ? "M" : "L"} ${(i / (points.length - 1)) * 100} ${30 - ((p - min) / span) * 24}`)
    .join(" ");
  const stroke = tone === "bull" ? "var(--bull)" : tone === "bear" ? "var(--bear)" : "var(--accent)";
  return (
    <svg viewBox="0 0 100 34" preserveAspectRatio="none" className={cn("h-8 w-full", className)} aria-hidden>
      <path d={d} fill="none" stroke={stroke} strokeWidth="1.6" vectorEffect="non-scaling-stroke" strokeLinecap="round" />
    </svg>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return (
    <div className="relative overflow-hidden rounded-2xl border border-dashed border-[#fafafa]/[0.14] bg-gradient-to-b from-[#fafafa]/[0.03] to-transparent px-5 py-10 text-center text-[15px] leading-relaxed text-[#a1a1aa]">
      <span aria-hidden className="pointer-events-none absolute inset-x-8 top-0 h-px bg-gradient-to-r from-transparent via-[#e3af35]/30 to-transparent" />
      {children}
    </div>
  );
}

export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      onClick={() => {
        void navigator.clipboard?.writeText(text);
        setDone(true);
        window.setTimeout(() => setDone(false), 1400);
      }}
      className="d3-focus rounded-lg border border-[#fafafa]/[0.14] px-2.5 py-1 text-[14px] text-[#aab3a7] transition-colors hover:border-[#e3af35]/45 hover:text-[#eec163]"
    >
      {done ? "Copied" : label}
    </button>
  );
}
