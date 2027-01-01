"use client";

/**
 * Pair mark — the instrument logo inside a small desk token, with an optional
 * status dot (win / loss / open / waiting). Used by My Trades and Track record
 * so every row and card names its market the same way.
 */

import { TradingViewLogo } from "@/components/app/terminal/tradingview-logo";
import { cn } from "@/lib/utils";

type Status = "win" | "loss" | "open" | "waiting" | "idle";

const DOT: Record<Status, string> = {
  win: "var(--bull)",
  loss: "var(--bear)",
  open: "var(--accent)",
  waiting: "var(--d3-text-3)",
  idle: "var(--d3-text-3)",
};

export function PairMark({
  symbol,
  size = 28,
  status,
  className,
}: {
  symbol: string;
  size?: number;
  status?: Status;
  className?: string;
}) {
  const inner = Math.max(14, size - 10);
  return (
    <span
      className={cn(
        "relative inline-flex shrink-0 items-center justify-center rounded-full border border-[var(--d3-line-2)] bg-[var(--d3-surface-2)]",
        className,
      )}
      style={{ width: size, height: size }}
      aria-hidden
    >
      <TradingViewLogo symbol={symbol} size={inner} />
      {status ? (
        <span
          className="absolute -right-[1px] -bottom-[1px] rounded-full border-2 border-[var(--d3-surface)]"
          style={{ width: Math.max(8, Math.round(size * 0.3)), height: Math.max(8, Math.round(size * 0.3)), background: DOT[status] }}
        />
      ) : null}
    </span>
  );
}
