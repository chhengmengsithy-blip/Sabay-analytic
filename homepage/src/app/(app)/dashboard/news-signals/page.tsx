"use client";

/**
 * News signals — the high-impact release desk.
 *
 * The provider publishes 400+ events a week and tags most of them "High": bond
 * auctions, USDA inspections, FX reserve updates. A desk cannot trade that, so the
 * API keeps only the releases that actually move price (CPI, PPI, PCE, NFP, FOMC,
 * GDP, retail sales, ISM, claims, inventories) and drops the rest. This page is
 * that short list.
 *
 * Every time is Cambodia time (GMT+7). As a release enters its window the API
 * reads it with one gated model call and this page shows the per-instrument lean.
 * The model never predicts the printed number and never gives a price — it says
 * which way the reaction leans, and the card says so.
 */

import { useEffect, useMemo, useState } from "react";
import {
  ArrowDownRight,
  ArrowUpRight,
  CalendarClock,
  ChevronDown,
  Clock3,
  Loader2,
  Minus,
  RefreshCw,
  Sparkles,
  Timer,
} from "lucide-react";

import { Async, errorMessage } from "@/components/app/async";
import { LangToggle } from "@/components/app/lang-toggle";
import { Badge, Empty, PageHead, Panel } from "@/components/app/ui";
import {
  deskApi,
  DeskApiError,
  type EventRead,
  type EventReadItem,
  type HighImpactBoard,
  type HighImpactEvent,
} from "@/lib/desk-api";
import { useApi } from "@/lib/use-api";
import { useTranslate } from "@/lib/use-translate";
import { cn } from "@/lib/utils";

const SYMBOL_TONE: Record<string, string> = {
  XAUUSD: "border-[#f0b90b]/40 bg-[#f0b90b]/10 text-[#e7d3a6]",
  BTCUSDT: "border-[#f0a45c]/40 bg-[#f0a45c]/10 text-[#f3c290]",
  ETHUSDT: "border-[#9b8cf0]/40 bg-[#9b8cf0]/10 text-[#c3b9f6]",
  EURUSD: "border-[#6fb6d9]/40 bg-[#6fb6d9]/10 text-[#a9d5e9]",
  GBPUSD: "border-[#d98fb6]/40 bg-[#d98fb6]/10 text-[#eab7d0]",
  NAS100: "border-[#7fd98f]/40 bg-[#7fd98f]/10 text-[#b3e8bd]",
  USO: "border-[#b9b48f]/40 bg-[#b9b48f]/10 text-[#dcd8b8]",
};

//: The prints that actually move gold, most important first. Used to pick which
//: release the gold card answers when several are ahead.
const GOLD_PRIORITY = ["FOMC", "RATE", "CPI", "PCE", "PPI", "NFP", "WAGES", "UNEMP", "GDP", "RETAIL", "PMI"];

const SIDE = {
  BUY: { tone: "border-[#0ecb81]/45 bg-[#0ecb81]/12 text-[#5ddcb0]", icon: ArrowUpRight, label: "buy" },
  SELL: { tone: "border-[#f6465d]/45 bg-[#f6465d]/12 text-[#f78a92]", icon: ArrowDownRight, label: "sell" },
  WAIT: { tone: "border-[#f2f5f9]/20 bg-[color-mix(in_srgb,var(--d3-text)_0.04%,transparent)] text-[var(--d3-text-2)]", icon: Minus, label: "wait" },
} as const;

const LABEL_COPY: Record<string, string> = {
  CPI: "inflation",
  PPI: "producer prices",
  PCE: "the Fed's inflation gauge",
  NFP: "jobs",
  ADP: "private payrolls",
  UNEMP: "unemployment",
  WAGES: "wage growth",
  CLAIMS: "jobless claims",
  JOLTS: "job openings",
  FOMC: "rate decision",
  RATE: "rate decision",
  GDP: "growth",
  RETAIL: "consumer spending",
  PMI: "business activity",
  SENTIMENT: "confidence",
  DURABLE: "big-ticket orders",
  IP: "factory output",
  CRUDE: "crude stocks",
  TRADE: "trade balance",
  HOUSING: "housing",
};

/** The desk's own clock: Cambodia time, 12-hour, always `8:30 PM`. */
function nowKh(): string {
  return new Date().toLocaleTimeString("en-US", {
    timeZone: "Asia/Phnom_Penh",
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
  });
}

/** How long ago the calendar was fetched, in the same 12-hour world. */
function sinceKh(at: number | null): string {
  if (!at) return "…";
  const seconds = Math.max(0, Math.round((Date.now() - at) / 1000));
  if (seconds < 60) return `${seconds}s ago`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  return `${Math.floor(minutes / 60)}h ago`;
}

function countdown(minutes: number): string {
  if (minutes <= 0) {
    const ago = Math.abs(minutes);
    if (ago < 60) return `${ago}m ago`;
    const hours = Math.floor(ago / 60);
    if (hours < 24) return `${hours}h ago`;
    return `${Math.floor(hours / 24)}d ago`;
  }
  if (minutes < 60) return `in ${minutes}m`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  if (hours < 24) return rest ? `in ${hours}h ${rest}m` : `in ${hours}h`;
  return `in ${Math.floor(hours / 24)}d`;
}

function SymbolTags({ symbols, max = 4 }: { symbols: string[]; max?: number }) {
  const shown = symbols.slice(0, max);
  const rest = symbols.length - shown.length;
  return (
    <span className="flex flex-wrap items-center gap-1">
      {shown.map((symbol) => (
        <span
          key={symbol}
          className={cn(
            "rounded border px-1.5 py-[1px] font-mono text-[12px] tracking-[0.08em] uppercase",
            SYMBOL_TONE[symbol] ?? "border-[#f2f5f9]/20 bg-[color-mix(in_srgb,var(--d3-text)_0.04%,transparent)] text-[var(--d3-text-2)]",
          )}
        >
          {symbol}
        </span>
      ))}
      {rest > 0 ? <span className="font-mono text-[11px] text-[var(--d3-text-3)]">+{rest}</span> : null}
    </span>
  );
}

/** The one question this page answers: which way is gold, and why. */
function GoldCard({
  row,
  read,
  researching,
  error,
  onResearch,
}: {
  row: HighImpactEvent | null;
  read: EventRead | null;
  researching: boolean;
  error: string | null;
  onResearch: () => void;
}) {
  const lean = read?.items.find((item) => item.symbol === "XAUUSD") ?? null;
  const tone =
    lean?.side === "BUY"
      ? { ring: "border-[#0ecb81]/45", text: "text-[var(--bull)]", wash: "from-[#0ecb81]/[0.14]" }
      : lean?.side === "SELL"
        ? { ring: "border-[#f6465d]/45", text: "text-[var(--bear)]", wash: "from-[#f6465d]/[0.14]" }
        : { ring: "border-[var(--line-1)]", text: "text-[var(--text-4)]", wash: "from-[#f2f5f9]/[0.05]" };

  return (
    <section className={cn("overflow-hidden rounded-2xl border bg-[var(--surface-1)]", tone.ring)} aria-label="Gold read">
      <div className={cn("bg-gradient-to-b to-transparent px-4 pt-3 pb-3.5", tone.wash)}>
        <div className="flex items-center gap-2">
          <span className="rounded border border-[var(--line-2)] bg-[color-mix(in_srgb,var(--accent)_12%,transparent)] px-1.5 py-[1px] font-mono text-[11px] tracking-[0.14em] text-[var(--accent)] uppercase">
            gold
          </span>
          <span className="font-mono text-[11px] tracking-[0.12em] text-[var(--text-4)] uppercase">XAUUSD</span>
          {row ? (
            <span className="ml-auto font-mono text-[11px] text-[var(--text-4)]">
              {row.label} · {row.country} · {row.clock_kh}
            </span>
          ) : null}
        </div>

        <div className="mt-2 flex items-end gap-3">
          <span className={cn("font-display text-[40px] leading-none font-extrabold tracking-[-0.03em]", tone.text)}>
            {lean ? (lean.side === "WAIT" ? "WAIT" : lean.side) : "—"}
          </span>
          {lean && lean.confidence > 0 ? (
            <span className="mb-1 font-mono text-[13px] tabular-nums text-[var(--text-2)]">
              {Math.round(lean.confidence * 100)}% confidence
            </span>
          ) : null}
          {read ? (
            <span className="mb-1 ml-auto font-mono text-[11px] text-[var(--text-4)]">
              {read.scenario} scenario · {read.engine === "llm" ? "model" : "rule"}
            </span>
          ) : null}
        </div>

        <p className="mt-2 text-[13px] leading-relaxed text-[var(--text-2)]">
          {lean
            ? lean.why
            : row
              ? `No read on ${row.label} yet. Research it and the desk answers buy, sell or wait for gold.`
              : "No gold-relevant release in this window."}
        </p>

        {read?.summary ? (
          <p className="mt-2 border-l-2 border-[var(--accent)] pl-2 text-[12.5px] leading-relaxed text-[var(--text-3)]">
            {read.summary}
          </p>
        ) : null}

        <div className="mt-3 flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={onResearch}
            disabled={!row || researching}
            className="inline-flex items-center gap-1.5 rounded-lg bg-gradient-to-b from-[#f3e2be] to-[#cfa964] px-3 py-1.5 font-mono text-[12px] font-semibold tracking-[0.06em] text-[#1a1d23] uppercase disabled:opacity-50"
          >
            {researching ? <Loader2 className="h-3 w-3 animate-spin" /> : <Sparkles className="h-3 w-3" />}
            {researching ? "researching…" : lean ? "research again" : "research this release"}
          </button>
          {row ? (
            <span className="font-mono text-[11px] text-[var(--text-4)]">
              {row.actual ? `printed ${row.actual}` : countdown(row.minutes)}
              {row.forecast ? ` · forecast ${row.forecast}` : ""}
            </span>
          ) : null}
        </div>
        {error ? <p className="mt-2 font-mono text-[11px] text-[var(--bear)]">{error}</p> : null}
      </div>
    </section>
  );
}

function SideBadge({ side, confidence }: { side: EventReadItem["side"]; confidence: number }) {
  const tone = SIDE[side] ?? SIDE.WAIT;
  const Icon = tone.icon;
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded border px-1.5 py-[2px] font-mono text-[12px] tracking-[0.1em] uppercase tabular-nums",
        tone.tone,
      )}
    >
      <Icon className="h-2.5 w-2.5" /> {tone.label}
      {/* A WAIT with no confidence is still a WAIT; printing "WAIT 0%" reads as a
          broken number rather than the answer it is. */}
      {confidence > 0 ? <span className="tabular-nums">{Math.round(confidence * 100)}%</span> : null}
    </span>
  );
}

export default function NewsSignalsPage() {
  // The board is cheap (one memory read on the API) so it polls on the second
  // clock: a release that prints at 20:30 must show its actual at 20:30, not up to
  // a minute later. The API itself refreshes the calendar every 45 s around a
  // print, so this poll always sees new data rather than the same cached window.
  const board = useApi(() => deskApi.events(14, true), [], { pollMs: 15_000 });
  const [openId, setOpenId] = useState<string | null>(null);
  const [scope, setScope] = useState<"upcoming" | "all">("upcoming");
  // The desk trades gold, so gold is the default lens. "All instruments" is kept
  // because the same calendar carries the FX and index prints.
  const [lens, setLens] = useState<"gold" | "all">("gold");
  const [researching, setResearching] = useState<string | null>(null);
  const [researchError, setResearchError] = useState<string | null>(null);
  // Reads fetched on demand by the Research button. The board only reads events
  // inside their own window, so a release a day out has no `read` until this page
  // asks for one — the answer has to be kept here or it would vanish on reload.
  const [reads, setReads] = useState<Record<string, EventRead>>({});
  const [, setTick] = useState(0);

  // A one-second tick so countdowns and "updated Ns ago" move without a refetch.
  useEffect(() => {
    const timer = setInterval(() => setTick((value) => value + 1), 1000);
    return () => clearInterval(timer);
  }, []);

  // While a read is in flight, poll faster so the answer lands as soon as it can.
  const pendingRead = (board.data?.events ?? []).some((row) => row.reading);
  useEffect(() => {
    if (!pendingRead) return;
    const timer = setTimeout(() => board.reload(), 3000);
    return () => clearTimeout(timer);
  }, [pendingRead, board.data, board]);

  const rows = useMemo(() => {
    const all = board.data?.events ?? [];
    const inScope = scope === "upcoming" ? all.filter((row) => row.minutes >= -45) : all;
    // Only the releases that actually move gold: an EUR-only print is not a gold
    // signal however high its impact.
    return lens === "gold" ? inScope.filter((row) => row.symbols.includes("XAUUSD")) : inScope;
  }, [board.data, scope, lens]);

  // Which release the gold card reads. Not simply "the next one": a Chinese
  // unemployment print touches XAUUSD in the country map but does not move gold,
  // so US inflation and rate releases are ranked first, then the rest by time.
  const goldEvent = useMemo(() => {
    const all = (board.data?.events ?? []).filter((row) => row.symbols.includes("XAUUSD"));
    const rank = (row: HighImpactEvent) => {
      const priority = GOLD_PRIORITY.indexOf(row.label);
      return (row.country === "US" ? 0 : 100) + (priority === -1 ? 50 : priority);
    };
    const upcoming = all.filter((row) => row.minutes >= -45);
    const pool = upcoming.length ? upcoming : all;
    return [...pool].sort((a, b) => rank(a) - rank(b) || a.minutes - b.minutes)[0] ?? null;
  }, [board.data]);

  // "Research now" is a real model call on this release, not a cached reread.
  const research = async (row: HighImpactEvent) => {
    setResearching(row.id);
    setResearchError(null);
    // A model read can outlive the web proxy's request window (the desk measures
    // a 500 "socket hang up" at ~30 s), while the API keeps working and caches the
    // answer. So a 5xx is retried: the second call returns the finished read.
    for (let attempt = 0; attempt < 3; attempt += 1) {
      try {
        const updated = await deskApi.eventRead(row.id);
        if (updated?.read) setReads((prev) => ({ ...prev, [row.id]: updated.read as EventRead }));
        setResearchError(null);
        break;
      } catch (cause) {
        const status = cause instanceof DeskApiError ? cause.status : 0;
        const retryable = status === 0 || status >= 500;
        if (retryable && attempt < 2) {
          await new Promise((resolve) => globalThis.setTimeout(resolve, 1500 * (attempt + 1)));
          continue;
        }
        // A quota refusal says how to fix it; anything else is the desk's words.
        setResearchError(errorMessage(cause));
        break;
      }
    }
    setResearching(null);
  };

  const { lang, setLang, tr, ensure, busy, error: trError, provider } = useTranslate();

  // Event names and their short labels, translated once per release.
  useEffect(() => {
    if (lang !== "km") return;
    void ensure(rows.flatMap((row) => [row.title, row.label]));
  }, [lang, ensure, rows]);

  const next = board.data?.next ?? null;
  const window = board.data?.window ?? { before_minutes: 120, after_minutes: 45 };

  return (
    <div className="space-y-4">
      <PageHead
        eyebrow="News signals"
        title="High-impact releases, read before the print"
        sub="Only the releases a desk trades — CPI, PPI, PCE, NFP, FOMC, GDP, retail sales, ISM, claims, inventories — straight from the economic calendar. Every clock on this page is Cambodia time (GMT+7). As a release enters its window the desk reads it and shows which way each exposed instrument leans."
        right={
          <>
            <Badge tone="gold">
              <Clock3 className="h-3 w-3" /> {nowKh()} Cambodia
            </Badge>
            <Badge tone={board.data && !board.data.stale ? "jade" : "warn"}>
              <CalendarClock className="h-3 w-3" />
              {board.data?.fetched_at ? `calendar ${sinceKh(board.data.fetched_at)}` : "calendar …"}
            </Badge>
            <button
              type="button"
              onClick={() => board.reload()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.14%,transparent)] px-2.5 py-1.5 font-mono text-[12px] tracking-[0.1em] text-[var(--d3-text-2)] uppercase hover:border-[#f0b90b]/40"
            >
              <RefreshCw className={cn("h-3 w-3", board.loading && "animate-spin")} /> refresh
            </button>
          </>
        }
      />

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_380px]">
        {/* ── the release list ─────────────────────────────────────── */}
        <div className="min-w-0 space-y-3">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="mr-1 inline-flex items-center gap-1 font-mono text-[12px] tracking-[0.14em] text-[var(--d3-text-3)] uppercase">
              <Timer className="h-3 w-3" /> lens
            </span>
            {(
              [
                ["gold", "gold only"],
                ["all", "all instruments"],
              ] as const
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                onClick={() => setLens(id)}
                aria-pressed={lens === id}
                className={cn(
                  "rounded-md border px-2 py-[3px] font-mono text-[12px] tracking-[0.08em] uppercase transition",
                  lens === id
                    ? "border-[#f0b90b]/45 bg-[#f0b90b]/12 text-[var(--accent)]"
                    : "border-[color-mix(in_srgb,var(--d3-text)_0.12%,transparent)] text-[var(--d3-text-3)] hover:text-[var(--d3-text-2)]",
                )}
              >
                {label}
              </button>
            ))}
            <span className="mx-1 h-4 w-px bg-[color-mix(in_srgb,var(--d3-text)_0.1%,transparent)]" aria-hidden />
            <span className="mr-1 inline-flex items-center gap-1 font-mono text-[12px] tracking-[0.14em] text-[var(--d3-text-3)] uppercase">
              <Timer className="h-3 w-3" /> window
            </span>
            {(
              [
                ["upcoming", "next up"],
                ["all", "with released"],
              ] as const
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                onClick={() => setScope(id)}
                className={cn(
                  "rounded-md border px-2 py-[3px] font-mono text-[12px] tracking-[0.08em] uppercase transition",
                  scope === id
                    ? "border-[#f0b90b]/45 bg-[#f0b90b]/12 text-[var(--accent)]"
                    : "border-[color-mix(in_srgb,var(--d3-text)_0.12%,transparent)] text-[var(--d3-text-3)] hover:text-[var(--d3-text-2)]",
                )}
              >
                {label}
              </button>
            ))}
            <LangToggle lang={lang} onChange={setLang} busy={busy} provider={provider} error={trError} />
            <Async query={board}>
              {(data: HighImpactBoard) => (
                <span className="ml-auto font-mono text-[12px] text-[var(--d3-text-3)]">
                  {data.total_curated} curated of the week · {data.timezone}
                </span>
              )}
            </Async>
          </div>

          <Async query={board}>
            {(data: HighImpactBoard) =>
              !data.available || data.events.length === 0 ? (
                <Panel>
                  <Empty>
                    {data.error ??
                      "The calendar has no high-impact release in this window — nothing is shown rather than an invented one."}
                  </Empty>
                </Panel>
              ) : (
                <ul className="space-y-2">
                  {rows.map((row) => (
                    <EventRow
                      key={row.id}
                      row={row}
                      read={reads[row.id] ?? row.read}
                      open={openId === row.id}
                      onToggle={() => setOpenId((value) => (value === row.id ? null : row.id))}
                      khmer={lang === "km" ? tr(row.title) : null}
                    />
                  ))}
                  {rows.length === 0 ? (
                    <Panel>
                      <Empty>Nothing left in this window. Switch to “with released” to see what already printed.</Empty>
                    </Panel>
                  ) : null}
                </ul>
              )
            }
          </Async>
        </div>

        {/* ── the gold answer, then the read behind it ───────────────── */}
        <div className="space-y-3 xl:sticky xl:top-4 xl:self-start">
          <GoldCard
            row={goldEvent}
            read={goldEvent ? reads[goldEvent.id] ?? goldEvent.read : null}
            researching={Boolean(goldEvent && researching === goldEvent.id)}
            error={researchError}
            onResearch={() => goldEvent && void research(goldEvent)}
          />

          <Panel className="!p-0">
            <div className="flex items-center gap-2 border-b border-[color-mix(in_srgb,var(--d3-text)_0.08%,transparent)] px-3.5 py-2.5">
              <Sparkles className="h-3.5 w-3.5 text-[var(--accent)]" />
              <span className="text-[14px] font-medium text-[var(--d3-text)]">Next release read</span>
              {next ? <Badge tone="info">{next.label}</Badge> : null}
            </div>

            {next ? (
              <div className="space-y-2.5 px-3.5 py-3">
                <div>
                  <p className="text-[14px] leading-snug text-[var(--d3-text)]">{next.title}</p>
                  <p className="mt-1 font-mono text-[12px] text-[var(--d3-text-3)]">
                    {next.when_kh} Cambodia · {countdown(next.minutes)}
                  </p>
                </div>

                <div className="grid grid-cols-3 gap-1.5">
                  {[
                    ["forecast", next.forecast || "—"],
                    ["previous", next.previous || "—"],
                    ["actual", next.actual || "—"],
                  ].map(([label, value]) => (
                    <div key={label} className="rounded-md border border-[color-mix(in_srgb,var(--d3-text)_0.08%,transparent)] bg-[#1c222c] px-2 py-1.5">
                      <p className="font-mono text-[11px] tracking-[0.12em] text-[#6f7a6c] uppercase">{label}</p>
                      <p className="mt-0.5 font-mono text-[13px] tabular-nums text-[var(--d3-text-2)]">{value}</p>
                    </div>
                  ))}
                </div>

                <SymbolTags symbols={next.symbols} max={6} />

                {next.read ? (
                  <>
                    {next.read.summary ? (
                      <p className="border-l-2 border-[#f0b90b]/40 pl-2 text-[13px] leading-relaxed text-[var(--d3-text-2)]">
                        {next.read.summary}
                      </p>
                    ) : null}
                    <ul className="space-y-1.5">
                      {next.read.items.map((item) => (
                        <li key={item.symbol} className="rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.08%,transparent)] bg-[#1c222c] p-2">
                          <div className="flex items-center gap-1.5">
                            <SymbolTags symbols={[item.symbol]} max={1} />
                            <span className="ml-auto">
                              <SideBadge side={item.side} confidence={item.confidence} />
                            </span>
                          </div>
                          <p className="mt-1.5 text-[13px] leading-relaxed text-[var(--d3-text-2)]">{item.why}</p>
                        </li>
                      ))}
                    </ul>
                    <p className="font-mono text-[11px] text-[#6f7a6c]">
                      {next.read.engine === "llm" ? next.read.provider ?? "model" : "rule of thumb"} ·{" "}
                      {next.read.elapsed_ms}ms{next.read.cached ? " · cached" : ""} · scenario {next.read.scenario}
                      {next.read.reason ? ` · ${next.read.reason}` : ""}
                    </p>
                  </>
                ) : next.reading ? (
                  <p className="flex items-center gap-2 rounded-lg border border-[#f0b90b]/25 bg-[#f0b90b]/[0.05] px-2.5 py-2 font-mono text-[12px] leading-relaxed text-[#e7d3a6]">
                    <Loader2 className="h-3 w-3 animate-spin" /> reading this release — one model call, a few seconds.
                    The cards appear by themselves.
                  </p>
                ) : (
                  <p className="rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.08%,transparent)] bg-[#1c222c] px-2.5 py-2 font-mono text-[12px] leading-relaxed text-[#6f7a6c]">
                    Not read yet. The desk runs a model only when you ask — press “Research now”. Nothing is published
                    early rather than a guess.
                  </p>
                )}
              </div>
            ) : (
              <Empty>No upcoming high-impact release in the window.</Empty>
            )}
          </Panel>

          <Panel className="!p-3">
            <p className="font-mono text-[11px] leading-relaxed text-[#6f7a6c]">
              The model reads the release, never predicts the printed number: it says which way each exposed instrument
              leans if the print comes in hot or cold, and the card names that scenario. No price, entry, stop or target
              appears here — the desk computes its own levels from ATR, not from a headline.
            </p>
          </Panel>
        </div>
      </div>
    </div>
  );
}

function EventRow({
  row,
  read,
  open,
  onToggle,
  khmer,
}: {
  row: HighImpactEvent;
  /** The read the page holds, which may be newer than the board's copy. */
  read: EventRead | null;
  open: boolean;
  onToggle: () => void;
  /** The translated headline, shown under the English one, never instead of it. */
  khmer: string | null;
}) {
  const stateTone =
    row.state === "printing"
      ? "border-[#ff9f43]/45 bg-[#ff9f43]/12 text-[#f5cd8e]"
      : row.state === "released"
        ? "border-[#0ecb81]/35 bg-[#0ecb81]/10 text-[#7fe8c4]"
        : row.state === "missed"
          ? "border-[color-mix(in_srgb,var(--d3-text)_0.12%,transparent)] bg-[color-mix(in_srgb,var(--d3-text)_0.02%,transparent)] text-[var(--d3-text-3)]"
          : "border-[color-mix(in_srgb,var(--d3-text)_0.14%,transparent)] bg-[color-mix(in_srgb,var(--d3-text)_0.03%,transparent)] text-[var(--d3-text-2)]";

  return (
    <li
      className={cn(
        // A red file, like the calendar a desk prints: the impact flag is the
        // red left rule, so "high impact" is seen before the title is read.
        // The colour is inline because Tailwind's border shorthand and
        // border-l-color land in an order that lets the grey win.
        "rounded-lg border border-l-[3px] bg-[#1c222c] transition-colors",
        row.in_window
          ? "border-[#f6465d]/40 bg-[#f6465d]/[0.05]"
          : "border-[color-mix(in_srgb,var(--d3-text)_0.08%,transparent)] hover:border-[color-mix(in_srgb,var(--d3-text)_0.16%,transparent)]",
      )}
      style={{ borderLeftColor: row.in_window ? "rgba(240,101,111,0.95)" : "rgba(240,101,111,0.6)" }}
    >
      <button type="button" onClick={onToggle} aria-expanded={open} className="flex w-full items-start gap-3 px-3.5 py-2.5 text-left">
        {/* Cambodia clock, 12-hour */}
        <span className="w-[112px] shrink-0">
          <span className="block font-mono text-[15px] tabular-nums text-[var(--d3-text)]">{row.clock_kh}</span>
          <span className="block font-mono text-[11px] tracking-[0.06em] text-[var(--d3-text-3)] uppercase">
            {row.when_kh.split(" · ")[0]} · GMT+7
          </span>
        </span>

        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-center gap-1.5">
            <span className="rounded border border-[#f0b90b]/30 bg-[#f0b90b]/10 px-1.5 py-[1px] font-mono text-[11px] tracking-[0.08em] text-[#e7d3a6] uppercase">
              {row.label}
            </span>
            <span
              className="rounded bg-[#f6465d]/15 px-1.5 py-[1px] font-mono text-[10px] font-semibold tracking-[0.12em] text-[#f78a92] uppercase"
              title="High-impact release"
            >
              high
            </span>
            <span className="font-mono text-[11px] text-[var(--d3-text-3)]">{row.country}</span>
            <span className={cn("rounded border px-1.5 py-[1px] font-mono text-[12px] tracking-[0.06em] uppercase", stateTone)}>
              {row.state === "printing" ? "printing" : countdown(row.minutes)}
            </span>
            {row.actual ? (
              <span className="font-mono text-[11px] text-[var(--d3-jade)]">act {row.actual}</span>
            ) : null}
          </span>
          <span className="mt-1 block text-[14px] leading-snug text-[#e6ebe2]">{row.title}</span>
          {khmer ? (
            <span lang="km" className="km-text mt-0.5 block text-[15px] text-[#e9ede5]">
              {khmer}
            </span>
          ) : null}
          <span className="mt-1.5 flex flex-wrap items-center gap-1.5">
            <SymbolTags symbols={row.symbols} />
            <span className="font-mono text-[11px] text-[#6f7a6c]">
              {LABEL_COPY[row.label] ?? row.label}
              {row.period ? ` · ${row.period}` : ""}
            </span>
            {read ? (
              <span className="ml-auto flex flex-wrap items-center gap-1">
                {read.items.slice(0, 2).map((item) => (
                  <SideBadge key={item.symbol} side={item.side} confidence={item.confidence} />
                ))}
              </span>
            ) : row.reading ? (
              <span className="ml-auto inline-flex items-center gap-1 font-mono text-[11px] text-[var(--accent)]">
                <Loader2 className="h-2.5 w-2.5 animate-spin" /> reading…
              </span>
            ) : (
              <span className="ml-auto inline-flex items-center gap-1 font-mono text-[11px] text-[#6f7a6c]">
                <Clock3 className="h-2.5 w-2.5" /> not read · open to research
              </span>
            )}
          </span>
        </span>

        <ChevronDown className={cn("mt-1 h-4 w-4 shrink-0 text-[var(--d3-text-3)] transition-transform", open && "rotate-180")} />
      </button>

      {open ? (
        <div className="border-t border-[color-mix(in_srgb,var(--d3-text)_0.07%,transparent)] px-3.5 py-3">
          <div className="grid grid-cols-3 gap-1.5">
            {([
              ["forecast", row.forecast || "—", "#9fb0c4"],
              ["previous", row.previous || "—", "#9fb0c4"],
              ["actual", row.actual || "—", row.actual ? "#25dca0" : "#7c8794"],
            ] as const).map(([label, value, edge]) => (
              <div
                key={label}
                className="rounded-lg border border-white/[0.07] bg-[var(--d3-surface-2)] px-2.5 py-1.5"
                style={{ borderTopColor: edge, borderTopWidth: 2 }}
              >
                <p className="font-mono text-[10px] tracking-[0.12em] text-[var(--d3-text-3)] uppercase">{label}</p>
                <p className="mt-0.5 font-mono text-[13px] font-semibold tabular-nums" style={{ color: edge }}>
                  {value}
                </p>
              </div>
            ))}
          </div>

          <p className="mt-2 font-mono text-[11px] tracking-[0.04em] text-[var(--d3-text-3)] uppercase">
            {row.when_kh} Cambodia · {row.when_utc} · touches {row.symbols.join(", ")}
          </p>

          {read ? (
            <div className="mt-2.5 space-y-1.5">
              {read.summary ? (
                <p className="border-l-2 border-[#f0b90b]/40 pl-2 text-[13px] leading-relaxed text-[var(--d3-text-2)]">
                  {read.summary}
                </p>
              ) : null}
              {read.items.map((item) => (
                <div key={item.symbol} className="rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.08%,transparent)] bg-[#1c222c] p-2">
                  <div className="flex items-center gap-1.5">
                    <SymbolTags symbols={[item.symbol]} max={1} />
                    <span className="ml-auto">
                      <SideBadge side={item.side} confidence={item.confidence} />
                    </span>
                  </div>
                  <p className="mt-1.5 text-[13px] leading-relaxed text-[var(--d3-text-2)]">{item.why}</p>
                </div>
              ))}
              <p className="font-mono text-[11px] text-[#6f7a6c]">
                {read.engine === "llm" ? read.provider ?? "model" : "rule of thumb"} · {read.elapsed_ms}ms
                {read.cached ? " · cached" : ""} · scenario {read.scenario}
                {read.reason ? ` · ${read.reason}` : ""}
              </p>
            </div>
          ) : row.reading ? (
            <p className="mt-2.5 flex items-center gap-2 rounded-lg border border-[#f0b90b]/25 bg-[#f0b90b]/[0.05] px-2.5 py-2 font-mono text-[12px] leading-relaxed text-[#e7d3a6]">
              <Loader2 className="h-3 w-3 animate-spin" /> the desk is reading this release — the lean appears here on
              its own.
            </p>
          ) : (
            <p className="mt-2.5 rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.08%,transparent)] bg-[#1c222c] px-2.5 py-2 font-mono text-[12px] leading-relaxed text-[#6f7a6c]">
              Not read yet. The desk opens this release two hours before the print — the read appears here
              automatically.
            </p>
          )}
        </div>
      ) : null}
    </li>
  );
}
