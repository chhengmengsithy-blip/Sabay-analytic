"use client";

import { useState } from "react";
import { ArrowDownRight, ArrowUpRight, ChevronDown, Minus, ShieldCheck, ShieldAlert } from "lucide-react";
import { cn } from "@/lib/utils";
import { fmtPrice } from "@/lib/market";

type Levels = {
  direction: "BUY" | "SELL";
  entry: number;
  stop: number;
  tp1: number;
  tp2: number;
  rr_tp1: number | null;
  rr_tp2: number | null;
  source?: string;
  factors?: { met: number; total: number };
  reasoning?: string;
  /** MARKET: enter at the price now. LIMIT: wait for the pullback. */
  order_type?: "MARKET" | "LIMIT";
  entry_vs_price_pct?: number | null;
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
    .map((sentence) => (sentence.length > 190 ? `${sentence.slice(0, 187).trimEnd()}…` : sentence))
    .slice(0, max);
}

function Points({ text, max = 3 }: { text?: string | null; max?: number }) {
  const points = toPoints(text, max);
  if (!points.length) return null;
  return (
    <ul className="space-y-1.5">
      {points.map((point) => (
        <li key={point} className="flex gap-2 text-[14px] leading-relaxed text-[#b3bbaf]">
          <span className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-[#5C6055]" />
          <span>{point}</span>
        </li>
      ))}
    </ul>
  );
}

/** Everything behind the verdict, folded away until asked for. */
function More({ label, children }: { label: string; children: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="border-t border-[#fafafa]/[0.07]">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        className="flex w-full items-center gap-1.5 px-1 py-2 font-mono text-[12px] tracking-[0.08em] text-[#71717a] uppercase hover:text-[#b3bbaf]"
      >
        <ChevronDown className={cn("h-3 w-3 transition-transform", open && "rotate-180")} />
        {label}
      </button>
      {open ? <div className="pb-2">{children}</div> : null}
    </div>
  );
}

function LevelCell({
  label,
  value,
  tone,
  reward,
}: {
  label: string;
  value: number | null;
  tone?: "entry" | "stop" | "target";
  /** R:R to this level, printed under the price so the target carries its own price. */
  reward?: number | null;
}) {
  return (
    <div
      className={cn(
        "rounded-lg border px-2.5 py-2",
        tone === "entry"
          ? "border-[#fafafa]/[0.14] bg-[#fafafa]/[0.04]"
          : tone === "stop"
            ? "border-[#f6465d]/25 bg-[#f6465d]/[0.05]"
            : "border-[#0ecb81]/22 bg-[#0ecb81]/[0.05]",
      )}
    >
      <p className="d3-label text-[12px]">{label}</p>
      <p className="d3-num mt-1 text-[1.02rem] text-[#f4f6f2]">
        {value === null || value === undefined ? "—" : fmtPrice(value, 2)}
      </p>
      {reward !== undefined ? (
        <p className="mt-0.5 font-mono text-[11px] tracking-[0.04em] text-[#0ecb81]" title="reward to risk at this target">
          {reward === null ? "R:R —" : `R:R 1:${reward}`}
        </p>
      ) : null}
    </div>
  );
}

/** The verdict, in one glance: side, four levels, and whether HTF agrees. */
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
  const tone = signal ? (isBuy ? "bull" : "bear") : "flat";
  const agreement = htf?.agreement ?? "unknown";

  return (
    <div
      className={cn(
        "relative overflow-hidden rounded-xl border p-3.5",
        tone === "bull"
          ? "border-[#0ecb81]/28 bg-gradient-to-br from-[#0ecb81]/[0.09] to-transparent"
          : tone === "bear"
            ? "border-[#f6465d]/28 bg-gradient-to-br from-[#f6465d]/[0.09] to-transparent"
            : "border-[#fafafa]/[0.12] bg-[#101013]",
      )}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span
          className={cn(
            "inline-flex items-center gap-1 rounded-md px-2 py-1 font-mono text-[13px] font-semibold tracking-[0.06em]",
            tone === "bull"
              ? "bg-[#0ecb81]/15 text-[#4bd3a6]"
              : tone === "bear"
                ? "bg-[#f6465d]/15 text-[#f4757e]"
                : "bg-[#fafafa]/[0.06] text-[#b3bbaf]",
          )}
        >
          {signal ? (
            isBuy ? (
              <ArrowUpRight className="h-3.5 w-3.5" />
            ) : (
              <ArrowDownRight className="h-3.5 w-3.5" />
            )
          ) : (
            <Minus className="h-3.5 w-3.5" />
          )}
          {signal
            ? signal.order_type === "LIMIT"
              ? `${signal.direction} LIMIT`
              : `${signal.direction} NOW`
            : "NO TRADE"}
        </span>

        <span className="font-mono text-[12px] tracking-[0.1em] text-[#71717a] uppercase">
          {signal
            ? signal.order_type === "LIMIT"
              ? "wait for the pullback"
              : "enter at the price"
            : tidy(decision ?? "no setup")}
        </span>

        {confidence !== null && confidence !== undefined ? (
          <span className="font-mono text-[12px] text-[#71717a]">{Math.round(confidence * 100)}% confidence</span>
        ) : null}

        {htf?.available ? (
          <span
            className={cn(
              "ml-auto inline-flex items-center gap-1 rounded border px-1.5 py-[1px] font-mono text-[12px] tracking-[0.06em] uppercase",
              agreement === "confirms"
                ? "border-[#0ecb81]/35 text-[#4bd3a6]"
                : agreement === "conflicts"
                  ? "border-[#f6465d]/35 text-[#f4757e]"
                  : "border-[#fafafa]/15 text-[#a1a1aa]",
            )}
            title={`${htf.timeframe} read: ${htf.decision ?? "—"}`}
          >
            {agreement === "confirms" ? (
              <ShieldCheck className="h-3 w-3" />
            ) : agreement === "conflicts" ? (
              <ShieldAlert className="h-3 w-3" />
            ) : (
              <Minus className="h-3 w-3" />
            )}
            {htf.timeframe} {agreement === "confirms" ? "confirms" : agreement === "conflicts" ? "conflicts" : "neutral"}
          </span>
        ) : null}
      </div>

      {signal ? (
        <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
          <LevelCell label="Entry" value={signal.entry} tone="entry" />
          <LevelCell label="Stop" value={signal.stop} tone="stop" />
          <LevelCell label="TP1" value={signal.tp1} tone="target" reward={signal.rr_tp1} />
          <LevelCell label="TP2" value={signal.tp2} tone="target" reward={signal.rr_tp2} />
        </div>
      ) : null}

      {signal && signal.order_type === "LIMIT" && typeof signal.entry_vs_price_pct === "number" ? (
        <p className="mt-2 font-mono text-[12px] text-[#d8bd86]">
          the limit sits {Math.abs(signal.entry_vs_price_pct).toFixed(2)}%{" "}
          {signal.entry_vs_price_pct < 0 ? "below" : "above"} the price — a market order here would pay that away
        </p>
      ) : null}

      {signal ? (
        <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[12px] text-[#71717a]">
          <span>
            R:R 1:{signal.rr_tp1 ?? "—"} / 1:{signal.rr_tp2 ?? "—"}
          </span>
          {signal.factors ? (
            <>
              <span>·</span>
              <span>
                {signal.factors.met}/{signal.factors.total} checks
              </span>
            </>
          ) : null}
          {signal.source ? (
            <>
              <span>·</span>
              <span>{signal.source}</span>
            </>
          ) : null}
        </div>
      ) : null}

      {!signal ? (
        <p className="mt-2.5 text-[14px] leading-relaxed text-[#ff9f43]">
          {withheld ??
            noSetupReason ??
            "No setup met the desk's threshold on this chart. Waiting is a decision, not a failure."}
        </p>
      ) : null}

      {/* The desk publishes the engine's plan. When the agents would rather wait,
          that is worth one line, not a second contradicting card. */}
      {signal && agentsDecision === "NO_SETUP" ? (
        <p className="mt-2 rounded-md border border-[#ff9f43]/20 bg-[#ff9f43]/[0.05] px-2.5 py-1.5 text-[13px] leading-relaxed text-[#d8bd86]">
          <span className="font-mono text-[12px] tracking-[0.1em] uppercase">Agents would wait</span>
          {agentsReason ? ` — ${toPoints(agentsReason, 1)[0] ?? agentsReason.slice(0, 160)}` : ""}
        </p>
      ) : null}
    </div>
  );
}

/** The three reasons behind a verdict, with the rest one click away. */
export function WhyThisTrade({ reasoning, extra }: { reasoning?: string | null; extra?: string | null }) {
  const points = toPoints(reasoning, 3);
  const rest = toPoints(extra, 3);
  if (!points.length && !rest.length) return null;
  return (
    <div className="mt-2 rounded-lg border border-[#fafafa]/[0.08] bg-[#fafafa]/[0.02] px-3 py-2">
      <p className="font-mono text-[12px] tracking-[0.12em] text-[#71717a] uppercase">Why</p>
      <div className="mt-1.5">
        <Points text={reasoning} max={3} />
      </div>
      {rest.length ? (
        <More label="more detail">
          <Points text={extra} max={4} />
        </More>
      ) : null}
    </div>
  );
}

export { Points, More };
