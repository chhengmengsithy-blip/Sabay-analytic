"use client";

import { ChevronDown } from "lucide-react";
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
    <As className={cn("relative overflow-hidden d3-card p-6", className)}>{children}</As>
  );
}

export function PageHead({
  eyebrow,
  title,
  sub,
  right,
}: {
  eyebrow: ReactNode;
  title: string;
  sub?: string;
  right?: ReactNode;
}) {
  // The action row sits on the title baseline, not the paragraph baseline:
  // `items-end` pushed the primary button down beside the description text and
  // made it read as if it belonged to the paragraph.
  return (
    <header className="app-enter flex flex-col gap-5 border-b border-[var(--d3-line)] pb-5 lg:flex-row lg:items-start lg:justify-between">
      <div className="min-w-0">
        <p className="flex items-center gap-2.5 d3-label text-[var(--d3-gold)]">
          <span aria-hidden className="h-px w-6 bg-[var(--d3-gold)]" />
          {eyebrow}
        </p>
        <h1 className="d3-h1 mt-2 text-balance">{title}</h1>
        {sub ? <p className="d3-body mt-2.5 max-w-[68ch]">{sub}</p> : null}
      </div>
      {right ? <div className="relative flex shrink-0 flex-wrap items-center gap-2.5 lg:pt-6">{right}</div> : null}
    </header>
  );
}

export function SectionTitle({ children, right }: { children: ReactNode; right?: ReactNode }) {
  return (
    <div className="mb-4 flex items-center justify-between gap-3">
      <h2 className="d3-h2">{children}</h2>
      {right}
    </div>
  );
}

/* ── atoms ──────────────────────────────────────────────────────────── */

const TONES: Record<string, string> = {
  neutral: "border-[var(--d3-line-2)] bg-[color-mix(in_srgb,var(--d3-text)_4%,transparent)] text-[var(--d3-text-2)]",
  gold: "border-[color-mix(in_srgb,var(--accent)_35%,transparent)] bg-[var(--accent-soft)] text-[var(--accent)]",
  bull: "border-[color-mix(in_srgb,var(--bull)_35%,transparent)] bg-[var(--bull-soft)] text-[var(--bull)]",
  bear: "border-[color-mix(in_srgb,var(--bear)_35%,transparent)] bg-[var(--bear-soft)] text-[var(--bear)]",
  jade: "border-[color-mix(in_srgb,var(--d3-jade)_35%,transparent)] bg-[var(--d3-jade-soft)] text-[var(--d3-jade)]",
  warn: "border-[color-mix(in_srgb,var(--warn)_35%,transparent)] bg-[color-mix(in_srgb,var(--warn)_10%,transparent)] text-[var(--warn)]",
  info: "border-[color-mix(in_srgb,var(--info)_35%,transparent)] bg-[color-mix(in_srgb,var(--info)_10%,transparent)] text-[var(--info)]",
  violet: "border-[color-mix(in_srgb,var(--violet)_35%,transparent)] bg-[color-mix(in_srgb,var(--violet)_10%,transparent)] text-[var(--violet)]",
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
        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11.5px] font-medium tracking-[0.01em] whitespace-nowrap",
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
    <div className="d3-card-quiet group relative flex min-h-[7.25rem] flex-col overflow-hidden p-4">
      <span
        aria-hidden
        className="pointer-events-none absolute inset-x-4 top-0 h-px bg-[var(--d3-line-2)] opacity-0 transition-opacity duration-300 group-hover:opacity-100"
      />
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
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-[var(--d3-line)]">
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
    <div className="deck-scroll inline-flex max-w-full gap-1 overflow-x-auto rounded-xl border border-[var(--d3-line)] bg-[var(--d3-surface-2)] p-1">
      {tabs.map((t) => (
        <button
          key={t}
          type="button"
          onClick={() => onChange(t)}
          className={cn(
            "d3-focus rounded-[9px] px-3 py-1.5 text-[13px] transition-colors",
            active === t
              ? "border border-[color-mix(in_srgb,var(--accent)_30%,transparent)] bg-[var(--accent-soft)] font-medium text-[var(--d3-text)]"
              : "border border-transparent text-[var(--d3-text-3)] hover:text-[var(--d3-text)]",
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
    <div className="flex items-start justify-between gap-6 border-b border-[var(--d3-line)] py-4 last:border-0">
      <div>
        <p className="text-[14px] font-medium text-[var(--d3-text)]">{label}</p>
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
          on ? "border-[color-mix(in_srgb,var(--accent)_50%,transparent)] bg-[var(--accent)]" : "border-[var(--d3-line-2)] bg-[var(--d3-surface-2)]",
        )}
      >
        <span
          className={cn(
            "absolute top-[3px] h-[18px] w-[18px] rounded-full bg-[var(--d3-surface)] shadow-[0_1px_3px_rgba(0,0,0,0.25)] transition-[left] duration-200",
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
  disabled = false,
}: {
  value: string;
  options: readonly string[];
  onChange: (v: string) => void;
  ariaLabel: string;
  disabled?: boolean;
}) {
  return (
    <span className="relative block">
      <select
        aria-label={ariaLabel}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
        className="d3-focus h-10 w-full appearance-none rounded-xl border border-[var(--d3-line-2)] bg-[var(--d3-surface-2)] px-3 pr-9 text-[14px] text-[var(--d3-text)] outline-none hover:border-[var(--d3-text-3)] disabled:cursor-not-allowed disabled:opacity-50"
      >
        {options.map((o) => (
          <option key={o} value={o} className="bg-[var(--d3-surface-2)] text-[var(--d3-text)]">
            {o}
          </option>
        ))}
      </select>
      <ChevronDown
        aria-hidden
        className="pointer-events-none absolute top-1/2 right-3 h-4 w-4 -translate-y-1/2 text-[var(--d3-text-3)]"
      />
    </span>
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
    <div className="relative overflow-hidden rounded-xl border border-dashed border-[var(--d3-line-2)] bg-[var(--d3-surface-2)] px-5 py-9 text-center text-[14px] leading-relaxed text-[var(--d3-text-3)]">
      
      <span
        aria-hidden
        className="mx-auto mb-3.5 grid h-9 w-9 place-items-center rounded-full border border-dashed border-[var(--d3-line-2)] bg-[var(--d3-surface)] text-[var(--d3-text-3)]"
      >
        <span className="h-1.5 w-1.5 rounded-full bg-current shadow-[0_0_10px_rgba(240,185,11,0.7)]" />
      </span>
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
      className="d3-focus rounded-lg border border-[var(--d3-line-2)] px-2.5 py-1 text-[12px] text-[var(--d3-text-2)] transition-colors hover:border-[var(--accent)] hover:text-[var(--accent)]"
    >
      {done ? "Copied" : label}
    </button>
  );
}
