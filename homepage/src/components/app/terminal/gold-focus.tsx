"use client";

import { useEffect, useState } from "react";

import { deskApi } from "@/lib/desk-api";
import { cn } from "@/lib/utils";

type GoldFocusData = Awaited<ReturnType<typeof deskApi.goldFocus>>;

/**
 * Gold focus: one line that reads XAUUSD across every published timeframe with
 * the same structural gate Terminal and Chart use. A trade-ready B+ row lights
 * up as the gold signal; otherwise the timeframe chips show the real grade and
 * the desk says it is waiting instead of pretending a plan is a trade.
 */
export function GoldFocus({
  timeframe,
  onPick,
}: {
  timeframe: string;
  onPick: (timeframe: string) => void;
}) {
  const [data, setData] = useState<GoldFocusData | null>(null);

  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        const body = await deskApi.goldFocus();
        if (alive) setData(body);
      } catch {
        /* the strip is optional; a failed poll keeps the last read */
      }
    };
    void load();
    const timer = setInterval(load, 20_000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, []);

  if (!data) return null;
  const best = data.best;

  return (
    <section
      aria-label="Gold focus"
      className="flex flex-nowrap items-center gap-x-3 gap-y-1.5 border-b border-[var(--line-1)] bg-[var(--deck-0)] px-3.5 py-2 font-mono text-[11px] text-[var(--text-3)]"
    >
      <span className="inline-flex shrink-0 items-center gap-1.5 rounded bg-[#f0b90b]/[0.12] px-2 py-[2px] tracking-[0.14em] text-[#f0b90b] uppercase">
        <span className="h-1.5 w-1.5 rounded-full bg-[#f0b90b]" aria-hidden />
        Gold focus
      </span>

      {best ? (
        <span
          className={cn(
            "inline-flex min-w-0 flex-wrap items-center gap-x-2 gap-y-0.5 rounded border px-2 py-[2px]",
            best.direction === "BUY"
              ? "border-[#0ecb81]/30 bg-[#0ecb81]/[0.08] text-[#0ecb81]"
              : "border-[#f6465d]/30 bg-[#f6465d]/[0.08] text-[#f6465d]",
          )}
          title={best.reason ?? undefined}
        >
          <span className="font-semibold tracking-[0.08em]">
            {best.direction} · {best.timeframe}
          </span>
          <span className="text-[#c2c9d2]">
            {best.grade ?? "—"} · {best.strength_score ?? "—"}/100 · entry {best.entry}
            {best.tp1 != null ? ` → TP1 ${best.tp1}` : ""}
          </span>
        </span>
      ) : (
        <span className="min-w-0 truncate text-[var(--text-3)]">
          No B+ trade-ready gold setup — waiting for a clean XAUUSD read.
        </span>
      )}

      {/* Every timeframe here is also a button in the header, so on a phone the
          chips were a second row of the same five options. They only show once
          there is room for both. */}
      <span className="ml-auto hidden shrink-0 items-center gap-1 lg:flex">
        {data.rows.map((row) => {
          const active = row.timeframe === timeframe;
          const ready = row.trade_ready;
          return (
            <button
              key={row.timeframe}
              type="button"
              onClick={() => onPick(row.timeframe)}
              aria-pressed={active}
              title={
                row.reason ??
                (ready
                  ? `${row.direction} ${row.timeframe} trade-ready ${row.grade ?? ""}`
                  : `${row.timeframe} plan only${row.grade ? ` · grade ${row.grade}` : ""}`)
              }
              className={cn(
                "rounded px-1.5 py-[2px] text-[10.5px] tabular-nums transition-colors",
                active
                  ? "bg-[#f2f5f9]/[0.12] text-[#f2f5f9]"
                  : "text-[#8d99a6] hover:bg-[#f2f5f9]/[0.06] hover:text-[#d5dbd1]",
                ready &&
                  (row.direction === "BUY"
                    ? "text-[#0ecb81] ring-1 ring-[#0ecb81]/35"
                    : "text-[#f6465d] ring-1 ring-[#f6465d]/35"),
              )}
            >
              {row.timeframe}
              {ready ? (row.direction === "BUY" ? " ▲" : " ▼") : row.grade ? ` ${row.grade}` : ""}
            </button>
          );
        })}
      </span>
    </section>
  );
}
