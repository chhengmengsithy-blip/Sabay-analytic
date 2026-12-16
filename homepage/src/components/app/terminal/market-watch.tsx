"use client";

/**
 * SABAY ANALYTICS — watchlist column.
 *
 * Plan row, portfolio, search, asset-class filters, then the watched symbols
 * with a 24h change bar. Numbers come from the live quote feed; when a symbol
 * has no quote the row prints a dash instead of a price.
 */

import { useMemo, useState } from "react";
import { ChevronRight, Search } from "lucide-react";
import { cn } from "@/lib/utils";
import { TradingViewLogo } from "@/components/app/terminal/tradingview-logo";
import { fmtChange, fmtPrice, type LiveQuote } from "@/lib/market";

export type WatchItem = {
  id: string;
  label: string;
  digits: number;
  session: string;
  klass: "Metals" | "Crypto" | "Forex" | "Energy" | "Index";
  glyph: string;
  note?: string;
};

const FILTERS = ["All", "Crypto", "FX", "Metals", "Energy"] as const;

export function MarketWatch({
  items,
  quotes,
  selected,
  onSelect,
  live,
  deskState,
  deskNote,
  signal,
}: {
  items: WatchItem[];
  quotes: Record<string, LiveQuote>;
  selected: string;
  onSelect: (id: string) => void;
  live: boolean;
  deskState: string;
  deskNote: string;
  signal: string;
}) {
  const [filter, setFilter] = useState<(typeof FILTERS)[number]>("All");
  const [query, setQuery] = useState("");

  const rows = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return items.filter((item) => {
      const inClass = filter === "All" || item.klass === filter;
      const inQuery = !needle || item.id.toLowerCase().includes(needle) || item.label.toLowerCase().includes(needle);
      return inClass && inQuery;
    });
  }, [items, filter, query]);

  return (
    <aside className="flex min-h-0 w-[196px] shrink-0 flex-col border-r border-[#fafafa]/[0.10] bg-[#17171b]">
      {/* search */}
      <div className="shrink-0 px-2.5 py-2">
        <label className="flex min-h-7 items-center gap-1.5 rounded-md border border-[#fafafa]/[0.10] bg-[#17171b] px-2 py-1.5">
          <Search className="h-3 w-3 text-[#a1a1aa]" />
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search symbol…"
            className="min-h-6 w-full bg-transparent font-mono text-[12px] text-[#c2c9d2] placeholder:text-[#aab3a7] focus:outline-none"
          />
        </label>

        {/* Wrap instead of scrolling: a hidden horizontal scroller on a 196px
            rail cut "Metals" mid-word with nothing to say the row continued. */}
        <div className="mt-2 flex flex-wrap gap-1 pb-[2px]">
          {FILTERS.map((option) => (
            <button
              key={option}
              type="button"
              onClick={() => setFilter(option)}
              className={cn(
                // min-h-6 keeps the chip on the 24px touch-target floor; at
                // py-[2px] it measured 23px tall, which is under WCAG 2.5.8.
                "inline-flex min-h-6 shrink-0 items-center rounded-full px-2 py-[2px] font-mono text-[11px] tracking-[0.04em] transition-colors",
                filter === option
                  ? "bg-[#e3af35] text-[#101013]"
                  : "border border-[#fafafa]/[0.12] text-[#a1a1aa] hover:border-[#e3af35]/40 hover:text-[#e4e9ef]",
              )}
            >
              {option}
            </button>
          ))}
        </div>
      </div>

      {/* watchlist */}
      <div className="flex shrink-0 items-center justify-between border-b border-[#fafafa]/[0.08] px-3 py-1.5">
        <span className="flex items-center gap-1.5 font-mono text-[11px] tracking-[0.18em] text-[#9aa6b5] uppercase">
          Market
          <span className={cn("h-1 w-1 rounded-full", live ? "bg-[#0ecb81]" : "bg-[#f6465d]")} />
        </span>
        <span className="font-mono text-[11px] tracking-[0.18em] text-[#9aa6b5] uppercase">24h</span>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
        {rows.map((item) => {
          const quote = quotes[item.id];
          const change = quote?.change_pct;
          const up = (change ?? 0) >= 0;
          const active = item.id === selected;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => onSelect(item.id)}
              className={cn(
                "group relative flex w-full items-center gap-2 px-2.5 py-[9px] text-left transition-colors",
                active ? "bg-[#fafafa]/[0.04]" : "hover:bg-[#fafafa]/[0.025]",
              )}
            >
              {active ? <span className="absolute inset-y-1.5 left-0 w-[2px] rounded-r bg-[#e3af35]" /> : null}

              <TradingViewLogo symbol={item.id} size={26} className="shrink-0 rounded-full" />

              <span className="min-w-0 flex-1">
                <span className="flex items-baseline gap-1">
                  <span
                    className={cn(
                      "font-mono text-[13px] font-medium tracking-[0.01em]",
                      active ? "text-[#fafafa]" : "text-[#d5dbd1]",
                    )}
                  >
                    {item.id}
                  </span>
                  {item.note ? (
                    <span className="rounded bg-[#f6465d]/12 px-1 font-mono text-[11px] tracking-[0.06em] text-[#f6465d] uppercase">
                      {item.note}
                    </span>
                  ) : null}
                </span>
                {/* The rail is ~75px of text width, so the session rides in the
                    tooltip and the readable name keeps the line. */}
                <span
                  title={`${item.label} · ${item.session}`}
                  className="mt-[1px] block truncate font-mono text-[11px] tracking-[0.02em] text-[#a1a1aa]"
                >
                  {item.label}
                </span>
              </span>

              <span className="shrink-0 text-right">
                <span className="block font-mono text-[12px] tabular-nums whitespace-nowrap text-[#d5dbd1]">
                  {quote ? fmtPrice(quote.price, item.digits) : "—"}
                </span>
                <span
                  className={cn(
                    "mt-[1px] inline-block rounded px-1 font-mono text-[11px] tabular-nums",
                    quote
                      ? up
                        ? "bg-[#0ecb81]/10 text-[#0ecb81]"
                        : "bg-[#f6465d]/10 text-[#f6465d]"
                      : "text-[#a1a1aa]",
                  )}
                >
                  {quote ? fmtChange(change) : "offline"}
                </span>
              </span>
            </button>
          );
        })}

        {!rows.length ? (
          <p className="px-3 py-6 text-center font-mono text-[12px] leading-relaxed tracking-[0.04em] text-[#a1a1aa]">
            Nothing matches that filter.
          </p>
        ) : null}
      </div>

    </aside>
  );
}

