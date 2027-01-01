"use client";

/**
 * The Overview.
 *
 * What it is deliberately NOT: a feed. Published signals live on /signals —
 * the book is that page's whole job, and repeating six of them here made two
 * pages say the same thing.
 *
 * What it is: one desk opening sheet, read top to bottom.
 *
 *   1. a greeting and today's date — not the section name the top bar already
 *      spells out;
 *   2. the now band — session clock, next high-impact release, your day;
 *   3. the market board — every quote as a ruled sheet cell with its mark,
 *      its price, its change and a 0-centred ruler so magnitude compares
 *      across six very different instruments;
 *   4. the two things a reader actually came for — the newest cards and the
 *      honest record — each with a real empty state rather than a row of zeros;
 *   5. desk pulse (what the engine reads on each instrument right now) beside
 *      the four actions that lead somewhere.
 *
 * Every colour here is a token (--d3-*, --accent, --bull, --bear, --info,
 * --violet) so the paper theme needs no bridge rules for this page.
 */

import { useEffect, useState, type ReactNode } from "react";
import Link from "next/link";
import {
  ArrowRight, ArrowUpRight, Bell, CircleCheck, CircleMinus, CircleX, Flame, Radar, ScanLine, ShieldCheck, Target,
} from "lucide-react";

import { Async } from "@/components/app/async";
import { NowBand } from "@/components/app/overview/now-band";
import { DeskBrief } from "@/components/app/overview/desk-brief";
import { Empty, Meter, PageHead, Panel, SectionTitle } from "@/components/app/ui";
import { PairMark } from "@/components/brand/pair";
import { Holly } from "@/components/festive/holly";
import { deskApi, type Card, type TrackRecord } from "@/lib/desk-api";
import { fmtChange, fmtPrice, useLiveMarket, type LiveQuote } from "@/lib/market";
import { useApi } from "@/lib/use-api";
import { cn, formatPrice } from "@/lib/utils";

/* ── shared bits ───────────────────────────────────────────────────── */

/**
 * The record payload already carries the cumulative equity curve and the
 * per-symbol breakdown; the generated `TrackRecord` type has not declared them
 * yet, so they are read through this narrow extension instead of `any`.
 */
type RecordDetail = TrackRecord & {
  equity?: number[];
  by_symbol?: Array<{ symbol: string; trades: number; wins: number; total_r: number }>;
};

type Tone = "neutral" | "gold" | "bull" | "bear";

/** A compact uppercase tag. Smaller than `Badge` because rows hold three. */
function Tag({ children, tone = "neutral" }: { children: ReactNode; tone?: Tone }) {
  const styles: Record<Tone, string> = {
    neutral: "border-[var(--d3-line-2)] text-[var(--d3-text-2)]",
    gold: "border-[var(--accent)]/35 bg-[var(--accent-soft)] text-[var(--accent)]",
    bull: "border-[var(--bull)]/35 bg-[var(--bull-soft)] text-[var(--bull)]",
    bear: "border-[var(--bear)]/35 bg-[var(--bear-soft)] text-[var(--bear)]",
  };
  return (
    <span
      className={cn(
        "inline-flex shrink-0 items-center rounded-[5px] border px-1.5 py-[2px] font-mono text-[11px] leading-none font-medium tracking-[0.06em] uppercase",
        styles[tone],
      )}
    >
      {children}
    </span>
  );
}

/** Panel header for the padding-less ruled panels below. */
function Head({ title, right }: { title: string; right?: ReactNode }) {
  return (
    <div className="px-5 pt-5 sm:px-6">
      <SectionTitle right={right}>{title}</SectionTitle>
    </div>
  );
}

/** "More →" link used in panel headers. */
function MoreLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Link
      href={href}
      className="d3-focus group inline-flex items-center gap-1 text-[13px] text-[var(--d3-text-3)] transition-colors hover:text-[var(--accent)]"
    >
      {children}
      <ArrowUpRight className="h-3 w-3 transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5" />
    </Link>
  );
}

/* ── market board ──────────────────────────────────────────────────── */

/** 2.5% covers half the ruler; anything larger simply pins at the end. */
const RULER_FULL = 2.5;

function QuoteCell({ quote, isMover }: { quote: LiveQuote; isMover: boolean }) {
  const up = quote.change_pct >= 0;
  const tone = up ? "var(--bull)" : "var(--bear)";
  const half = Math.min(100, (Math.abs(quote.change_pct) / RULER_FULL) * 100) / 2;
  const delayed = quote.data_status && quote.data_status !== "LIVE" ? quote.data_status.toLowerCase() : null;

  return (
    <div
      title={quote.note}
      className="group relative bg-[var(--d3-surface)] px-4 py-3.5 transition-colors hover:bg-[var(--d3-surface-2)]"
    >
      {isMover ? (
        <span
          aria-hidden
          className="absolute inset-x-0 top-0 h-[2px]"
          style={{ background: "linear-gradient(90deg, transparent, var(--accent), transparent)" }}
        />
      ) : null}

      <div className="flex items-center gap-2">
        <PairMark symbol={quote.symbol} size={22} />
        <span className="truncate font-mono text-[13px] font-semibold tracking-[-0.01em] text-[var(--d3-text)]">
          {quote.symbol}
        </span>
        {isMover ? (
          <span className="ml-auto inline-flex items-center gap-1 font-mono text-[11px] tracking-[0.1em] text-[var(--accent)] uppercase">
            <Flame aria-hidden className="h-2.5 w-2.5" /> top
          </span>
        ) : delayed ? (
          <span className="ml-auto font-mono text-[11px] tracking-[0.1em] text-[var(--warn)] uppercase">{delayed}</span>
        ) : null}
      </div>

      <p className="mt-1.5 truncate text-[11px] text-[var(--d3-text-3)]">{quote.label}</p>

      <p className="d3-num mt-1.5 text-[19px] leading-none font-semibold">
        {fmtPrice(quote.price, quote.digits)}
      </p>

      <div className="mt-3 flex items-center justify-between gap-2">
        <span className="font-mono text-[12px] font-medium tabular-nums" style={{ color: tone }}>
          {fmtChange(quote.change_pct)}
        </span>
        {/* 0-centred ruler: the centre tick is the previous close, so a −4%
            and a +0.4% can be compared by eye without reading either number. */}
        <span aria-hidden className="relative h-[5px] w-[92px] shrink-0 rounded-full bg-[var(--d3-line)]">
          <span className="absolute inset-y-0 left-1/2 w-px bg-[var(--d3-line-2)]" />
          <span
            className="absolute inset-y-0 rounded-full"
            style={{
              background: tone,
              left: up ? "50%" : `calc(50% - ${half}%)`,
              width: `${half}%`,
            }}
          />
        </span>
      </div>
    </div>
  );
}

function MarketBoard() {
  const market = useLiveMarket();
  const quotes = market.order.map((symbol) => market.quotes[symbol]).filter(Boolean);
  const mover = (() => {
    const live = quotes.filter((q) => Number.isFinite(q.change_pct));
    if (live.length === 0) return null;
    return live.reduce((best, q) => (Math.abs(q.change_pct) > Math.abs(best.change_pct) ? q : best));
  })();
  const asOf = market.updatedAt
    ? new Date(market.updatedAt).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false })
    : null;

  return (
    <Panel className="p-0">
      <Head
        title="Market"
        right={
          <span className="flex items-center gap-3">
            {asOf ? (
              <span className="hidden font-mono text-[11px] text-[var(--d3-text-3)] tabular-nums sm:inline">
                as of {asOf}
              </span>
            ) : null}
            <span
              className={cn(
                "flex items-center gap-1.5 rounded-full border px-2.5 py-[3px] font-mono text-[11px] tracking-[0.12em] uppercase",
                market.live
                  ? "border-[var(--bull)]/30 bg-[var(--bull-soft)] text-[var(--bull)]"
                  : "border-[var(--warn)]/30 bg-[var(--warn-soft)] text-[var(--warn)]",
              )}
            >
              <span className="h-1.5 w-1.5 rounded-full bg-current" />
              {market.live ? "live" : "offline"}
            </span>
          </span>
        }
      />

      {quotes.length === 0 ? (
        <div className="px-5 pb-4 sm:px-6">
          <div className="flex items-center gap-3 rounded-xl border border-dashed border-[var(--d3-line-2)] px-4 py-4">
            <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl border border-[var(--d3-line)] text-[var(--d3-text-3)]">
              <Radar className="h-4 w-4" />
            </span>
            <div className="min-w-0">
              <p className="text-[14px] text-[var(--d3-text-2)]">The market feed has not answered yet.</p>
              <p className="mt-0.5 text-[12px] text-[var(--d3-text-3)]">
                It reconnects on its own — the desk keeps working meanwhile.
              </p>
            </div>
          </div>
        </div>
      ) : (
        <div className="mt-1 grid grid-cols-2 gap-px border-t border-[var(--d3-line)] bg-[var(--d3-line)] lg:grid-cols-4">
          {quotes.map((quote) => (
            <QuoteCell
              key={quote.symbol}
              quote={quote}
              isMover={mover?.symbol === quote.symbol && Math.abs(quote.change_pct) > 0.05}
            />
          ))}
          {/* The cell that completes the grid is the way in. */}
          <Link
            href="/dashboard/terminal"
            className="d3-focus group relative flex flex-col justify-between gap-3 overflow-hidden bg-[linear-gradient(135deg,color-mix(in_srgb,var(--accent)_10%,var(--d3-surface)),var(--d3-surface)_58%)] px-4 py-3.5 transition-colors hover:bg-[var(--d3-surface-2)]"
          >
            <span
              aria-hidden
              className="pointer-events-none absolute -top-10 -right-8 h-28 w-28 rounded-full opacity-50 blur-2xl transition-opacity group-hover:opacity-90"
              style={{ background: "radial-gradient(circle, color-mix(in srgb, var(--accent) 30%, transparent), transparent 68%)" }}
            />
            <span className="relative flex items-center justify-between">
              <span className="grid h-7 w-7 place-items-center rounded-lg border border-[var(--accent)]/35 bg-[var(--accent-soft)] text-[var(--accent)]">
                <ScanLine className="h-3.5 w-3.5" />
              </span>
              <span className="inline-flex items-center gap-1 rounded-md border border-[var(--d3-line)] px-1.5 py-[2px] font-mono text-[11px] tracking-[0.08em] text-[var(--d3-text-3)] uppercase transition-colors group-hover:border-[var(--accent)]/40 group-hover:text-[var(--accent)]">
                terminal
                <ArrowRight className="h-2.5 w-2.5 transition-transform group-hover:translate-x-0.5" />
              </span>
            </span>
            <span className="relative">
              <span className="block text-[13.5px] font-semibold text-[var(--d3-text)]">Read a chart</span>
              <span className="mt-0.5 block text-[11.5px] leading-snug text-[var(--d3-text-3)]">
                Seven instruments, every timeframe, one card.
              </span>
            </span>
          </Link>
        </div>
      )}
    </Panel>
  );
}

/* ── latest cards ──────────────────────────────────────────────────── */

const KIND_TONE: Record<Card["kind"], Tone> = {
  TRADE_NOW: "gold",
  PLAN: "gold",
  RESTING: "neutral",
  REFUSED: "bear",
};

const KIND_LABEL: Record<Card["kind"], string> = {
  TRADE_NOW: "trade now",
  PLAN: "plan",
  RESTING: "resting",
  REFUSED: "refused",
};

function entryDigits(value: number): number {
  return value < 10 ? 4 : 2;
}

function LatestCards({ cards }: { cards: ReturnType<typeof useApi<{ cards: Card[]; count: number }>> }) {
  return (
    <Panel className="p-0">
      <Head title="Latest cards" right={<MoreLink href="/dashboard/terminal">New read</MoreLink>} />
      <div className="border-t border-[var(--d3-line)]">
        <Async query={cards}>
          {(data) =>
            data.cards.length === 0 ? (
              <div className="p-5 sm:p-6">
                <Empty>
                  No cards yet. Open the terminal, pick an instrument and press <b className="text-[var(--d3-text)]">Analyze</b>.
                </Empty>
              </div>
            ) : (
              <ul className="divide-y divide-[var(--d3-line)]">
                {data.cards.map((card) => {
                  const buy = card.direction === "BUY";
                  const secondary = card.refused
                    ? (card.refusal_reason ?? "the card did not pass the checks")
                    : `${card.factors.met} of ${card.factors.total} checks · ${card.conviction.toLowerCase()} conviction`;
                  return (
                    <li key={card.id}>
                      <Link
                        href="/dashboard/terminal"
                        className="d3-focus group flex items-center gap-3 px-5 py-3.5 transition-colors hover:bg-[var(--d3-surface-2)] sm:gap-4 sm:px-6"
                      >
                        <span
                          aria-hidden
                          className="h-9 w-[3px] shrink-0 rounded-full"
                          style={{ background: buy ? "var(--bull)" : "var(--bear)" }}
                        />
                        <PairMark symbol={card.symbol} size={26} />
                        <span className="min-w-0 flex-1">
                          <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
                            <span className="font-mono text-[14px] font-semibold tracking-[-0.01em] text-[var(--d3-text)]">
                              {card.symbol}
                            </span>
                            <span className="font-mono text-[11px] text-[var(--d3-text-3)]">{card.timeframe}</span>
                            <Tag tone={card.refused ? "bear" : KIND_TONE[card.kind]}>
                              {card.refused ? "refused" : KIND_LABEL[card.kind]}
                            </Tag>
                            {card.refused ? null : <Tag tone={buy ? "bull" : "bear"}>{card.direction}</Tag>}
                          </span>
                          <span className="mt-1 block truncate text-[12px] text-[var(--d3-text-3)]">{secondary}</span>
                        </span>
                        <span className="shrink-0 text-right">
                          {card.refused ? (
                            <span className="text-[12px] text-[var(--d3-text-3)]">not published</span>
                          ) : (
                            <>
                              <span className="block font-mono text-[14px] font-semibold tabular-nums text-[var(--d3-text)]">
                                {formatPrice(card.entry, entryDigits(card.entry))}
                              </span>
                              <span className="mt-0.5 block font-mono text-[11px] text-[var(--d3-text-3)]">
                                R:R {card.rr.toFixed(1)}
                              </span>
                            </>
                          )}
                        </span>
                        <ArrowUpRight
                          aria-hidden
                          className="hidden h-3.5 w-3.5 shrink-0 text-[var(--d3-text-3)] transition-all group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-[var(--accent)] sm:block"
                        />
                      </Link>
                    </li>
                  );
                })}
              </ul>
            )
          }
        </Async>
      </div>
    </Panel>
  );
}

/* ── record ────────────────────────────────────────────────────────── */

/** Area chart of cumulative R — one path, one wash, no chart library. */
function EquityArea({ equity }: { equity: number[] }) {
  const points = equity.filter((v) => Number.isFinite(v));
  if (points.length < 2) return null;
  const w = 100;
  const h = 40;
  const min = Math.min(...points);
  const max = Math.max(...points);
  const span = max - min || 1;
  const step = w / (points.length - 1);
  const xy = points.map((v, i) => [i * step, h - 4 - ((v - min) / span) * (h - 8)] as const);
  const line = xy.map(([x, y], i) => `${i === 0 ? "M" : "L"}${x.toFixed(2)},${y.toFixed(2)}`).join(" ");
  const area = `${line} L${w},${h} L0,${h} Z`;
  const up = points[points.length - 1] >= points[0];
  const stroke = up ? "var(--bull)" : "var(--bear)";
  return (
    <svg viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" className="h-12 w-full" role="img" aria-label={`Equity curve over ${points.length} closed results`}>
      <path d={area} fill={stroke} fillOpacity={0.1} />
      <path d={line} fill="none" stroke={stroke} strokeWidth={1.6} strokeLinejoin="round" strokeLinecap="round" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

function RecordBody({ data }: { data: RecordDetail }) {
  if (data.closed_results === 0) {
    const needed = data.break_even_at_rr.needed_win_rate;
    return (
      <div>
        <p className="text-[14px] font-medium text-[var(--d3-text)]">Nothing graded in this window yet.</p>
        <p className="mt-1 max-w-[52ch] text-[13px] leading-relaxed text-[var(--d3-text-3)]">
          The record starts with the first closed card. A target reached before the stop is a win; a minute that
          touches both counts as the stop.
        </p>

        {/* The break-even line is knowable before a single trade closes, so the
            empty state teaches it instead of printing three zeros. */}
        <div className="mt-5 rounded-xl border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-4 py-3.5">
          <div className="flex items-baseline justify-between gap-2">
            <span className="d3-label text-[11px]">Break-even at R:R {data.break_even_at_rr.rr}</span>
            <span className="font-mono text-[12px] tabular-nums text-[var(--d3-text-2)]">
              {needed}% wins needed
            </span>
          </div>
          {/* No fill: there are no results to fill it with. The tick is the
              line a win rate has to clear, and it is knowable before the first
              card closes. */}
          <div className="relative mt-3.5 h-1.5 rounded-full bg-[var(--d3-line)]">
            <span
              className="absolute inset-y-0 left-0 rounded-full"
              style={{ width: `${needed}%`, background: "color-mix(in srgb, var(--accent) 16%, transparent)" }}
            />
            <span
              className="absolute -top-[4px] h-[14px] w-[2px] rounded-full bg-[var(--accent)]"
              style={{ left: `calc(${needed}% - 1px)` }}
            />
          </div>
          <div className="mt-1.5 flex justify-between font-mono text-[11px] text-[var(--d3-text-3)]">
            <span>0%</span>
            <span>50%</span>
            <span>100%</span>
          </div>
        </div>

        {/* The grading rule, written once: every closed card lands in exactly
            one of these buckets, and the losses stay on the record. */}
        <div className="mt-4 grid gap-2 sm:grid-cols-3">
          {[
            { icon: CircleCheck, tint: "var(--bull)", title: "Target first", body: "A target reached before the stop grades a win at that R." },
            { icon: CircleX, tint: "var(--bear)", title: "Stop first", body: "A stop touched before any target grades the full −1R loss." },
            { icon: CircleMinus, tint: "var(--d3-text-3)", title: "Same minute or expiry", body: "Ambiguous bars count as the stop; expiry closes at the mark." },
          ].map((rule) => (
            <div
              key={rule.title}
              className="rounded-xl border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-3.5 py-3"
            >
              <p className="flex items-center gap-2 text-[12.5px] font-medium text-[var(--d3-text)]">
                <rule.icon aria-hidden className="h-3.5 w-3.5 shrink-0" style={{ color: rule.tint }} />
                {rule.title}
              </p>
              <p className="mt-1 text-[11.5px] leading-relaxed text-[var(--d3-text-3)]">{rule.body}</p>
            </div>
          ))}
        </div>

        <p className="mt-3 flex flex-wrap gap-x-4 gap-y-1 font-mono text-[11px] text-[var(--d3-text-3)]">
          <span>pending {data.pending ?? 0}</span>
          <span>unfilled {data.unfilled ?? 0}</span>
          <span>undecidable {data.undecidable ?? 0}</span>
        </p>
      </div>
    );
  }

  const bySymbol = data.by_symbol ?? [];
  const equity = data.equity ?? [];
  const maxAbsR = Math.max(1, ...bySymbol.map((row) => Math.abs(row.total_r)));
  const lastR = equity[equity.length - 1];

  return (
    <div>
      <div className="grid grid-cols-3 gap-px overflow-hidden rounded-xl border border-[var(--d3-line)] bg-[var(--d3-line)]">
        {[
          { k: "Closed", v: String(data.closed_results), tone: "var(--d3-text)" },
          { k: "Win rate", v: `${data.win_rate}%`, tone: data.above_break_even ? "var(--bull)" : "var(--bear)" },
          { k: "Expectancy", v: `${data.expectancy_r} R`, tone: "var(--accent)" },
        ].map((cell) => (
          <div key={cell.k} className="bg-[var(--d3-surface-2)] px-2 py-3 text-center">
            <p className="d3-label text-[11px] tracking-[0.08em]">{cell.k}</p>
            <p className="d3-num mt-1 text-[1.3rem] font-bold" style={{ color: cell.tone }}>
              {cell.v}
            </p>
          </div>
        ))}
      </div>

      {equity.length >= 2 ? (() => {
        // Drawdown is read straight off the cumulative R curve; the best and
        // worst steps come from its per-trade deltas.
        let peak = equity[0];
        let drawdown = 0;
        let best = 0;
        let worst = 0;
        for (let i = 1; i < equity.length; i++) {
          peak = Math.max(peak, equity[i]);
          drawdown = Math.min(drawdown, equity[i] - peak);
          const step = equity[i] - equity[i - 1];
          best = Math.max(best, step);
          worst = Math.min(worst, step);
        }
        return (
          <div className="mt-3 rounded-xl border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-4 pt-3 pb-2">
            <div className="flex items-center justify-between text-[12px] text-[var(--d3-text-3)]">
              <span className="d3-label text-[11px]">Equity · R</span>
              <span className="font-mono tabular-nums text-[var(--d3-text-2)]">
                {lastR >= 0 ? "+" : ""}
                {lastR.toFixed(2)} R
              </span>
            </div>
            <EquityArea equity={equity} />
            <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1.5 border-t border-[var(--d3-line)] py-2.5 font-mono text-[11px] text-[var(--d3-text-3)] tabular-nums">
              <span>
                max drawdown <span className="text-[var(--d3-text-2)]">{drawdown === 0 ? "0.00" : drawdown.toFixed(2)} R</span>
              </span>
              <span>
                best trade <span style={{ color: "var(--bull)" }}>+{best.toFixed(2)} R</span>
              </span>
              <span>
                worst trade <span style={{ color: "var(--bear)" }}>{worst.toFixed(2)} R</span>
              </span>
            </div>
          </div>
        );
      })() : null}

      <div className="mt-4">
        <div className="flex justify-between text-[12px] text-[var(--d3-text-3)]">
          <span>Win rate vs break-even</span>
          <span className="font-mono tabular-nums">
            {data.win_rate}% / {data.break_even_actual.needed_win_rate}%
          </span>
        </div>
        <div className="mt-1.5">
          <Meter value={data.win_rate} max={100} tone={data.above_break_even ? "bull" : "bear"} />
        </div>
      </div>

      {bySymbol.length > 0 ? (
        <div className="mt-4 border-t border-[var(--d3-line)] pt-4">
          <p className="d3-label text-[11px]">Where the R came from</p>
          <div className="mt-2.5 flex flex-col gap-2">
            {bySymbol
              .slice()
              .sort((a, b) => Math.abs(b.total_r) - Math.abs(a.total_r))
              .slice(0, 6)
              .map((row) => {
                const won = row.total_r >= 0;
                return (
                  <div key={row.symbol} className="flex items-center gap-2.5">
                    <span className="w-[4.5rem] shrink-0 font-mono text-[12px] font-semibold text-[var(--d3-text)]">
                      {row.symbol}
                    </span>
                    <span className="relative h-1.5 flex-1 overflow-hidden rounded-full bg-[var(--d3-line)]">
                      <span
                        className="absolute inset-y-0 left-0 rounded-full"
                        style={{
                          width: `${(Math.abs(row.total_r) / maxAbsR) * 100}%`,
                          background: won ? "var(--bull)" : "var(--bear)",
                          opacity: 0.75,
                        }}
                      />
                    </span>
                    <span
                      className="w-[4.2rem] shrink-0 text-right font-mono text-[12px] tabular-nums"
                      style={{ color: won ? "var(--bull)" : "var(--bear)" }}
                    >
                      {won ? "+" : ""}
                      {row.total_r.toFixed(2)} R
                    </span>
                  </div>
                );
              })}
          </div>
        </div>
      ) : null}

      <p className="mt-3 text-[12px] leading-relaxed text-[var(--d3-text-3)]">
        Pending {data.pending ?? 0} · unfilled {data.unfilled ?? 0} · undecidable {data.undecidable ?? 0}.
      </p>
    </div>
  );
}

function RecordPanel({ record }: { record: ReturnType<typeof useApi<TrackRecord>> }) {
  return (
    <Panel className="p-0">
      <Head title="Record · 30 days" right={<MoreLink href="/dashboard/track-record">Full record</MoreLink>} />
      <div className="border-t border-[var(--d3-line)] p-5 sm:p-6">
        <Async query={record}>{(data) => <RecordBody data={data} />}</Async>
      </div>
    </Panel>
  );
}

/* ── desk pulse ────────────────────────────────────────────────────── */

type PulsePayload = Awaited<ReturnType<typeof deskApi.pulse>>;

function biasTone(bias: string): Tone {
  const b = bias.toLowerCase();
  if (b === "up" || b === "bullish") return "bull";
  if (b === "down" || b === "bearish") return "bear";
  return "neutral";
}

function PulsePanel({ pulse }: { pulse: ReturnType<typeof useApi<PulsePayload>> }) {
  const updated = pulse.data?.updated_at
    ? new Date(pulse.data.updated_at).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false })
    : null;

  return (
    <Panel className="p-0">
      <Head
        title="Desk pulse"
        right={
          updated ? (
            <span className="font-mono text-[11px] text-[var(--d3-text-3)] tabular-nums">updated {updated}</span>
          ) : undefined
        }
      />
      <div className="border-t border-[var(--d3-line)]">
        <Async query={pulse}>
          {(data) =>
            data.symbols.length === 0 ? (
              <div className="p-5 sm:p-6">
                <Empty>The engine has no trend read to show yet.</Empty>
              </div>
            ) : (
              <ul className="divide-y divide-[var(--d3-line)]">
                {data.symbols.map((row) => (
                  <li key={row.symbol} className="flex items-center gap-3 px-5 py-[11px] sm:px-6">
                    <PairMark symbol={row.symbol} size={22} />
                    <span className="w-[4.6rem] shrink-0 font-mono text-[13px] font-semibold text-[var(--d3-text)]">
                      {row.symbol}
                    </span>
                    <Tag tone={biasTone(row.bias)}>{row.bias}</Tag>
                    <span className="min-w-0 flex-1 truncate text-[12px] text-[var(--d3-text-3)]" title={row.factors}>
                      {row.factors}
                    </span>
                    <span className="shrink-0 font-mono text-[11.5px] tabular-nums text-[var(--d3-text-2)]">
                      <span className="text-[var(--d3-text-3)]">key</span> {fmtPrice(row.key_level, row.key_level < 10 ? 4 : 2)}
                    </span>
                  </li>
                ))}
              </ul>
            )
          }
        </Async>
      </div>
      <p className="border-t border-[var(--d3-line)] px-5 py-3 text-[11.5px] text-[var(--d3-text-3)] sm:px-6">
        {pulse.data?.note || "Trend context, not an entry signal."} <span className="text-[var(--d3-text-3)]">Key</span> is the level that would flip the read.
      </p>
    </Panel>
  );
}

/* ── quick actions ─────────────────────────────────────────────────── */

const QUICK = [
  { href: "/dashboard/terminal", label: "Analyze a chart", hint: "One card, one direction", icon: Target, color: "var(--accent)", soft: "var(--accent-soft)" },
  { href: "/dashboard/signals", label: "Desk feed", hint: "Every published setup", icon: Radar, color: "var(--bull)", soft: "var(--bull-soft)" },
  { href: "/dashboard/chart-analyzer", label: "Read a screenshot", hint: "Vision + engine card", icon: ScanLine, color: "var(--info)", soft: "var(--info-soft)" },
  { href: "/dashboard/alerts", label: "Price alerts", hint: "Pinged when price arrives", icon: Bell, color: "var(--violet)", soft: "var(--violet-soft)" },
] as const;

function QuickActions() {
  return (
    <Panel className="flex h-full flex-col">
      <SectionTitle>Quick actions</SectionTitle>
      <div className="grid gap-2 sm:grid-cols-2">
        {QUICK.map((item) => (
          <Link
            key={item.href}
            href={item.href}
            className="d3-focus group flex flex-col rounded-xl border border-[var(--d3-line)] bg-[var(--d3-surface-2)] p-3.5 transition-colors hover:border-[var(--accent)]/45"
          >
            <span className="flex items-start justify-between">
              <span
                className="grid h-8 w-8 place-items-center rounded-lg"
                style={{ background: item.soft, color: item.color }}
              >
                <item.icon className="h-4 w-4" />
              </span>
              <ArrowUpRight
                aria-hidden
                className="h-3.5 w-3.5 text-[var(--d3-text-3)] transition-all group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-[var(--accent)]"
              />
            </span>
            <span className="mt-3 block text-[13.5px] leading-snug font-medium text-[var(--d3-text)]">{item.label}</span>
            <span className="mt-0.5 block text-[12px] leading-snug text-[var(--d3-text-3)]">{item.hint}</span>
          </Link>
        ))}
      </div>
      <div className="mt-auto flex items-start gap-2.5 rounded-xl border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-3.5 py-3">
        <ShieldCheck aria-hidden className="mt-[1px] h-3.5 w-3.5 shrink-0 text-[var(--bull)]" />
        <p className="text-[12px] leading-relaxed text-[var(--d3-text-2)]">
          No card is published without a stop. The desk never places orders for you.
        </p>
      </div>
    </Panel>
  );
}

/* ── page ──────────────────────────────────────────────────────────── */

function SignInCard({ onRetry, message }: { onRetry: () => void; message: string }) {
  return (
    <Panel className="mx-auto w-full max-w-[560px] text-center">
      <span className="mx-auto grid h-11 w-11 place-items-center rounded-xl border border-[var(--d3-line)] text-[var(--d3-text-3)]">
        <ShieldCheck className="h-5 w-5" />
      </span>
      <h2 className="d3-h2 mt-4 text-[17px]">Sign in to open your desk</h2>
      <p className="mx-auto mt-1.5 max-w-[42ch] text-[13px] leading-relaxed text-[var(--d3-text-3)]">{message}</p>
      <div className="mt-5 flex items-center justify-center gap-2">
        <Link href="/login" className="deck-cta">
          Sign in
        </Link>
        <button type="button" onClick={onRetry} className="d3-btn">
          Retry
        </button>
      </div>
    </Panel>
  );
}

export default function DashboardPage() {
  const me = useApi(() => deskApi.me(), []);
  const cards = useApi(() => deskApi.cards(4), []);
  const record = useApi(() => deskApi.trackRecord("30d"), []);
  const pulse = useApi(() => deskApi.pulse(), []);

  // Greeting and date come from the visitor's clock, so they are set after
  // mount: server and first client render agree on the fallback.
  const [when, setWhen] = useState<{ greeting: string; date: string } | null>(null);
  useEffect(() => {
    const d = new Date();
    const h = d.getHours();
    setWhen({
      greeting: h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening",
      date: d.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" }),
    });
  }, []);

  const name = me.data?.user.name?.trim().split(/\s+/)[0] ?? null;
  const signedOut = Boolean(me.error && me.error.toLowerCase().includes("sign in"));

  return (
    <div className="space-y-5">
      <PageHead
        eyebrow={
          when ? (
            <span className="inline-flex items-center gap-1.5">
              {when.date}
              <Holly className="h-3.5 w-3.5" />
            </span>
          ) : (
            "Overview"
          )
        }
        title={when && name ? `${when.greeting}, ${name}.` : "Your desk"}
        sub="Live prices, the newest cards and the honest record. Every number on this page comes from the desk API — nothing is pre-filled."
        right={
          <div className="flex flex-wrap items-center gap-2">
            <Link href="/dashboard/chart-analyzer" className="d3-btn">
              <ScanLine className="h-3.5 w-3.5" />
              Read chart
            </Link>
            <Link href="/dashboard/terminal" className="deck-cta">
              <Radar className="h-3.5 w-3.5" />
              Open terminal
            </Link>
          </div>
        }
      />

      {signedOut ? (
        <SignInCard onRetry={me.reload} message={me.error ?? ""} />
      ) : (
        <>
          <NowBand me={me.data} />

          <MarketBoard />

          <DeskBrief />

          <div className="grid gap-4 lg:grid-cols-[1.08fr_0.92fr]">
            <LatestCards cards={cards} />
            <RecordPanel record={record} />
          </div>

          <div className="grid gap-4 lg:grid-cols-[1.08fr_0.92fr]">
            <PulsePanel pulse={pulse} />
            <QuickActions />
          </div>
        </>
      )}
    </div>
  );
}
