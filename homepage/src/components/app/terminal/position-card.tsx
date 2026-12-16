"use client";

/**
 * The open plan, shown where a trader looks: on the chart.
 *
 * Rendered only when the desk actually has a tradeable read, so an empty chart
 * never carries a decorative card. Every level here comes from the same
 * `reasoning.decision` the engines produced — nothing is recomputed and nothing
 * is invented. The one live input is the spot price, used only to say where price
 * currently sits against the plan (below entry, past TP1, …), never to move a level.
 */

import { ArrowDownRight, ArrowUpRight, Crosshair, Radar, ShieldAlert, Target, TrendingUp } from "lucide-react";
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
  rr: number;
  confidence: number;
  digits: number;
  /** Last traded price, when the feed has one. Used for progress only. */
  spot?: number | null;
  /** Entry style from the card engine: market, resting limit, or plan only. */
  orderKind?: "TRADE_NOW" | "RESTING" | "PLAN" | null;
  /** Limit band, when the engine armed a resting order instead of a market fill. */
  entryZone?: [number, number] | null;
};

function Row({
  label,
  value,
  tone,
}: {
  label: string;
  value: string;
  tone: "entry" | "stop" | "target";
}) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <span className="font-mono text-[11px] tracking-[0.16em] text-[#71717a] uppercase">{label}</span>
      <span
        className={cn(
          "font-mono text-[14px] leading-none font-semibold tabular-nums",
          tone === "entry" ? "text-[#fafafa]" : tone === "stop" ? "text-[#f6465d]" : "text-[#0ecb81]",
        )}
      >
        {value}
      </span>
    </div>
  );
}

export function PositionCard({ plan, className }: { plan: PositionPlan; className?: string }) {
  const long = plan.side === "LONG";
  const Arrow = long ? ArrowUpRight : ArrowDownRight;
  const risk = Math.abs(plan.entry - plan.stop);
  const reward = Math.abs(plan.tp1 - plan.entry);
  const riskPct = plan.entry ? (risk / plan.entry) * 100 : 0;
  const rewardPct = plan.entry ? (reward / plan.entry) * 100 : 0;

  // Where price sits against the plan. 0 = at the stop, 1 = at TP1 — the same
  // reading on a long and on a short.
  const spot = typeof plan.spot === "number" && Number.isFinite(plan.spot) ? plan.spot : null;
  const travelled =
    spot !== null && risk + reward > 0
      ? Math.max(0, Math.min(1, Math.abs(spot - plan.stop) / (risk + reward)))
      : null;
  const position =
    spot === null
      ? null
      : long
        ? spot >= plan.tp1
          ? "past tp1"
          : spot >= plan.entry
            ? "in profit"
            : spot <= plan.stop
              ? "invalidated"
              : "below entry"
        : spot <= plan.tp1
          ? "past tp1"
          : spot <= plan.entry
            ? "in profit"
            : spot >= plan.stop
              ? "invalidated"
              : "above entry";
  const positionTone =
    position === "past tp1"
      ? "text-[#0ecb81]"
      : position === "in profit"
        ? "text-[#7fe8c4]"
        : position === "invalidated"
          ? "text-[#f6465d]"
          : "text-[#e3af35]";

  return (
    <div
      className={cn(
        "pointer-events-none w-[262px] overflow-hidden rounded-xl border backdrop-blur-[7px]",
        long
          ? "border-[#0ecb81]/35 bg-[#101013]/[0.9] shadow-[0_18px_44px_-18px_rgba(53,199,154,0.5)]"
          : "border-[#f6465d]/35 bg-[#130a0b]/[0.9] shadow-[0_18px_44px_-18px_rgba(240,101,111,0.5)]",
        className,
      )}
    >
      {/* side banner */}
      <div
        className={cn(
          "flex items-center gap-2 px-2.5 py-2",
          long
            ? "bg-gradient-to-r from-[#0ecb81]/20 to-transparent"
            : "bg-gradient-to-r from-[#f6465d]/20 to-transparent",
        )}
      >
        <span
          className={cn(
            "grid h-7 w-7 place-items-center rounded-md",
            long ? "bg-[#0ecb81]/20 text-[#0ecb81]" : "bg-[#f6465d]/20 text-[#f6465d]",
          )}
        >
          <Arrow className="h-4 w-4" />
        </span>
        <span className="leading-none">
          <span
            className={cn(
              "block font-display text-[16px] leading-none font-extrabold tracking-[0.01em]",
              long ? "text-[#0ecb81]" : "text-[#f6465d]",
            )}
          >
            {plan.side}
          </span>
          <span className="mt-1 block font-mono text-[11px] tracking-[0.14em] text-[#a1a1aa] uppercase">
            {plan.orderKind === "RESTING" ? "limit · " : plan.orderKind === "TRADE_NOW" ? "market · " : ""}
            {plan.symbol} · {plan.timeframe}
          </span>
        </span>
        <span className="ml-auto text-right leading-none">
          <span className="block font-mono text-[11px] tracking-[0.14em] text-[#71717a] uppercase">r:r</span>
          <span className="mt-1 block font-mono text-[13px] font-semibold tabular-nums text-[#fafafa]">
            1:{plan.rr}
          </span>
        </span>
      </div>

      <div className="space-y-1.5 px-2.5 py-2">
        <Row
          label={plan.entryZone ? "limit entry" : "entry"}
          value={
            plan.entryZone
              ? `${fmtPrice(plan.entryZone[0], plan.digits)}–${fmtPrice(plan.entryZone[1], plan.digits)}`
              : fmtPrice(plan.entry, plan.digits)
          }
          tone="entry"
        />
        <Row label="stop" value={fmtPrice(plan.stop, plan.digits)} tone="stop" />
        <Row label="tp 1" value={fmtPrice(plan.tp1, plan.digits)} tone="target" />
        <Row label="tp 2" value={fmtPrice(plan.tp2, plan.digits)} tone="target" />
      </div>

      {/* risk / reward bar, with a tick for where price is right now */}
      <div className="px-2.5 pb-2">
        <div className="relative flex h-[3px] overflow-hidden rounded-full bg-[#fafafa]/[0.08]">
          <span className="h-full bg-[#f6465d]/70" style={{ width: `${(risk / (risk + reward || 1)) * 100}%` }} />
          <span className="h-full flex-1 bg-[#0ecb81]/70" />
          {travelled !== null ? (
            <span
              aria-hidden
              className="absolute top-1/2 h-[7px] w-[2px] -translate-x-1/2 -translate-y-1/2 rounded-full bg-[#fafafa]"
              style={{ left: `${travelled * 100}%` }}
            />
          ) : null}
        </div>
        <div className="mt-1 flex items-center justify-between font-mono text-[11px] text-[#71717a]">
          <span>risk {riskPct.toFixed(2)}%</span>
          <span>target {rewardPct.toFixed(2)}%</span>
        </div>
      </div>

      {/* what price is doing against the plan, when the feed is live */}
      {position ? (
        <div className="flex items-center gap-1.5 border-t border-[#fafafa]/[0.07] px-2.5 py-1.5">
          <TrendingUp className="h-3 w-3 shrink-0 text-[#71717a]" />
          <span className={cn("font-mono text-[11px] tracking-[0.08em] uppercase", positionTone)}>{position}</span>
          <span className="ml-auto font-mono text-[11px] tabular-nums text-[#9aa6b5]">
            {spot !== null ? fmtPrice(spot, plan.digits) : "—"}
          </span>
        </div>
      ) : null}

      {/* confidence */}
      <div className="flex items-center gap-2 border-t border-[#fafafa]/[0.07] px-2.5 py-1.5">
        <Target className="h-3 w-3 shrink-0 text-[#71717a]" />
        <span className="font-mono text-[11px] tracking-[0.1em] text-[#71717a] uppercase">confidence</span>
        <span className="ml-auto flex items-center gap-1">
          <span className="block h-[3px] w-[54px] overflow-hidden rounded-full bg-[#fafafa]/[0.10]">
            <span
              className={cn("block h-full", long ? "bg-[#0ecb81]" : "bg-[#f6465d]")}
              style={{ width: `${Math.max(4, Math.min(100, plan.confidence))}%` }}
            />
          </span>
          <span className="font-mono text-[12px] tabular-nums text-[#c2c9d2]">{plan.confidence}%</span>
        </span>
      </div>

      <div className="flex items-center gap-1 border-t border-[#fafafa]/[0.07] px-2.5 py-1">
        <ShieldAlert className="h-2.5 w-2.5 shrink-0 text-[#e3af35]" />
        <span className="truncate font-mono text-[11px] text-[#71717a]">
          invalidates at <span className="text-[#e3af35]">{fmtPrice(plan.stop, plan.digits)}</span>
        </span>
      </div>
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
        "pointer-events-none flex w-[262px] items-center gap-2 rounded-xl border border-[#fafafa]/[0.12] bg-[#151a22]/[0.85] px-2.5 py-2 backdrop-blur-[6px]",
        className,
      )}
    >
      <span className="grid h-7 w-7 place-items-center rounded-md bg-[#e3af35]/[0.12] text-[#e3af35]">
        {busy ? <Radar className="h-3.5 w-3.5" /> : <Crosshair className="h-3.5 w-3.5" />}
      </span>
      <span className="leading-tight">
        <span className="block font-mono text-[11px] tracking-[0.14em] text-[#a1a1aa] uppercase">
          {busy ? "reading the chart" : "no position"}
        </span>
        <span className="block font-mono text-[11px] text-[#6f7a6c]">
          {busy ? "engines + one model call" : "press analyze for a read"}
        </span>
      </span>
    </div>
  );
}
