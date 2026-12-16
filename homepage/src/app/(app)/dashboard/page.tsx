"use client";

import Link from "next/link";
import {
  Activity, ArrowUpRight, Bell, BookOpen, Gauge, LineChart, Radar, ScanLine,
  ShieldCheck, Sparkles, Target, Zap,
} from "lucide-react";

import { Async } from "@/components/app/async";
import { Reveal } from "@/components/app/reveal";
import { Badge, Empty, Meter, Panel, SectionTitle } from "@/components/app/ui";
import { SourceChip } from "@/components/app/data-status";
import { deskApi, type SignalRow } from "@/lib/desk-api";
import { fmtChange, fmtPrice, useLiveMarket } from "@/lib/market";
import { useSmdiQuotes } from "@/lib/use-smdi-quotes";
import { useApi } from "@/lib/use-api";
import { cn, formatPrice } from "@/lib/utils";

/* One accent per family, used on every tile and chip below so the page reads
   as one palette rather than ten ad-hoc colours. */
const TONE = {
  gold: { chip: "bg-[#e3af35]/[0.14] text-[#eec163]", ring: "hover:border-[#e3af35]/45", value: "text-[#eec163]" },
  jade: { chip: "bg-[#0ecb81]/[0.14] text-[#25dca0]", ring: "hover:border-[#0ecb81]/45", value: "text-[#25dca0]" },
  rose: { chip: "bg-[#f6465d]/[0.14] text-[#ff6b7d]", ring: "hover:border-[#f6465d]/45", value: "text-[#ff6b7d]" },
  info: { chip: "bg-[#4aa3ff]/[0.14] text-[#6db5ff]", ring: "hover:border-[#4aa3ff]/45", value: "text-[#6db5ff]" },
  violet: { chip: "bg-[#a06bff]/[0.14] text-[#b48aff]", ring: "hover:border-[#a06bff]/45", value: "text-[#b48aff]" },
  neutral: { chip: "bg-[#fafafa]/[0.07] text-[#a6b1bd]", ring: "hover:border-[#fafafa]/30", value: "text-[#fafafa]" },
} as const;
type Tone = keyof typeof TONE;

/* A stat tile: icon chip + label + value. Used for the plan strip and the
   quota meters so both read as the same family. */
function Tile({
  icon: Icon, label, value, hint, tone = "neutral", href, children,
}: {
  icon: typeof Radar; label: string; value: React.ReactNode; hint?: string;
  tone?: Tone; href?: string; children?: React.ReactNode;
}) {
  const t = TONE[tone];
  const body = (
    <div className={cn("d3-card-quiet flex h-full flex-col justify-between gap-2 p-4 transition-colors", t.ring)}>
      <div className="flex items-center gap-2">
        <span className={cn("grid h-7 w-7 shrink-0 place-items-center rounded-lg", t.chip)}>
          <Icon className="h-3.5 w-3.5" />
        </span>
        <p className="d3-label text-[12px]">{label}</p>
      </div>
      <div>
        <p className={cn("font-display text-[1.35rem] leading-tight font-bold tracking-[-0.02em]", tone === "neutral" ? "text-[#fafafa]" : t.value)}>
          {value}
        </p>
        {hint ? <p className="d3-small mt-1 text-[13px]">{hint}</p> : null}
        {children}
      </div>
    </div>
  );
  return href ? (
    <Link href={href} className="block">{body}</Link>
  ) : body;
}

/* Lifecycle → badge colour. A closed loser must not wear a green badge. */
function stateTone(state: string): Tone {
  const s = state.toUpperCase();
  if (s === "ACTIVE" || s === "FILLED") return "jade";
  if (s.startsWith("TP") || s === "WIN") return "gold";
  if (s === "STOPPED" || s === "LOSS" || s === "STOPPED_OUT") return "rose";
  return "neutral";
}

const QUICK = [
  { href: "/terminal", label: "Analyze a chart", hint: "One card, one direction", icon: Target, tone: "gold" as Tone },
  { href: "/signals", label: "Desk feed", hint: "Every published setup", icon: Activity, tone: "jade" as Tone },
  { href: "/chart-analyzer", label: "Read a screenshot", hint: "Vision + engine card", icon: ScanLine, tone: "info" as Tone },
  { href: "/alerts", label: "Price alerts", hint: "Pinged when price arrives", icon: Bell, tone: "violet" as Tone },
];

export default function DashboardPage() {
  const me = useApi(() => deskApi.me(), []);
  const cards = useApi(() => deskApi.cards(6), []);
  const signals = useApi(() => deskApi.signals(6), []);
  const record = useApi(() => deskApi.trackRecord("30d"), []);
  const market = useLiveMarket();
  const quotes = market.order.map((symbol) => market.quotes[symbol]).slice(0, 6);
  // SMDI knows where each price comes from, and whether a closed bar exists at
  // all. The tape below is the legacy feed; this is its provenance beside it.
  const smdi = useSmdiQuotes(quotes.map((q) => q.symbol));

  return (
    <div className="space-y-6">
      {/* Same frame as the sidebar reference: a quiet title, one line of
          context, and the actions pinned to the title baseline. */}
      <header className="app-enter flex flex-col gap-4 border-b border-[#fafafa]/[0.08] pb-5 lg:flex-row lg:items-center lg:justify-between">
        <div className="min-w-0">
          <h1 className="deck-ink-1 font-display text-[22px] leading-tight font-semibold tracking-[-0.02em]">
            Dashboard
          </h1>
          <p className="deck-ink-3 mt-1.5 max-w-[68ch] text-[13px] leading-relaxed">
            Live prices, the latest cards and the honest record — every number comes from the desk API.
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2.5">
          <Link
            href="/terminal"
            className="inline-flex items-center gap-1.5 rounded-lg bg-gradient-to-b from-[#f2c14e] to-[#e3af35] px-3.5 py-2 text-[13px] font-semibold text-[#1a1d23] transition-transform hover:-translate-y-px"
          >
            <Radar className="h-3.5 w-3.5" /> Open terminal
          </Link>
        </div>
      </header>

      {/* ── plan strip ─────────────────────────────────────────────── */}
      <Reveal>
      <Async query={me}>
        {(data) => (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Tile icon={Sparkles} label="Plan" value={<span className="capitalize">{data.user.plan}</span>} tone="gold" />
            <Tile icon={ShieldCheck} label="Signed in as" value={<span className="text-[1rem] leading-snug">{data.user.name}</span>} hint={data.user.email} tone="info" />
            <Tile
              icon={Gauge}
              label="Analyzer reads"
              value={data.usage.analyzer.limit === 0 ? "—" : `${data.usage.analyzer.left} left`}
              hint={data.usage.analyzer.limit === 0 ? "Not on your plan" : `${data.usage.analyzer.used} used today`}
              tone="violet"
            >
              {data.usage.analyzer.limit > 0 ? (
                <div className="mt-1.5">
                  <Meter value={data.usage.analyzer.used} max={data.usage.analyzer.limit} tone="gold" />
                </div>
              ) : null}
            </Tile>
            <Tile icon={Zap} label="Next step" value="Read the chart" hint="Open the terminal and press Analyze" tone="jade" href="/terminal" />
          </div>
        )}
      </Async>

      </Reveal>
      {/* ── market tape ────────────────────────────────────────────── */}
      <Reveal delay={80}>
      <Panel>
        <SectionTitle
          right={
            <span
              className={cn(
                "flex items-center gap-1.5 rounded-full border px-2 py-[2px] font-mono text-[11px] tracking-[0.1em] uppercase",
                market.live ? "border-[#0ecb81]/30 bg-[#0ecb81]/[0.08] text-[#25dca0]" : "border-[#ff9f43]/30 bg-[#ff9f43]/[0.08] text-[#ff9f43]",
              )}
            >
              <span className="h-1.5 w-1.5 rounded-full bg-current" />
              {market.live ? "live" : "offline"}
            </span>
          }
        >
          Market
        </SectionTitle>
        {/* Six across only when each card can hold a provider chip whole:
            at 1024-1280 six columns left ~77px and the chip clipped. */}
        {quotes.length === 0 ? (
          <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-[#fafafa]/[0.12] px-4 py-8 text-center">
            <span className="grid h-9 w-9 place-items-center rounded-xl bg-[#ff9f43]/[0.12] text-[#ff9f43]">
              <Radar className="h-4 w-4" />
            </span>
            <p className="text-[14px] text-[#c2c9d2]">The market feed has not answered yet.</p>
            <p className="text-[13px] text-[#a1a1aa]">
              It reconnects on its own — open the terminal meanwhile, the desk keeps working.
            </p>
            <Link href="/terminal" className="mt-1 inline-flex items-center gap-1.5 text-[13px] text-[#eec163] hover:underline">
              Open terminal <ArrowUpRight className="h-3 w-3" />
            </Link>
          </div>
        ) : (
          <div className="grid gap-2 sm:grid-cols-3 2xl:grid-cols-6">
            {quotes.map((quote) => {
              const up = quote.change_pct >= 0;
              return (
                <div
                  key={quote.symbol}
                  className="group rounded-xl border border-[#fafafa]/[0.08] bg-[#fafafa]/[0.02] px-3 py-2.5 transition-colors hover:border-[#e3af35]/40"
                >
                  <p className="font-mono text-[13px] text-[#b9c2d4]">{quote.symbol}</p>
                  <p className="mt-1 font-mono text-[15px] font-semibold text-[#fafafa]">{fmtPrice(quote.price, quote.digits)}</p>
                  <p className="mt-0.5">
                    <span
                      className={cn(
                        "rounded px-1 py-[1px] font-mono text-[12px] tabular-nums",
                        up ? "bg-[#0ecb81]/[0.12] text-[#25dca0]" : "bg-[#f6465d]/[0.12] text-[#ff6b7d]",
                      )}
                    >
                      {fmtChange(quote.change_pct)}
                    </span>
                  </p>
                  <div className="mt-1.5 flex flex-wrap items-center gap-1">
                    {smdi[quote.symbol]?.price !== null && smdi[quote.symbol] ? (
                      <SourceChip
                        label={smdi[quote.symbol].badge.label}
                        tone={smdi[quote.symbol].badge.tone}
                        title={smdi[quote.symbol].badge.title}
                      />
                    ) : (
                      <SourceChip
                        label={quote.provider}
                        tone="partial"
                        title={`Older desk feed (${quote.ticker}), not the streaming layer. ${
                          smdi[quote.symbol]?.detail ?? `SMDI has no provider for ${quote.symbol}.`
                        }`}
                      />
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </Panel>

      </Reveal>
      <Reveal delay={120}>
      <div className="grid gap-4 lg:grid-cols-[1.15fr_1fr]">
        {/* ── latest cards ─────────────────────────────────────────── */}
        <Panel>
          <SectionTitle right={<Link href="/signals" className="nav-link inline-flex items-center gap-1 text-[14px]">All signals <ArrowUpRight className="h-3 w-3" /></Link>}>
            Latest cards
          </SectionTitle>
          <Async query={cards}>
            {(data) =>
              data.cards.length === 0 ? (
                <Empty>No cards yet. Press Analyze in the terminal to get the first one.</Empty>
              ) : (
                <div className="space-y-1.5">
                  {data.cards.map((card) => {
                    const buy = card.direction === "BUY";
                    return (
                      <Link
                        key={card.id}
                        href="/terminal"
                        className={cn(
                          "flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#fafafa]/[0.07] bg-[#fafafa]/[0.02] py-2.5 pl-3 pr-3 transition-colors hover:border-[#e3af35]/40",
                          buy ? "border-l-2 border-l-[#0ecb81]/60" : "border-l-2 border-l-[#f6465d]/60",
                        )}
                      >
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono text-[14px] font-semibold text-[#fafafa]">{card.symbol}</span>
                          <span className="font-mono text-[12px] text-[#71717a]">{card.timeframe}</span>
                          <Badge tone={card.kind === "TRADE_NOW" ? "jade" : card.kind === "REFUSED" ? "bear" : "gold"}>
                            {card.kind.replace("_", " ")}
                          </Badge>
                          <Badge tone={buy ? "bull" : "bear"}>{card.direction}</Badge>
                        </div>
                        <span className="font-mono text-[13px] tabular-nums text-[#9aa6b5]">
                          {card.refused ? card.refusal_reason ?? "refused" : `${formatPrice(card.entry, 2)} · R:R ${card.rr}`}
                        </span>
                      </Link>
                    );
                  })}
                </div>
              )
            }
          </Async>
        </Panel>

        {/* ── track record ─────────────────────────────────────────── */}
        <Panel>
          {/* This panel is the track record, not the feed, so its link goes to
              the book and uses the same arrow treatment as the card feed above. */}
          <SectionTitle
            right={
              <Link href="/signals" className="nav-link inline-flex items-center gap-1 text-[14px]">
                Full record <ArrowUpRight className="h-3 w-3" />
              </Link>
            }
          >
            Record · 30 days
          </SectionTitle>
          <Async query={record}>
            {(data) => (
              <>
                <div className="grid grid-cols-3 gap-px overflow-hidden rounded-xl border border-[#fafafa]/[0.08] bg-[#fafafa]/[0.06]">
                  {[
                    ["Closed", String(data.closed_results), "text-[#fafafa]"],
                    ["Win rate", data.closed_results ? `${data.win_rate}%` : "—", data.above_break_even ? "text-[#25dca0]" : "text-[#ff6b7d]"],
                    ["Expectancy", data.expectancy_r === null || data.expectancy_r === undefined ? "—" : `${data.expectancy_r} R`, "text-[#eec163]"],
                  ].map(([k, v, c]) => (
                    <div key={k} className="bg-[#101013] px-2 py-3 text-center">
                      <p className="d3-label text-[11px] tracking-[0.08em]">{k}</p>
                      <p className={cn("d3-num mt-1 text-[1.35rem] font-bold", c)}>{v}</p>
                    </div>
                  ))}
                </div>
                <div className="mt-3">
                  <div className="flex justify-between text-[13px] text-[#9aa6b5]">
                    <span>Win rate vs break-even</span>
                    <span className="font-mono">
                      {data.win_rate}% / {data.break_even_actual.needed_win_rate}%
                    </span>
                  </div>
                  <div className="mt-1">
                    <Meter value={data.win_rate} max={100} tone={data.above_break_even ? "bull" : "bear"} />
                  </div>
                </div>
                <p className="mt-2 text-[13px] leading-relaxed text-[#a1a1aa]">
                  Unfilled {data.unfilled ?? 0} · pending {data.pending ?? 0} · undecidable {data.undecidable}. A target reached
                  before the stop is a win; a minute that touches both counts as the stop.
                </p>
              </>
            )}
          </Async>
        </Panel>
      </div>

      </Reveal>
      <Reveal delay={160}>
      <div className="grid gap-4 lg:grid-cols-[1fr_320px]">
        {/* ── desk feed ────────────────────────────────────────────── */}
        <Panel>
          <SectionTitle right={<Link href="/signals" className="nav-link inline-flex items-center gap-1 text-[14px]">Open the book <ArrowUpRight className="h-3 w-3" /></Link>}>
            Desk feed
          </SectionTitle>
          <Async query={signals}>
            {(data) =>
              data.signals.length === 0 ? (
                <Empty>No published setups yet. The book fills as the desk reads the market.</Empty>
              ) : (
                <div className="space-y-1.5">
                  {data.signals.slice(0, 6).map((s: SignalRow) => (
                    <div
                      key={s.id}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#fafafa]/[0.07] bg-[#fafafa]/[0.02] px-3 py-2.5"
                    >
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-[14px] font-semibold text-[#fafafa]">{s.symbol}</span>
                        <span className="font-mono text-[12px] text-[#71717a]">{s.timeframe}</span>
                        <Badge tone={s.direction === "BUY" ? "bull" : "bear"}>{s.direction}</Badge>
                        <Badge tone={stateTone(s.state)}>{s.state}</Badge>
                      </div>
                      <span className="font-mono text-[13px] tabular-nums text-[#9aa6b5]">
                        {formatPrice(s.entry, 2)}
                        {s.r_multiple != null ? <span className="text-[#eec163]"> · {s.r_multiple > 0 ? "+" : ""}{s.r_multiple}R</span> : null}
                      </span>
                    </div>
                  ))}
                </div>
              )
            }
          </Async>
        </Panel>

        {/* ── quick actions + quotas ───────────────────────────────── */}
        <div className="space-y-4">
          <Panel>
            <SectionTitle right={<Sparkles className="h-3.5 w-3.5 text-[#eec163]" />}>Quick actions</SectionTitle>
            <div className="space-y-2">
              {QUICK.map((item) => {
                const t = TONE[item.tone];
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    className={cn(
                      "flex items-center gap-3 rounded-lg border border-[#fafafa]/[0.09] bg-[#fafafa]/[0.02] px-3 py-2.5 transition-colors",
                      t.ring,
                    )}
                  >
                    <span className={cn("grid h-8 w-8 shrink-0 place-items-center rounded-lg", t.chip)}>
                      <item.icon className="h-4 w-4" />
                    </span>
                    <span className="min-w-0">
                      <span className="block text-[14px] text-[#fafafa]">{item.label}</span>
                      <span className="block text-[13px] text-[#a1a1aa]">{item.hint}</span>
                    </span>
                    <ArrowUpRight className="ml-auto h-3.5 w-3.5 shrink-0 text-[#71717a]" />
                  </Link>
                );
              })}
            </div>
            <div className="mt-3 flex items-center gap-2 rounded-lg border border-[#0ecb81]/25 bg-[#0ecb81]/[0.05] px-3 py-2">
              <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-[#25dca0]" />
              <p className="text-[13px] leading-relaxed text-[#b3bbaf]">
                No card is published without a stop. The desk never places orders for you.
              </p>
            </div>
          </Panel>

          <Panel>
            <SectionTitle right={<Link href="/subscription" className="nav-link inline-flex items-center gap-1 text-[13px]">Manage <ArrowUpRight className="h-3 w-3" /></Link>}>
              Today&apos;s quotas
            </SectionTitle>
            <Async query={me}>
              {(data) => (
                <div className="space-y-3">
                  {([
                    ["Signals", data.usage.signals],
                    ["Analyzer reads", data.usage.analyzer],
                  ] as const).map(([label, u]) => (
                    <div key={label}>
                      <div className="flex justify-between text-[13px] text-[#9aa6b5]">
                        <span>{label}</span>
                        <span className="font-mono tabular-nums">
                          {u.limit === 0 ? "—" : `${u.used} / ${u.limit}`}
                        </span>
                      </div>
                      <div className="mt-1">
                        {u.limit === 0 ? (
                          <p className="text-[12px] text-[#71717a]">Not on your plan</p>
                        ) : (
                          <Meter value={u.used} max={u.limit} tone={u.left === 0 ? "bear" : "gold"} />
                        )}
                      </div>
                    </div>
                  ))}
                  <p className="flex items-center gap-1.5 text-[12px] text-[#71717a]">
                    <BookOpen className="h-3 w-3" /> Resets at midnight GMT+7
                  </p>
                </div>
              )}
            </Async>
          </Panel>
        </div>
      </div>

      </Reveal>
      <p className="flex items-center gap-1.5 text-[13px] text-[#71717a]">
        <LineChart className="h-3 w-3" /> Prices are {market.live ? "live" : "unavailable"} —{" "}
        {market.live ? "Yahoo Finance and Binance" : "the provider feed is offline"}. Analysis, not financial advice.
      </p>
    </div>
  );
}
