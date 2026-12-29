"use client";

/**
 * The chart analyzer's verdict.
 *
 * Design contract (same grammar as the terminal's reasoning panel):
 * - one accent per meaning: bull = buys / agrees, bear = sells / conflicts,
 *   warn = caution, gold = the desk's own read (gate, strength). Nothing else
 *   is coloured, and every colour is a theme token so paper mode holds up.
 * - the hero answers three questions before any number is read: which side,
 *   is it a market order or a limit waiting for a level, and how far the stop
 *   and targets sit (the geometry ladder).
 * - the four level tiles repeat the exact prices with the distance that
 *   matters (risk %, R:R, limit offset); the ladder is the shape, the tiles
 *   are the precision.
 */

import { useState } from "react";
import {
  ArrowDownRight,
  ArrowUpRight,
  ChevronDown,
  Minus,
  ShieldAlert,
  ShieldCheck,
  TriangleAlert,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { fmtPrice } from "@/lib/market";

const BULL = "var(--bull)";
const BEAR = "var(--bear)";
const WARN = "var(--warn)";
const GOLD = "var(--accent)";
const INFO = "var(--info)";
const INK = "var(--d3-text-2)";

const tint = (color: string, pct = 10) => `color-mix(in srgb, ${color} ${pct}%, transparent)`;

type Levels = {
  direction: "BUY" | "SELL";
  entry: number;
  stop: number;
  tp1: number;
  tp2: number;
  tp3?: number | null;
  tp4?: number | null;
  tp5?: number | null;
  rr_tp1: number | null;
  rr_tp2: number | null;
  rr_tp3?: number | null;
  rr_tp4?: number | null;
  rr_tp5?: number | null;
  source?: string;
  factors?: { met: number; total: number };
  reasoning?: string;
  /** MARKET: enter at the price now. LIMIT: wait for the pullback. */
  order_type?: "MARKET" | "LIMIT";
  entry_vs_price_pct?: number | null;
  /** Which rung of the gate ladder built the plan, and how strong that rung is. */
  tier?: string;
  tier_label?: string;
  quality?: "high" | "medium" | "low";
  quality_note?: string | null;
  strength?: number | null;
  grade?: string | null;
  trigger?: string;
  stop_atr?: number | null;
  trade_ready?: boolean | null;
  gold_precision?: {
    profile: string;
    label: string;
    trade_ready: boolean;
    reason: string | null;
    grade: string | null;
    score: number | null;
    tier: string | null;
  } | null;
  warnings?: string[];
  engine?: string | null;
  engine_version?: string | null;
  engine_label?: string | null;
};

type Htf = {
  available: boolean;
  timeframe: string;
  bias?: string;
  decision?: string;
  trend?: string;
  momentum?: string;
  summary?: string;
  agreement?: "confirms" | "conflicts" | "neutral" | "unknown";
  reason?: string | null;
  status?: string;
};

/** Engine vocabulary in a human shape: bullish_bias -> bullish bias. */
export function tidy(text: string | null | undefined): string {
  if (!text) return "";
  return text
    .replace(/\bNOT_APPLICABLE\b/g, "not applicable")
    .replace(/\bINSUFFICIENT_DATA\b/g, "insufficient data")
    .replace(/\bNO_SETUP\b/g, "no setup")
    .replace(/\bNO_TRADE\b/g, "no setup")
    .replace(/\bNO TRADE\b/g, "no setup")
    .replace(/_/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

/** A model's paragraph, split into short points a trader can scan. */
export function toPoints(text: string | null | undefined, max = 4): string[] {
  if (!text) return [];
  return text
    .replace(/\s+/g, " ")
    .split(/(?<=[.!?])\s+(?=[A-Z0-9“"'(])/)
    .map((sentence) => sentence.trim())
    .filter((sentence) => sentence.length > 12)
    .map((sentence) => (sentence.length > 210 ? `${sentence.slice(0, 207).trimEnd()}…` : sentence))
    .slice(0, max);
}

/** A reason point: gold index chip, not a bare bullet. */
function Point({ index, text }: { index: number; text: string }) {
  return (
    <li className="flex items-start gap-2.5">
      <span
        className="mt-[1px] grid h-5 w-5 shrink-0 place-items-center rounded-md border font-mono text-[11px] font-bold tabular-nums"
        style={{ color: GOLD, borderColor: tint(GOLD, 35), background: tint(GOLD, 10) }}
      >
        {index}
      </span>
      <span className="min-w-0 text-[13.5px] leading-relaxed text-[var(--d3-text-2)]">{text}</span>
    </li>
  );
}

function Points({ text, max = 4 }: { text?: string | null; max?: number }) {
  const points = toPoints(text, max);
  if (!points.length) return null;
  return (
    <ul className="space-y-2">
      {points.map((point, index) => (
        <Point key={point} index={index + 1} text={point} />
      ))}
    </ul>
  );
}

/** Everything behind the verdict, folded away until asked for. */
function More({ label, children }: { label: string; children: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="border-t border-[var(--d3-line)]">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className="flex w-full items-center gap-1.5 px-1 py-2 font-mono text-[11px] tracking-[0.08em] text-[var(--d3-text-3)] uppercase transition-colors hover:text-[var(--d3-text)]"
      >
        <ChevronDown className={cn("h-3 w-3 transition-transform", open && "rotate-180")} />
        {label}
      </button>
      {open ? <div className="pb-2">{children}</div> : null}
    </div>
  );
}

/* ── atoms ──────────────────────────────────────────────────────────── */

function Chip({
  children,
  tone = INK,
  icon,
  title,
  solid = false,
}: {
  children: React.ReactNode;
  tone?: string;
  icon?: React.ReactNode;
  title?: string;
  solid?: boolean;
}) {
  return (
    <span
      title={title}
      className="inline-flex items-center gap-1 rounded-full border px-2 py-[3px] font-mono text-[11px] tracking-[0.06em] uppercase"
      style={{
        color: solid ? "var(--ink-solid-on)" : tone,
        borderColor: solid ? "transparent" : tint(tone, 38),
        background: solid ? tone : tint(tone, 10),
      }}
    >
      {icon}
      {children}
    </span>
  );
}

function LevelCell({
  label,
  value,
  tone,
  note,
  digits = 2,
}: {
  label: string;
  value: number | null;
  tone: string;
  note?: string;
  digits?: number;
}) {
  return (
    <div
      className="rounded-[var(--d3-r)] border border-[var(--d3-line)] bg-[var(--d3-surface)] px-3 py-2.5"
      style={{ borderTopColor: tone, borderTopWidth: 2 }}
    >
      <div className="flex items-center justify-between gap-2">
        <p className="d3-label text-[11px] tracking-[0.14em]">{label}</p>
        <span aria-hidden className="h-1.5 w-1.5 rounded-full" style={{ background: tone }} />
      </div>
      <p className="d3-num mt-1.5 text-[1.15rem] leading-none tabular-nums text-[var(--d3-text)]">
        {value === null || value === undefined ? "—" : fmtPrice(value, digits)}
      </p>
      {note ? (
        <p className="mt-1.5 truncate font-mono text-[11px] tabular-nums" style={{ color: tone }} title={note}>
          {note}
        </p>
      ) : null}
    </div>
  );
}

/**
 * The price ladder: stop — entry — TP 1 — TP 2 on one proportional line.
 * The positions come from the levels themselves; nothing is aestheticised, so
 * a stop hugging the entry *looks* like it hugs the entry. Labels alternate
 * above and below the line so neighbouring prices never collide.
 */
function PriceLadder({ signal }: { signal: Levels }) {
  const targets = [
    { key: "tp1", label: "TP 1", value: signal.tp1 },
    { key: "tp2", label: "TP 2", value: signal.tp2 },
    { key: "tp3", label: "TP 3", value: signal.tp3 },
    { key: "tp4", label: "TP 4", value: signal.tp4 },
    { key: "tp5", label: "TP 5", value: signal.tp5 },
  ].filter((item): item is { key: string; label: string; value: number } => typeof item.value === "number" && Number.isFinite(item.value));
  const values = [signal.stop, signal.entry, ...targets.map((item) => item.value)].filter((value) => Number.isFinite(value));
  if (values.length < 4) return null;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const at = (value: number) => ((value - min) / span) * 100;
  const clamp = (value: number) => Math.min(92, Math.max(8, value));
  const furthest = targets.length ? targets[targets.length - 1].value : signal.tp2;

  const marks: Array<{ key: string; label: string; value: number; color: string; above: boolean }> = [
    { key: "stop", label: "STOP", value: signal.stop, color: BEAR, above: true },
    { key: "entry", label: "ENTRY", value: signal.entry, color: INK, above: false },
    ...targets.map((item, index) => ({
      key: item.key,
      label: item.label,
      value: item.value,
      color: index === targets.length - 1 ? BULL : "color-mix(in srgb, var(--bull) 72%, var(--d3-text))",
      above: index % 2 === 0,
    })),
  ];

  return (
    <div className="rounded-[var(--d3-r)] border border-[var(--d3-line)] bg-[color-mix(in_srgb,var(--d3-text)_2%,transparent)] px-4 pt-3 pb-2">
      <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-[11px] tracking-[0.14em] text-[var(--d3-text-3)] uppercase">
        <span>trade geometry</span>
        <span className="inline-flex items-center gap-3">
          <span className="inline-flex items-center gap-1">
            <span aria-hidden className="h-1.5 w-3 rounded-full" style={{ background: tint(BEAR, 60) }} /> risk
          </span>
          <span className="inline-flex items-center gap-1">
            <span aria-hidden className="h-1.5 w-3 rounded-full" style={{ background: tint(BULL, 75) }} /> reward
          </span>
          <span>
            {signal.direction === "BUY" ? "stop below · targets above" : "stop above · targets below"}
          </span>
        </span>
      </div>

      <div className="relative mt-1 h-[78px]">
        {/* the rail */}
        <span aria-hidden className="absolute inset-x-0 top-1/2 h-[3px] -translate-y-1/2 rounded-full bg-[var(--d3-line-2)]" />
        {/* the risk leg (entry → stop) */}
        <span
          aria-hidden
          className="absolute top-1/2 h-[7px] -translate-y-1/2 rounded-full"
          style={{
            left: `${Math.min(at(signal.entry), at(signal.stop))}%`,
            width: `${Math.abs(at(signal.entry) - at(signal.stop))}%`,
            background: tint(BEAR, 62),
          }}
        />
        {/* the reward leg (entry → furthest target) */}
        <span
          aria-hidden
          className="absolute top-1/2 h-[7px] -translate-y-1/2 rounded-full"
          style={{
            left: `${Math.min(at(signal.entry), at(furthest))}%`,
            width: `${Math.abs(at(signal.entry) - at(furthest))}%`,
            background: `linear-gradient(90deg, ${tint(BULL, 42)}, ${BULL})`,
            opacity: 0.9,
          }}
        />

        {marks.map((mark) => (
          <span
            key={mark.key}
            className="absolute top-1/2"
            style={{ left: `${clamp(at(mark.value))}%`, transform: "translate(-50%, -50%)" }}
          >
            <span
              className="block h-2.5 w-2.5 rounded-full border-2"
              style={{ background: mark.color, borderColor: "var(--d3-surface)" }}
            />
            <span
              className={cn(
                "absolute left-1/2 -translate-x-1/2 text-center whitespace-nowrap",
                mark.above ? "bottom-full mb-1.5" : "top-full mt-1.5",
              )}
            >
              <span className="block font-mono text-[11px] tracking-[0.12em]" style={{ color: mark.color }}>
                {mark.label}
              </span>
              <span
                className="block font-mono text-[11px] font-medium tabular-nums"
                style={{ color: mark.color }}
              >
                {fmtPrice(mark.value, 2)}
              </span>
            </span>
          </span>
        ))}
      </div>
    </div>
  );
}

function ConfidenceDial({ pct, label, tone }: { pct: number; label: string; tone: string }) {
  const radius = 17;
  const circumference = 2 * Math.PI * radius;
  const dash = (Math.max(0, Math.min(100, pct)) / 100) * circumference;
  return (
    <div className="flex items-center gap-2.5">
      <span className="relative grid h-[46px] w-[46px] place-items-center">
        <svg viewBox="0 0 40 40" className="h-full w-full -rotate-90" aria-hidden>
          <circle cx="20" cy="20" r={radius} fill="none" stroke="var(--d3-line-2)" strokeWidth="3.5" />
          <circle
            cx="20"
            cy="20"
            r={radius}
            fill="none"
            stroke={tone}
            strokeWidth="3.5"
            strokeLinecap="round"
            strokeDasharray={`${dash} ${circumference}`}
          />
        </svg>
        <span className="absolute font-mono text-[11.5px] font-semibold tabular-nums text-[var(--d3-text)]">{pct}%</span>
      </span>
      <span className="font-mono text-[11px] leading-tight tracking-[0.12em] text-[var(--d3-text-3)] uppercase">
        {label.split(" ").map((word) => (
          <span key={word} className="block">
            {word}
          </span>
        ))}
      </span>
    </div>
  );
}

function RrStat({ label, value, sub }: { label: string; value: string; sub: string }) {
  return (
    <div className="rounded-[var(--d3-r)] border border-[var(--d3-line)] bg-[var(--d3-surface)] px-3 py-2 text-right">
      <p className="d3-label text-[11px] tracking-[0.12em]">{label}</p>
      <p className="d3-num mt-0.5 text-[1.05rem] leading-none tabular-nums" style={{ color: BULL }}>
        {value}
      </p>
      <p className="mt-1 font-mono text-[11px] text-[var(--d3-text-3)]">{sub}</p>
    </div>
  );
}

/* ── the card ───────────────────────────────────────────────────────── */

export function VerdictCard({
  signal,
  htf,
  decision,
  confidence,
  withheld,
  noSetupReason,
  agentsDecision,
  agentsReason,
  digits = 2,
}: {
  signal: Levels | null;
  htf?: Htf | null;
  decision?: string | null;
  confidence?: number | null;
  withheld?: string | null;
  noSetupReason?: string | null;
  agentsDecision?: string | null;
  agentsReason?: string | null;
  digits?: number;
}) {
  const isBuy = signal?.direction === "BUY";
  const isSell = signal?.direction === "SELL";
  const accent = isBuy ? BULL : isSell ? BEAR : WARN;
  const agreement = htf?.agreement ?? "unknown";
  const confidencePct = confidence !== null && confidence !== undefined ? Math.round(confidence * 100) : null;
  const agentsAgree = agentsDecision === "BUY" || agentsDecision === "SELL" || agentsDecision === "BUY_LIMIT" || agentsDecision === "SELL_LIMIT";
  const showDial = confidencePct !== null && confidencePct > 0 && agentsAgree;

  const riskPct =
    signal && signal.entry ? (Math.abs(signal.entry - signal.stop) / signal.entry) * 100 : null;
  const tpPct = (level: number | null | undefined) =>
    signal && signal.entry && level != null ? (Math.abs(level - signal.entry) / signal.entry) * 100 : null;
  const tp1Pct = tpPct(signal?.tp1);
  const tp2Pct = tpPct(signal?.tp2);
  const tp3Pct = tpPct(signal?.tp3);
  const tp4Pct = tpPct(signal?.tp4);
  const tp5Pct = tpPct(signal?.tp5);
  const strengthPct = signal && typeof signal.strength === "number" ? Math.round(signal.strength * 100) : null;

  return (
    <div
      className="relative overflow-hidden rounded-[var(--d3-r)] border"
      style={{
        borderColor: tint(accent, 34),
        background: signal
          ? `linear-gradient(140deg, ${tint(accent, 9)}, transparent 46%)`
          : `linear-gradient(140deg, ${tint(WARN, 8)}, transparent 46%)`,
      }}
    >
      <span aria-hidden className="absolute inset-y-0 left-0 w-[3px]" style={{ background: accent, opacity: 0.8 }} />
      <div
        aria-hidden
        className="pointer-events-none absolute -top-16 -right-12 h-44 w-44 rounded-full blur-3xl"
        style={{ background: tint(accent, 16) }}
      />

      <div className="relative">
        {signal ? (
          <>
            {/* ── hero: side, order type, strength, R:R / confidence ── */}
            <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-4 p-4 pl-5 sm:p-5 sm:pl-6">
              <div className="flex min-w-0 items-start gap-3.5">
                <span
                  className="mt-0.5 grid h-12 w-12 shrink-0 place-items-center rounded-[var(--d3-r)] border"
                  style={{ background: tint(accent, 13), borderColor: tint(accent, 38) }}
                >
                  {isBuy ? (
                    <ArrowUpRight className="h-6 w-6" style={{ color: BULL }} />
                  ) : (
                    <ArrowDownRight className="h-6 w-6" style={{ color: BEAR }} />
                  )}
                </span>

                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <p
                      className="font-display text-[30px] leading-none font-extrabold tracking-[-0.03em]"
                      style={{ color: accent }}
                    >
                      {signal.direction}
                    </p>
                    <Chip tone={accent} solid>
                      {signal.order_type === "LIMIT" ? "LIMIT ORDER" : "ENTRY NOW"}
                    </Chip>
                    {signal.grade ? (
                      <Chip tone={GOLD} title={`Setup strength ${strengthPct ?? "—"}/100 · grade ${signal.grade}`}>
                        grade {signal.grade}
                      </Chip>
                    ) : null}
                  </div>

                  <p className="mt-1.5 text-[12.5px] leading-snug text-[var(--d3-text-2)]">
                    {signal.order_type === "LIMIT"
                      ? typeof signal.entry_vs_price_pct === "number"
                        ? `waits for a pullback to ${fmtPrice(signal.entry, digits)} — ${Math.abs(signal.entry_vs_price_pct).toFixed(2)}% ${signal.entry_vs_price_pct > 0 ? "above" : "below"} the price now`
                        : "waits for price to trade back to the entry before filling"
                      : "fills at the publication quote — the first bar that closes after the signal"}
                    {signal.trigger ? ` · trigger: ${tidy(signal.trigger)}` : ""}
                  </p>

                  <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
                    {signal.quality && signal.quality !== "high" ? (
                      <Chip
                        tone={signal.quality === "medium" ? GOLD : WARN}
                        icon={<TriangleAlert className="h-3 w-3" />}
                        title={signal.tier_label ?? undefined}
                      >
                        {signal.quality === "medium" ? "partial gate" : "weak gate"}
                      </Chip>
                    ) : (
                      <Chip
                        tone={BULL}
                        icon={<ShieldCheck className="h-3 w-3" />}
                        title="trend, higher timeframe and trigger all agreed"
                      >
                        full gate
                      </Chip>
                    )}
                    {htf?.available ? (
                      <Chip
                        tone={agreement === "confirms" ? BULL : agreement === "conflicts" ? BEAR : INK}
                        icon={
                          agreement === "confirms" ? (
                            <ShieldCheck className="h-3 w-3" />
                          ) : agreement === "conflicts" ? (
                            <ShieldAlert className="h-3 w-3" />
                          ) : (
                            <Minus className="h-3 w-3" />
                          )
                        }
                        title={`${htf.timeframe} read: ${htf.decision ?? "—"}`}
                      >
                        {htf.timeframe} {agreement === "confirms" ? "confirms" : agreement === "conflicts" ? "conflicts" : "neutral"}
                      </Chip>
                    ) : null}
                    {signal.factors && signal.factors.total > 0 ? (
                      <Chip tone={INK} title="Engine checks that agreed with the plan">
                        {signal.factors.met}/{signal.factors.total} checks
                      </Chip>
                    ) : null}
                    {agentsDecision === "NO_SETUP" ? (
                      <Chip tone={WARN} icon={<TriangleAlert className="h-3 w-3" />} title="The six-agent panel would rather wait">
                        agents would wait
                      </Chip>
                    ) : agentsAgree ? (
                      <Chip tone={BULL} title="The six-agent panel agrees with the side">
                        agents {tidy(agentsDecision)}
                      </Chip>
                    ) : null}
                    {signal.gold_precision ? (
                      <Chip
                        tone={signal.gold_precision.trade_ready ? BULL : WARN}
                        title={signal.gold_precision.reason ?? "Gold Precision v26: stricter gold-only Chart Analyzer gate"}
                      >
                        Gold Precision v26{signal.gold_precision.trade_ready ? " · ready" : " · limit"}
                      </Chip>
                    ) : null}
                  </div>
                </div>
              </div>

              {/* right: the numbers that qualify the plan */}
              <div className="flex shrink-0 flex-wrap items-center gap-3 sm:ml-auto">
                {showDial && confidencePct !== null ? (
                  <ConfidenceDial pct={confidencePct} label="agent confidence" tone={accent} />
                ) : null}
                <div className="grid grid-cols-3 gap-2">
                  {([
                    ["TP 1", signal.rr_tp1],
                    ["TP 2", signal.rr_tp2],
                    ["TP 3", signal.rr_tp3],
                    ["TP 4", signal.rr_tp4],
                    ["TP 5", signal.rr_tp5],
                  ] as const)
                    .filter(([, rr]) => rr != null)
                    .map(([label, rr]) => (
                      <RrStat key={label} label={label} value={`1:${rr}`} sub="reward : risk" />
                    ))}
                </div>
              </div>
            </div>

            {/* ── strength strip ── */}
            {strengthPct !== null ? (
              <div className="mx-4 mb-3 flex flex-wrap items-center gap-x-3 gap-y-2 rounded-[var(--d3-r)] border border-[var(--d3-line)] bg-[var(--d3-surface)] px-3 py-2 sm:mx-5">
                <span className="d3-label text-[11px] tracking-[0.12em]">Setup strength</span>
                <span className="h-1.5 min-w-[120px] flex-1 overflow-hidden rounded-full bg-[var(--d3-line)]">
                  <span
                    className="block h-full rounded-full"
                    style={{
                      width: `${strengthPct}%`,
                      background: `linear-gradient(90deg, ${tint(GOLD, 55)}, ${GOLD})`,
                    }}
                  />
                </span>
                <span className="font-mono text-[11.5px] font-semibold tabular-nums text-[var(--d3-text)]">
                  {strengthPct}
                  <span className="font-normal text-[var(--d3-text-3)]">/100</span>
                </span>
                {signal.grade ? <Chip tone={GOLD}>{signal.grade}</Chip> : null}
                {signal.tier_label ? (
                  <span className="w-full font-mono text-[11px] text-[var(--d3-text-3)] sm:w-auto" title={signal.tier_label}>
                    {tidy(signal.tier_label)}
                  </span>
                ) : null}
              </div>
            ) : null}

            {/* ── geometry + levels ── */}
            <div className="space-y-3 px-4 pb-4 pl-5 sm:px-5 sm:pb-5 sm:pl-6">
              <PriceLadder signal={signal} />

              <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
                <LevelCell
                  label={signal.order_type === "LIMIT" ? "Limit entry" : "Entry now"}
                  value={signal.entry}
                  tone={signal.order_type === "LIMIT" ? accent : INFO}
                  digits={digits}
                  note={
                    signal.order_type === "LIMIT" && typeof signal.entry_vs_price_pct === "number"
                      ? `${signal.entry_vs_price_pct > 0 ? "+" : ""}${signal.entry_vs_price_pct.toFixed(2)}% vs price`
                      : "entry now"
                  }
                />
                <LevelCell
                  label="Stop"
                  value={signal.stop}
                  tone={BEAR}
                  digits={digits}
                  note={`${riskPct !== null ? `${riskPct.toFixed(2)}% risk` : ""}${signal.stop_atr ? ` · ${signal.stop_atr}×ATR` : ""}`}
                />
                <LevelCell
                  label="TP 1"
                  value={signal.tp1}
                  tone={BULL}
                  digits={digits}
                  note={`${tp1Pct !== null ? `+${tp1Pct.toFixed(2)}%` : ""}${signal.rr_tp1 != null ? ` · 1:${signal.rr_tp1}` : ""}`}
                />
                <LevelCell
                  label="TP 2"
                  value={signal.tp2}
                  tone={"color-mix(in srgb, var(--bull) 72%, var(--d3-text))"}
                  digits={digits}
                  note={`${tp2Pct !== null ? `+${tp2Pct.toFixed(2)}%` : ""}${signal.rr_tp2 != null ? ` · 1:${signal.rr_tp2}` : ""}`}
                />
                {signal.tp3 != null ? (
                  <LevelCell
                    label="TP 3"
                    value={signal.tp3}
                    tone={"color-mix(in srgb, var(--bull) 62%, var(--d3-text))"}
                    digits={digits}
                    note={`${tp3Pct !== null ? `+${tp3Pct.toFixed(2)}%` : ""}${signal.rr_tp3 != null ? ` · 1:${signal.rr_tp3}` : ""}`}
                  />
                ) : null}
                {signal.tp4 != null ? (
                  <LevelCell
                    label="TP 4"
                    value={signal.tp4}
                    tone={"color-mix(in srgb, var(--bull) 52%, var(--d3-text))"}
                    digits={digits}
                    note={`${tp4Pct !== null ? `+${tp4Pct.toFixed(2)}%` : ""}${signal.rr_tp4 != null ? ` · 1:${signal.rr_tp4}` : ""}`}
                  />
                ) : null}
                {signal.tp5 != null ? (
                  <LevelCell
                    label="TP 5"
                    value={signal.tp5}
                    tone="var(--bull)"
                    digits={digits}
                    note={`${tp5Pct !== null ? `+${tp5Pct.toFixed(2)}%` : ""}${signal.rr_tp5 != null ? ` · 1:${signal.rr_tp5}` : ""}`}
                  />
                ) : null}
              </div>

              {/* ── the caveats, each said once ── */}
              {signal.quality_note || signal.tier_label ? (
                <div
                  className="rounded-[var(--d3-r)] border border-[var(--d3-line)] border-l-2 px-3 py-2.5"
                  style={{ borderLeftColor: GOLD, background: tint(GOLD, 5) }}
                >
                  <p className="font-mono text-[11px] tracking-[0.12em] uppercase" style={{ color: GOLD }}>
                    {signal.quality === "high" ? "Setup strength" : signal.quality === "medium" ? "Partial gate" : "Weak gate"}
                    {signal.tier_label ? ` · ${tidy(signal.tier_label)}` : ""}
                  </p>
                  {signal.quality_note ? (
                    <p className="mt-1 text-[13px] leading-relaxed text-[var(--d3-text-2)]">{tidy(signal.quality_note)}</p>
                  ) : null}
                </div>
              ) : null}

              {signal.warnings && signal.warnings.length > 0 ? (
                <ul className="space-y-1">
                  {signal.warnings.slice(0, 4).map((warning) => (
                    <li key={warning} className="flex items-start gap-2 text-[12.5px] leading-relaxed text-[var(--warn)]">
                      <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                      <span>{tidy(warning)}</span>
                    </li>
                  ))}
                </ul>
              ) : null}

              {agentsDecision === "NO_SETUP" ? (
                <div
                  className="rounded-[var(--d3-r)] border border-[var(--d3-line)] border-l-2 px-3 py-2.5"
                  style={{ borderLeftColor: WARN, background: tint(WARN, 6) }}
                >
                  <p className="flex items-center gap-1.5 font-mono text-[11px] tracking-[0.12em] uppercase" style={{ color: WARN }}>
                    <TriangleAlert className="h-3 w-3" /> Agent panel would wait
                  </p>
                  <p className="mt-1 text-[13px] leading-relaxed text-[var(--d3-text-2)]">
                    {agentsReason ? (toPoints(agentsReason, 1)[0] ?? tidy(agentsReason)) : "The panel did not reach a majority on the side."}
                  </p>
                </div>
              ) : null}

              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[11px] text-[var(--d3-text-3)]">
                <span>
                  R:R 1:{signal.rr_tp1 ?? "—"} / 1:{signal.rr_tp2 ?? "—"} / 1:{signal.rr_tp3 ?? "—"} / 1:{signal.rr_tp4 ?? "—"} / 1:{signal.rr_tp5 ?? "—"}
                </span>
                {signal.engine_label || signal.engine ? (
                  <span title={[signal.engine, signal.engine_version].filter(Boolean).join(" · ")}>
                    · {signal.engine_label ?? "SABAY Engine v26.0"}
                  </span>
                ) : null}
              </div>
            </div>
          </>
        ) : (
          /* ── no setup: same card, amber edge, the reason in full ── */
          <div className="p-4 pl-5 sm:p-5 sm:pl-6">
            <div className="flex items-center gap-3.5">
              <span
                className="grid h-12 w-12 shrink-0 place-items-center rounded-[var(--d3-r)] border"
                style={{ background: tint(WARN, 12), borderColor: tint(WARN, 34) }}
              >
                <Minus className="h-6 w-6" style={{ color: WARN }} />
              </span>
              <div>
                <p className="font-display text-[26px] leading-none font-extrabold tracking-[-0.02em]" style={{ color: WARN }}>
                  NO SETUP
                </p>
                <p className="mt-1.5 font-mono text-[11px] tracking-[0.14em] text-[var(--d3-text-3)] uppercase">
                  {tidy(decision ?? "no setup")} · waiting is a decision
                </p>
              </div>
            </div>
            <p
              className="mt-3.5 rounded-[var(--d3-r)] border px-3.5 py-3 text-[13.5px] leading-relaxed text-[var(--d3-text-2)]"
              style={{ borderColor: tint(WARN, 28), background: tint(WARN, 6) }}
            >
              {withheld ?? noSetupReason ?? "No setup met the desk's threshold on this chart. Waiting is a decision, not a failure."}
            </p>
          </div>
        )}
      </div>
    </div>
  );
}

/** The reasons behind a verdict, with the rest one click away. */
export function WhyThisTrade({ reasoning, extra }: { reasoning?: string | null; extra?: string | null }) {
  const all = toPoints(reasoning, 10);
  const points = all.slice(0, 4);
  const rest = [...all.slice(4), ...toPoints(extra, 4)];
  if (!points.length && !rest.length) return null;
  return (
    <div className="mt-3 rounded-[var(--d3-r)] border border-[var(--d3-line)] bg-[color-mix(in_srgb,var(--d3-text)_2%,transparent)] px-4 py-3">
      <p className="font-mono text-[11px] tracking-[0.14em] text-[var(--d3-text-3)] uppercase">Why this read</p>
      <ul className="mt-2.5 space-y-2">
        {points.map((point, index) => (
          <Point key={point} index={index + 1} text={point} />
        ))}
      </ul>
      {rest.length ? (
        <More label={`more detail · ${rest.length}`}>
          <ul className="space-y-2">
            {rest.map((point, index) => (
              <Point key={point} index={points.length + index + 1} text={point} />
            ))}
          </ul>
        </More>
      ) : null}
    </div>
  );
}

export { Points, More };
