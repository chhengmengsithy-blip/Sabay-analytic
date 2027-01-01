"use client";

/**
 * The open plan, shown where a trader looks: on the chart.
 *
 * Rendered only when the desk actually has a tradeable read, so an empty chart
 * never carries a decorative card. Every level here comes from the same
 * `reasoning.decision` the engines produced — nothing is recomputed and nothing
 * is invented.
 *
 * A plan is either a market entry or a resting limit. The card says which in
 * the banner, labels a limit entry as `limit entry`, and for a limit prints how
 * far the last price still is from the fill — the same distance the chart draws
 * as a measured line to the limit tag.
 */

import { ArrowDownRight, ArrowUpRight, Crosshair, Radar, ShieldAlert, TrendingUp } from "lucide-react";
import { cn } from "@/lib/utils";
import { fmtPrice } from "@/lib/market";

export type PositionPlan = {
  side: "LONG" | "SHORT";
  symbol: string;
  timeframe: string;
  entry: number;
  stop: number;
  tp1: number;
  tp2: number;
  tp3?: number | null;
  rr: number;
  confidence: number;
  digits: number;
  /** Last traded price, when the feed has one. Used for progress only. */
  spot?: number | null;
  /** Entry style from the card engine: market, resting limit, or plan only. */
  orderKind?: "TRADE_NOW" | "RESTING" | "PLAN" | null;
  /** The resolved order type the rest of the terminal shows. */
  orderType?: "MARKET" | "LIMIT" | "NONE" | null;
  /** Limit band, when the engine armed a resting order instead of a market fill. */
  entryZone?: [number, number] | null;
  tierLabel?: string | null;
  engineLabel?: string | null;
  grade?: string | null;
  strength?: number | null;
  tradeReady?: boolean | null;
  warnings?: string[];
  exitPolicy?: string | null;
};

function Row({
  label,
  value,
  note,
  tone,
}: {
  label: string;
  value: string;
  note?: string | null;
  tone: "entry" | "stop" | "target";
}) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <span className="shrink-0 font-mono text-[11px] tracking-[0.14em] text-[var(--d3-text-3)] uppercase">
        {label}
      </span>
      <span className="min-w-0 text-right leading-none">
        <span
          className={cn(
            "block font-mono text-[13.5px] font-semibold tabular-nums",
            tone === "entry"
              ? "text-[var(--d3-text)]"
              : tone === "stop"
                ? "text-[var(--bear)]"
                : "text-[var(--bull)]",
          )}
        >
          {value}
        </span>
        {note ? (
          <span className="mt-1 block font-mono text-[11px] tabular-nums text-[var(--d3-text-3)]">{note}</span>
        ) : null}
      </span>
    </div>
  );
}

export function PositionCard({ plan, className }: { plan: PositionPlan; className?: string }) {
  const long = plan.side === "LONG";
  const Arrow = long ? ArrowUpRight : ArrowDownRight;
  const isLimit = plan.orderType === "LIMIT" || plan.orderKind === "RESTING";
  const spot = typeof plan.spot === "number" && Number.isFinite(plan.spot) ? plan.spot : null;

  // Distance to the limit: positive means the entry sits above the last price.
  const entryGapPct = isLimit && spot ? ((plan.entry - spot) / spot) * 100 : null;
  const reached = isLimit && spot !== null && (long ? spot <= plan.entry : spot >= plan.entry);
  const waiting = isLimit && spot !== null && !reached;

  // Where price sits against the plan — "in profit" is only claimed against TP1.
  const position =
    spot === null
      ? null
      : isLimit && !reached
        ? "waiting for pullback"
        : long
          ? spot >= plan.tp1
            ? "past tp1"
            : spot >= plan.entry
              ? "in profit"
              : spot <= plan.stop
                ? "invalidated"
                : "at entry"
          : spot <= plan.tp1
            ? "past tp1"
            : spot <= plan.entry
              ? "in profit"
              : spot >= plan.stop
                ? "invalidated"
                : "at entry";
  const positionTone = waiting
    ? "text-[var(--accent)]"
    : position === "past tp1"
      ? "text-[var(--bull)]"
      : position === "in profit"
        ? "text-[var(--bull)]"
        : position === "invalidated"
          ? "text-[var(--bear)]"
          : "text-[var(--accent)]";

  const riskPct = plan.entry ? (Math.abs(plan.entry - plan.stop) / plan.entry) * 100 : null;
  const sw = (level: number | null | undefined) =>
    level != null && plan.entry ? (Math.abs(level - plan.entry) / plan.entry) * 100 : null;
  const tp1Pct = sw(plan.tp1);
  const tp2Pct = sw(plan.tp2);
  const tp3Pct = sw(plan.tp3);
  const zone = plan.entryZone && plan.entryZone[0] !== plan.entryZone[1] ? plan.entryZone : null;
  const warning = plan.warnings && plan.warnings.length > 0 ? plan.warnings[0] : null;

  return (
    <div
      className={cn(
        "pointer-events-auto w-[252px] overflow-hidden rounded-[var(--d3-r)] border bg-[var(--d3-surface)]/95 shadow-[var(--shadow-2)] backdrop-blur-[8px]",
        long ? "border-[var(--bull)]/35" : "border-[var(--bear)]/35",
        className,
      )}
    >
      {/* side banner */}
      <div
        className={cn(
          "flex items-center gap-2 px-2.5 py-2",
          long
            ? "bg-gradient-to-r from-[var(--bull-soft)] to-transparent"
            : "bg-gradient-to-r from-[var(--bear-soft)] to-transparent",
        )}
      >
        <span
          className={cn(
            "grid h-7 w-7 shrink-0 place-items-center rounded-md",
            long ? "bg-[var(--bull-soft)] text-[var(--bull)]" : "bg-[var(--bear-soft)] text-[var(--bear)]",
          )}
        >
          <Arrow className="h-4 w-4" />
        </span>
        <span className="min-w-0 leading-none">
          <span className="flex items-center gap-1.5">
            <span
              className={cn(
                "font-display text-[16px] leading-none font-extrabold tracking-[0.01em]",
                long ? "text-[var(--bull)]" : "text-[var(--bear)]",
              )}
            >
              {plan.side}
            </span>
            <span
              className={cn(
                "rounded border px-1 py-[1px] font-mono text-[11px] font-semibold tracking-[0.1em] uppercase",
                isLimit
                  ? "border-[var(--accent)]/45 bg-[var(--accent-soft)] text-[var(--accent)]"
                  : "border-[var(--d3-line-2)] text-[var(--d3-text-3)]",
              )}
              title={
                isLimit
                  ? "Limit order: fills only when price trades back to the entry"
                  : "Market order: fills at the price when placed"
              }
            >
              {isLimit ? "limit" : "market"}
            </span>
          </span>
          <span className="mt-1 block font-mono text-[11px] tracking-[0.12em] text-[var(--d3-text-3)] uppercase">
            {plan.symbol} · {plan.timeframe}
          </span>
        </span>
        <span className="ml-auto shrink-0 text-right leading-none">
          <span className="block font-mono text-[11px] tracking-[0.14em] text-[var(--d3-text-3)] uppercase">r:r</span>
          <span className="mt-1 block font-mono text-[13px] font-semibold tabular-nums text-[var(--d3-text)]">
            1:{plan.rr}
          </span>
        </span>
      </div>

      <div className="space-y-2 px-2.5 py-2.5">
        <Row
          label={isLimit ? "limit entry" : "entry"}
          value={
            zone
              ? `${fmtPrice(zone[0], plan.digits)}–${fmtPrice(zone[1], plan.digits)}`
              : fmtPrice(plan.entry, plan.digits)
          }
          note={
            isLimit
              ? waiting && entryGapPct !== null
                ? `${Math.abs(entryGapPct).toFixed(2)}% away`
                : "at the limit — fill armed"
              : "at the market price"
          }
          tone="entry"
        />
        <Row label="stop" value={fmtPrice(plan.stop, plan.digits)} note={riskPct !== null ? `${riskPct.toFixed(2)}% risk` : null} tone="stop" />
        <Row label="tp 1" value={fmtPrice(plan.tp1, plan.digits)} note={tp1Pct !== null ? `+${tp1Pct.toFixed(2)}%` : null} tone="target" />
        <Row label="tp 2" value={fmtPrice(plan.tp2, plan.digits)} note={tp2Pct !== null ? `+${tp2Pct.toFixed(2)}%` : null} tone="target" />
        {plan.tp3 != null ? (
          <Row label="tp 3" value={fmtPrice(plan.tp3, plan.digits)} note={tp3Pct !== null ? `+${tp3Pct.toFixed(2)}%` : null} tone="target" />
        ) : null}
      </div>

      {plan.grade || typeof plan.strength === "number" || plan.tradeReady !== undefined ? (
        <div className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5 border-t border-[var(--d3-line)] px-2.5 py-1.5 font-mono text-[11px] tracking-[0.06em] uppercase">
          <span className="text-[var(--accent)]">{plan.engineLabel ?? "SABAY Engine v26.0"}</span>
          {plan.grade ? <span className="text-[var(--d3-text-2)]">grade {plan.grade}</span> : null}
          {typeof plan.strength === "number" ? (
            <span className="text-[var(--d3-text-2)]">{Math.round(plan.strength * 100)}%</span>
          ) : null}
          {plan.tradeReady === false ? <span className="text-[var(--warn)]">plan only</span> : null}
          {plan.tradeReady === true ? <span className="text-[var(--bull)]">trade ready</span> : null}
          {plan.confidence > 0 ? (
            <span className="ml-auto text-[var(--d3-text-3)]">{plan.confidence}% conf</span>
          ) : null}
        </div>
      ) : null}

      {warning ? (
        <p
          className="line-clamp-2 border-t border-[var(--d3-line)] px-2.5 py-1.5 text-[11px] leading-relaxed text-[var(--warn)]"
          title={warning}
        >
          {warning}
        </p>
      ) : null}

      {/* what price is doing against the plan, when the feed is live */}
      {position ? (
        <div className="flex items-center gap-1.5 border-t border-[var(--d3-line)] px-2.5 py-1.5">
          <TrendingUp className="h-3 w-3 shrink-0 text-[var(--d3-text-3)]" />
          <span className={cn("font-mono text-[11px] tracking-[0.06em] uppercase", positionTone)}>{position}</span>
          <span className="ml-auto font-mono text-[11px] tabular-nums text-[var(--d3-text-2)]">
            {spot !== null ? fmtPrice(spot, plan.digits) : "—"}
          </span>
        </div>
      ) : null}
    </div>
  );
}

/**
 * A read exists, but the desk has NOT published it as a trade-ready signal.
 *
 * Weak tiers (momentum, counter-trend, a pullback limit without the higher
 * timeframe, a gated setup outside its safety bands or below grade B) are plans,
 * not signals. Showing them with the same loud card as a real signal is how a
 * "wait for the pullback" note ends up read as an entry — so they get a quiet
 * amber card: no side banner, no R:R, no chart bands — the reason first, the
 * reference plan small underneath.
 */
export function PlanOnlyCard({
  plan,
  reason,
  grade,
  strength,
  quality,
  className,
}: {
  plan: {
    side: "LONG" | "SHORT";
    symbol: string;
    timeframe: string;
    entry: number;
    stop: number;
    tp1: number;
    tp2: number;
    tp3?: number | null;
    digits: number;
  };
  reason: string;
  grade?: string | null;
  strength?: number | null;
  quality?: "high" | "medium" | "low" | null;
  className?: string;
}) {
  const qualityLabel = quality === "high" ? "full gate" : quality === "medium" ? "partial gate" : "weak gate";
  return (
    <div
      className={cn(
        "pointer-events-auto w-[252px] overflow-hidden rounded-[var(--d3-r)] border border-[var(--accent)]/30 bg-[var(--d3-surface)]/95 shadow-[var(--shadow-2)] backdrop-blur-[8px]",
        className,
      )}
    >
      <div className="flex items-center gap-2 border-b border-[var(--d3-line)] px-2.5 py-2">
        <span className="grid h-7 w-7 shrink-0 place-items-center rounded-md bg-[var(--accent-soft)] text-[var(--accent)]">
          <Crosshair className="h-3.5 w-3.5" />
        </span>
        <span className="min-w-0 leading-tight">
          <span className="block font-mono text-[11px] tracking-[0.12em] text-[var(--accent)] uppercase">
            no trade-ready signal
          </span>
          <span className="mt-0.5 block font-mono text-[11px] leading-snug text-[var(--d3-text-3)]">
            {plan.symbol} · {plan.timeframe} · {qualityLabel}
            {grade ? ` · grade ${grade}` : ""}
            {typeof strength === "number" ? ` · ${Math.round(strength * 100)}/100` : ""}
          </span>
        </span>
      </div>
      <p className="line-clamp-3 px-2.5 py-2 text-[11px] leading-relaxed text-[var(--warn)]" title={reason}>
        {reason}
      </p>
      <div className="border-t border-[var(--d3-line)] px-2.5 py-1.5">
        <span className="block font-mono text-[11px] tracking-[0.12em] text-[var(--d3-text-3)] uppercase">
          Reference plan — not an entry
        </span>
        <span className="mt-0.5 block font-mono text-[11px] leading-relaxed tabular-nums text-[var(--d3-text-2)]">
          {plan.side} {fmtPrice(plan.entry, plan.digits)} · SL {fmtPrice(plan.stop, plan.digits)}
          <br />
          TP1 {fmtPrice(plan.tp1, plan.digits)} · TP2 {fmtPrice(plan.tp2, plan.digits)}
          {plan.tp3 != null ? ` · TP3 ${fmtPrice(plan.tp3, plan.digits)}` : ""}
        </span>
      </div>
    </div>
  );
}

/**
 * The desk refused to publish entries right now (news blackout, stop-out
 * cooldown, risk rejection). It says so plainly instead of showing a plan that
 * should not be taken.
 */
export function RefusedCard({
  title,
  reason,
  detail,
  className,
}: {
  title: string;
  reason: string;
  detail?: string | null;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "pointer-events-auto w-[252px] overflow-hidden rounded-[var(--d3-r)] border border-[var(--warn)]/35 bg-[var(--d3-surface)]/95 shadow-[var(--shadow-2)] backdrop-blur-[8px]",
        className,
      )}
    >
      <div className="flex items-center gap-2 border-b border-[var(--d3-line)] px-2.5 py-2">
        <span className="grid h-7 w-7 shrink-0 place-items-center rounded-md bg-[var(--warn)]/15 text-[var(--warn)]">
          <ShieldAlert className="h-3.5 w-3.5" />
        </span>
        <span className="min-w-0 leading-tight">
          <span className="block font-mono text-[11px] tracking-[0.12em] text-[var(--warn)] uppercase">
            no entries now
          </span>
          <span className="mt-0.5 block font-mono text-[11px] leading-snug text-[var(--d3-text-3)]">{title}</span>
        </span>
      </div>
      <p className="px-2.5 py-2 text-[11.5px] leading-relaxed text-[var(--d3-text-2)]">{reason}</p>
      {detail ? (
        <p className="border-t border-[var(--d3-line)] px-2.5 py-1.5 font-mono text-[11px] leading-relaxed text-[var(--d3-text-3)]">
          {detail}
        </p>
      ) : null}
    </div>
  );
}

/**
 * The chart before a read exists. It says what the desk is doing and what the
 * trader can press, instead of a bare "no position" that reads like a failure.
 */
export function NoPositionCard({ className, busy = false }: { className?: string; busy?: boolean }) {
  return (
    <div
      className={cn(
        "pointer-events-none flex w-[240px] items-center gap-2 rounded-[var(--d3-r)] border border-[var(--d3-line-2)] bg-[var(--d3-surface)]/85 px-2.5 py-2 backdrop-blur-[6px]",
        className,
      )}
    >
      <span className="grid h-7 w-7 place-items-center rounded-md bg-[var(--accent-soft)] text-[var(--accent)]">
        {busy ? <Radar className="h-3.5 w-3.5" /> : <Crosshair className="h-3.5 w-3.5" />}
      </span>
      <span className="leading-tight">
        <span className="block font-mono text-[11px] tracking-[0.14em] text-[var(--d3-text-2)] uppercase">
          {busy ? "reading the chart" : "no position"}
        </span>
        <span className="block font-mono text-[11px] text-[var(--d3-text-3)]">
          {busy ? "engines + one model call" : "press analyze for a read"}
        </span>
      </span>
    </div>
  );
}
