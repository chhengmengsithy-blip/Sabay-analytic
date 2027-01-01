"use client";

/**
 * My Trades — the personal side of the desk.
 *
 * Tracking: plans and trades the desk is still following (live feed rows).
 * Open / History: your recorded trades, with live progress, close and remove.
 * Journal: saved notes and card reads, with a manual entry form.
 * Performance: your own closed-trade statistics; only closed trades count.
 */

import { useState } from "react";
import Link from "next/link";
import {
  ArrowUpRight,
  BellRing,
  Bookmark,
  Check,
  ChevronDown,
  Copy,
  Link2,
  NotebookPen,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  Star,
  Target,
  Trash2,
  X,
} from "lucide-react";

import { ActionError, Async, errorMessage } from "@/components/app/async";
import { Badge, Empty, Field, PageHead, Panel, SectionTitle, Stat, Tabs } from "@/components/app/ui";
import { EquityCurve } from "@/components/app/record-charts";
import { PairMark } from "@/components/app/pair-mark";
import type { JournalRow, SignalRow, TradeRow } from "@/lib/desk-api";
import { deskApi } from "@/lib/desk-api";
import { fmtPrice, useLiveMarket } from "@/lib/market";
import { SYMBOLS as SYMBOL_META } from "@/lib/desk-constants";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

const TABS = ["Tracking", "Open", "History", "Journal", "Performance"] as const;
const SYMBOLS = ["XAUUSD", "BTCUSDT", "ETHUSDT", "EURUSD", "GBPUSD", "NAS100", "USO"];
const SYMBOL_DIGITS = new Map<string, number>(SYMBOL_META.map((entry) => [entry.id, entry.digits]));

function digitsOf(symbol: string): number {
  return SYMBOL_DIGITS.get(symbol) ?? 2;
}
const CLOSE_STATES = ["closed", "tp1", "tp2", "tp3", "stopped", "tp1_sl", "tp2_sl", "timed_out"] as const;
const CLOSED_TRADE = new Set(["closed", "stopped", "tp1", "tp2", "tp3", "tp1_sl", "tp2_sl", "timed_out"]);
const ACTIVE_SIGNAL = new Set(["pending", "not_filled", "open", "tp1", "tp2_hit"]);

const inputClass =
  "w-full rounded-lg border border-[var(--d3-line-2)] bg-[var(--d3-surface-2)] px-3 py-2 text-[13.5px] text-[var(--d3-text)] outline-none transition-colors focus:border-[var(--accent)]";

function when(ms: number | null | undefined): string {
  if (!ms) return "—";
  try {
    return new Date(ms).toLocaleString(undefined, { month: "short", day: "2-digit", hour: "2-digit", minute: "2-digit" });
  } catch {
    return "—";
  }
}

function fmtR(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${value > 0 ? "+" : ""}${value.toFixed(2)}R`;
}

function dayLabel(ms: number): string {
  const date = new Date(ms);
  const today = new Date();
  const yesterday = new Date(today.getTime() - 86_400_000);
  const sameDay = (a: Date, b: Date) =>
    a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
  if (sameDay(date, today)) return "Today";
  if (sameDay(date, yesterday)) return "Yesterday";
  return date.toLocaleDateString("en-GB", { weekday: "short", day: "2-digit", month: "short", year: "numeric" });
}

const J_TIMEFRAMES = ["5m", "15m", "1h", "4h"] as const;
const PRESET_TAGS = ["followed plan", "patience", "pullback", "breakout", "fomo", "early entry", "late entry", "news", "risk", "revenge"];
const RATING_LABELS: Record<number, string> = { 1: "Poor", 2: "Weak", 3: "OK", 4: "Good", 5: "Flawless" };

function Stars({ value, size = 12 }: { value: number; size?: number }) {
  return (
    <span className="inline-flex items-center gap-0.5" title={`Execution rating ${value}/5 · ${RATING_LABELS[value] ?? ""}`}>
      {[1, 2, 3, 4, 5].map((index) => (
        <Star
          key={index}
          style={{ width: size, height: size }}
          className={index <= value ? "fill-[var(--accent)] text-[var(--accent)]" : "text-[var(--d3-line-2)]"}
        />
      ))}
    </span>
  );
}

function PlanLocked({ title, body }: { title: string; body: string }) {
  return (
    <Panel className="!p-0 overflow-hidden">
      <div className="flex flex-col gap-4 p-6 sm:flex-row sm:items-center">
        <span className="grid h-11 w-11 shrink-0 place-items-center rounded-xl border border-[var(--accent)]/30 bg-[var(--accent-soft)] text-[var(--accent)]">
          <Target className="h-5 w-5" />
        </span>
        <div className="min-w-0 flex-1">
          <p className="flex flex-wrap items-center gap-2 text-[15px] font-semibold text-[var(--d3-text)]">
            {title}
            <Badge tone="gold">Pro feature</Badge>
          </p>
          <p className="mt-1 text-[13px] leading-relaxed text-[var(--d3-text-3)]">{body}</p>
        </div>
        <div className="flex shrink-0 flex-wrap gap-2">
          <Link
            href="/dashboard/subscription"
            className="rounded-lg bg-[var(--accent)] px-3.5 py-2 text-[13px] font-semibold text-[var(--ink-solid-on)]"
          >
            View plans
          </Link>
          <Link
            href="/dashboard/terminal"
            className="rounded-lg border border-[var(--d3-line-2)] px-3.5 py-2 text-[13px] text-[var(--d3-text-2)] hover:text-[var(--d3-text)]"
          >
            Open Terminal
          </Link>
        </div>
      </div>
    </Panel>
  );
}

function LevelBox({ label, value, tone }: { label: string; value: string; tone?: "bull" | "bear" }) {
  return (
    <div className="rounded-lg border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-2.5 py-1.5">
      <p className="font-mono text-[10px] tracking-[0.12em] text-[var(--d3-text-3)] uppercase">{label}</p>
      <p
        className="mt-0.5 font-mono text-[12.5px] font-semibold tabular-nums"
        style={{ color: tone === "bull" ? "var(--bull)" : tone === "bear" ? "var(--bear)" : undefined }}
      >
        {value}
      </p>
    </div>
  );
}

function stateTone(state: string): string {
  if (state === "TRADE_NOW" || state === "open" || state === "tp1") return "jade";
  if (state === "PLAN" || state === "pending") return "gold";
  return "neutral";
}

function SignalCard({ row }: { row: SignalRow }) {
  const buy = row.direction === "BUY";
  const digits = digitsOf(row.symbol);
  const kindLabel = row.kind === "TRADE_NOW" ? "trade now" : row.kind === "RESTING" ? "resting order" : "plan";
  return (
    <article className="d3-card-quiet relative overflow-hidden p-4">
      <span
        aria-hidden
        className="absolute inset-y-0 left-0 w-[3px]"
        style={{ background: buy ? "var(--bull)" : "var(--bear)", opacity: 0.75 }}
      />
      <div className="flex items-start justify-between gap-3 pl-1">
        <div className="flex min-w-0 items-center gap-2.5">
          <PairMark symbol={row.symbol} size={30} status={kindLabel === "trade now" ? "open" : "waiting"} />
          <div className="min-w-0">
          <div className="flex flex-wrap items-baseline gap-2">
            <span className="font-display text-[16px] font-bold tracking-tight text-[var(--d3-text)]">{row.symbol}</span>
            <span className="font-mono text-[11.5px] text-[var(--d3-text-3)]">{row.timeframe}</span>
          </div>
          <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
            <Badge tone={buy ? "bull" : "bear"}>{row.direction}</Badge>
            <Badge tone={kindLabel === "trade now" ? "jade" : kindLabel === "resting order" ? "info" : "neutral"}>
              {kindLabel}
            </Badge>
          </div>
          </div>
        </div>
        <span className="shrink-0 rounded-md border border-[var(--d3-line-2)] bg-[var(--d3-surface)] px-2 py-1 font-mono text-[10.5px] tracking-[0.08em] text-[var(--accent)] uppercase">
          {String(row.state).replace(/_/g, " ")}
        </span>
      </div>

      <div className="mt-3 grid grid-cols-3 gap-2 pl-1">
        <LevelBox label="Entry" value={fmtPrice(row.entry, digits)} />
        <LevelBox label="Stop" value={fmtPrice(row.stop, digits)} tone="bear" />
        <LevelBox label="TP1" value={fmtPrice(row.tp1 ?? row.target, digits)} tone="bull" />
      </div>

      <p className="mt-3 flex items-center justify-between gap-2 pl-1 font-mono text-[10.5px] text-[var(--d3-text-3)]">
        <span className="truncate">
          {row.playbook} · opened {when(row.opened_at)}
        </span>
        {row.rr_tp1 != null ? <span className="shrink-0 text-[var(--d3-text-2)]">R:R 1:{row.rr_tp1}</span> : null}
      </p>
    </article>
  );
}

export default function MyTradesPage() {
  const [tab, setTab] = useState<(typeof TABS)[number]>("Tracking");
  const market = useLiveMarket();
  const me = useApi(() => deskApi.me(), []);
  const canSignals = me.data?.plan.features.includes("signals") ?? false;
  const trades = useApi(() => deskApi.trades(), []);
  const journal = useApi(() => deskApi.journal(), []);
  const perf = useApi(
    () =>
      canSignals
        ? deskApi.performance()
        : Promise.resolve(null as unknown as Awaited<ReturnType<typeof deskApi.performance>>),
    [canSignals],
  );
  const feed = useApi(
    () =>
      canSignals
        ? deskApi.signals(100)
        : Promise.resolve(null as unknown as Awaited<ReturnType<typeof deskApi.signals>>),
    [canSignals],
    { pollMs: 30_000 },
  );
  const telegram = useApi(() => deskApi.telegram(), []);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // close-trade inline form
  const [closingId, setClosingId] = useState<string | null>(null);
  const [closeExit, setCloseExit] = useState("");
  const [closeState, setCloseState] = useState<string>("closed");

  // record-a-trade form
  const [tradeOpen, setTradeOpen] = useState(false);
  const [tradeForm, setTradeForm] = useState({
    symbol: "XAUUSD",
    side: "BUY",
    size: "0.01",
    entry: "",
    stop: "",
    tp1: "",
    tp2: "",
    tp3: "",
    note: "",
  });

  // journal form
  const [jSymbol, setJSymbol] = useState("XAUUSD");
  const [jSide, setJSide] = useState("BUY");
  const [jSetup, setJSetup] = useState("");
  const [jTimeframe, setJTimeframe] = useState<string>("15m");
  const [jRating, setJRating] = useState<number | null>(null);
  const [jTags, setJTags] = useState<string[]>([]);
  const [jTagDraft, setJTagDraft] = useState("");
  const [jTradeId, setJTradeId] = useState("");
  const [jThesis, setJThesis] = useState("");
  const [jReview, setJReview] = useState("");
  const [jLesson, setJLesson] = useState("");
  const [jBody, setJBody] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [jQuery, setJQuery] = useState("");
  const [jSideFilter, setJSideFilter] = useState<"All" | "BUY" | "SELL">("All");
  const [jSymbolFilter, setJSymbolFilter] = useState("All");
  const [jTagFilter, setJTagFilter] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [deleteId, setDeleteId] = useState<string | null>(null);

  function resetJournalForm() {
    setEditingId(null);
    setJSymbol("XAUUSD");
    setJSide("BUY");
    setJTimeframe("15m");
    setJSetup("");
    setJRating(null);
    setJTags([]);
    setJTagDraft("");
    setJTradeId("");
    setJThesis("");
    setJReview("");
    setJLesson("");
    setJBody("");
  }

  function startEdit(entry: JournalRow) {
    setEditingId(entry.id);
    setJSymbol(entry.symbol);
    setJSide(entry.side);
    setJTimeframe(entry.timeframe ?? "15m");
    setJSetup(entry.setup);
    setJRating(entry.rating ?? null);
    setJTags(entry.tags ?? []);
    setJTagDraft("");
    setJTradeId(entry.trade_id ?? "");
    setJThesis(entry.thesis ?? "");
    setJReview(entry.review ?? "");
    setJLesson(entry.lesson ?? "");
    setJBody(entry.body ?? "");
    window.setTimeout(() => document.getElementById("journal-editor")?.scrollIntoView({ behavior: "smooth", block: "start" }), 30);
  }

  function addJournalTag(raw: string) {
    const tag = raw.trim().toLowerCase().slice(0, 24);
    if (tag && !jTags.includes(tag) && jTags.length < 12) setJTags([...jTags, tag]);
    setJTagDraft("");
  }

  function toggleJournalTag(tag: string) {
    setJTags((current) =>
      current.includes(tag) ? current.filter((item) => item !== tag) : current.length < 12 ? [...current, tag] : current,
    );
  }

  async function deleteJournalEntry(entry: JournalRow) {
    setError(null);
    try {
      await deskApi.deleteJournal(entry.id);
      setDeleteId(null);
      if (editingId === entry.id) resetJournalForm();
      journal.reload();
    } catch (cause) {
      setError(errorMessage(cause));
    }
  }

  async function copyNote(entry: JournalRow) {
    const sections = [
      `${entry.symbol} ${entry.side}${entry.timeframe ? ` ${entry.timeframe}` : ""} · ${entry.setup}`,
      entry.thesis ? `Thesis: ${entry.thesis}` : "",
      entry.review ? `Execution: ${entry.review}` : "",
      entry.lesson ? `Lesson: ${entry.lesson}` : "",
      entry.body ? `Notes: ${entry.body}` : "",
    ].filter(Boolean);
    try {
      await navigator.clipboard.writeText(sections.join("\n\n"));
      setCopiedId(entry.id);
      window.setTimeout(() => setCopiedId((current) => (current === entry.id ? null : current)), 1600);
    } catch {
      /* clipboard can be blocked by the browser; the note stays readable */
    }
  }

  const reloadAll = () => {
    trades.reload();
    journal.reload();
    perf.reload();
  };

  async function submitTrade() {
    setBusy(true);
    setError(null);
    try {
      const num = (v: string) => (v.trim() === "" ? null : Number(v));
      await deskApi.createTrade({
        symbol: tradeForm.symbol,
        side: tradeForm.side,
        size: Number(tradeForm.size),
        entry: Number(tradeForm.entry),
        stop: Number(tradeForm.stop),
        tp1: num(tradeForm.tp1),
        tp2: num(tradeForm.tp2),
        tp3: num(tradeForm.tp3),
        note: tradeForm.note.trim() || null,
        origin: "manual",
      });
      setTradeOpen(false);
      setTradeForm({ symbol: "XAUUSD", side: "BUY", size: "0.01", entry: "", stop: "", tp1: "", tp2: "", tp3: "", note: "" });
      reloadAll();
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  }

  async function submitClose(id: string) {
    setBusy(true);
    setError(null);
    try {
      await deskApi.closeTrade(id, { exit: Number(closeExit), state: closeState });
      setClosingId(null);
      setCloseExit("");
      setCloseState("closed");
      reloadAll();
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  }

  async function removeTrade(id: string) {
    setError(null);
    try {
      await deskApi.deleteTrade(id);
      reloadAll();
    } catch (cause) {
      setError(errorMessage(cause));
    }
  }

  async function submitJournal() {
    setBusy(true);
    setError(null);
    try {
      const payload = {
        symbol: jSymbol,
        side: jSide,
        setup: jSetup.trim(),
        timeframe: jTimeframe,
        rating: jRating,
        tags: jTags,
        thesis: jThesis.trim() || null,
        review: jReview.trim() || null,
        lesson: jLesson.trim() || null,
        body: jBody.trim(),
        trade_id: jTradeId || null,
      };
      if (editingId) await deskApi.updateJournal(editingId, payload);
      else await deskApi.addJournal(payload);
      resetJournalForm();
      journal.reload();
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  }

  const tradeRows = trades.data?.trades ?? [];
  const closedTrades = tradeRows.filter((t) => CLOSED_TRADE.has(t.state));
  const openTrades = tradeRows.filter((t) => !CLOSED_TRADE.has(t.state));
  const wins = closedTrades.filter((t) => (t.r_multiple ?? 0) > 0).length;
  const totalR = closedTrades.reduce((sum, t) => sum + (t.r_multiple ?? 0), 0);
  const journalCount = journal.data?.entries.length ?? null;

  return (
    <div className="space-y-5">
      <PageHead
        eyebrow="My Trades"
        title="Trades, journal and performance"
        sub="The plans the desk is tracking, your recorded trades with live progress, the notes behind them and your own closed-trade statistics. A trade without a stop is refused by the API — risk is never optional."
        right={
          <>
            <Link
              href="/dashboard/track-record"
              className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--d3-line-2)] px-3 py-2 text-[13px] text-[var(--d3-text-2)] transition-colors hover:border-[var(--accent)]/40 hover:text-[var(--d3-text)]"
            >
              Desk record <ArrowUpRight className="h-3.5 w-3.5" />
            </Link>
            <button
              type="button"
              onClick={() => setTradeOpen((v) => !v)}
              className={cn(
                "inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-[13px] font-semibold transition-colors",
                tradeOpen
                  ? "border border-[var(--d3-line-2)] text-[var(--d3-text-2)]"
                  : "bg-[var(--accent)] text-[var(--ink-solid-on)]",
              )}
            >
              {tradeOpen ? <X className="h-3.5 w-3.5" /> : <Plus className="h-3.5 w-3.5" />}
              {tradeOpen ? "Close form" : "Record a trade"}
            </button>
          </>
        }
      />

      <ActionError message={error} />

      {/* personal book at a glance */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat
          label="Open trades"
          value={trades.data ? openTrades.length : "—"}
          hint={openTrades.length ? "still running — manage below" : "flat book"}
          tone={openTrades.length ? "gold" : undefined}
        />
        <Stat
          label="Closed trades"
          value={trades.data ? closedTrades.length : "—"}
          hint={closedTrades.length ? `${wins}W · ${closedTrades.length - wins}L` : "close a trade to see stats"}
        />
        <Stat
          label="Total R"
          value={closedTrades.length ? fmtR(totalR) : "—"}
          hint={closedTrades.length ? `expectancy ${fmtR(totalR / closedTrades.length)} / trade` : "your closed results"}
          tone={totalR > 0 ? "bull" : totalR < 0 ? "bear" : undefined}
        />
        <Stat
          label="Journal entries"
          value={journalCount ?? "—"}
          hint="notes saved from cards or manually"
        />
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <Tabs tabs={TABS} active={tab} onChange={(next) => setTab(next as (typeof TABS)[number])} />
      </div>

      {tradeOpen ? (
        <Panel className="!p-0 overflow-hidden">
          <div className="flex items-center justify-between gap-3 border-b border-[var(--d3-line)] px-5 py-4">
            <div>
              <SectionTitle>Record a trade</SectionTitle>
              <p className="-mt-3 text-[12.5px] text-[var(--d3-text-3)]">
                Manual journal record — nothing is sent to a broker.
              </p>
            </div>
            <Badge tone="neutral">not a broker order</Badge>
          </div>
          <div className="grid gap-3 px-5 py-4 sm:grid-cols-3 lg:grid-cols-5">
            <Field label="Symbol">
              <select className={inputClass} value={tradeForm.symbol} onChange={(e) => setTradeForm({ ...tradeForm, symbol: e.target.value })}>
                {SYMBOLS.map((s) => <option key={s} value={s}>{s}</option>)}
              </select>
            </Field>
            <Field label="Side">
              <select className={inputClass} value={tradeForm.side} onChange={(e) => setTradeForm({ ...tradeForm, side: e.target.value })}>
                <option value="BUY">BUY</option>
                <option value="SELL">SELL</option>
              </select>
            </Field>
            <Field label="Size (lots)">
              <input className={inputClass} type="number" min="0" step="any" value={tradeForm.size} onChange={(e) => setTradeForm({ ...tradeForm, size: e.target.value })} />
            </Field>
            <Field label="Entry">
              <input className={inputClass} type="number" min="0" step="any" value={tradeForm.entry} onChange={(e) => setTradeForm({ ...tradeForm, entry: e.target.value })} />
            </Field>
            <Field label="Stop loss (required)">
              <input className={inputClass} type="number" min="0" step="any" value={tradeForm.stop} onChange={(e) => setTradeForm({ ...tradeForm, stop: e.target.value })} />
            </Field>
            <Field label="TP1">
              <input className={inputClass} type="number" min="0" step="any" value={tradeForm.tp1} onChange={(e) => setTradeForm({ ...tradeForm, tp1: e.target.value })} />
            </Field>
            <Field label="TP2">
              <input className={inputClass} type="number" min="0" step="any" value={tradeForm.tp2} onChange={(e) => setTradeForm({ ...tradeForm, tp2: e.target.value })} />
            </Field>
            <Field label="TP3">
              <input className={inputClass} type="number" min="0" step="any" value={tradeForm.tp3} onChange={(e) => setTradeForm({ ...tradeForm, tp3: e.target.value })} />
            </Field>
            <div className="sm:col-span-2">
              <Field label="Note">
                <input className={inputClass} value={tradeForm.note} onChange={(e) => setTradeForm({ ...tradeForm, note: e.target.value })} placeholder="Why this trade?" />
              </Field>
            </div>
          </div>
          <div className="flex items-center justify-end gap-2 border-t border-[var(--d3-line)] px-5 py-3">
            <button
              type="button"
              onClick={() => setTradeOpen(false)}
              className="rounded-lg border border-[var(--d3-line-2)] px-3.5 py-2 text-[13px] text-[var(--d3-text-2)] hover:text-[var(--d3-text)]"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={() => void submitTrade()}
              disabled={busy || !tradeForm.entry || !tradeForm.stop || !tradeForm.size}
              className="rounded-lg bg-[var(--accent)] px-4 py-2 text-[13px] font-semibold text-[var(--ink-solid-on)] disabled:opacity-50"
            >
              {busy ? "Saving…" : "Save trade"}
            </button>
          </div>
        </Panel>
      ) : null}

      {tab === "Tracking" ? (
        me.data && !canSignals ? (
          <PlanLocked
            title="Tracking follows the signals feed"
            body="The live desk feed and the tracking list are included with Pro and Premium. Your own trades, journal and alerts stay available on every plan."
          />
        ) : (
          <div className="space-y-4">
            <Async query={feed}>
              {(data) => {
                const active = data.signals.filter((row) => ACTIVE_SIGNAL.has(row.state));
                return (
                  <div className="space-y-3">
                    <div className="flex items-center justify-between gap-3">
                      <SectionTitle right={<span className="font-mono text-[11px] text-[var(--d3-text-3)]">{active.length} active</span>}>
                        Tracking · desk feed
                      </SectionTitle>
                    </div>
                    {active.length ? (
                      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                        {active.map((row) => <SignalCard key={row.id} row={row} />)}
                      </div>
                    ) : (
                      <Panel>
                        <Empty>
                          Nothing is being tracked right now.{" "}
                          <Link href="/dashboard/terminal" className="text-[var(--accent)] underline-offset-4 hover:underline">
                            Run Analyze in the Terminal
                          </Link>{" "}
                          to start a plan.
                        </Empty>
                      </Panel>
                    )}
                  </div>
                );
              }}
            </Async>

            <Async query={telegram}>
              {(tg) => (
                <Panel className="!p-0">
                  <div className="flex flex-col gap-3 px-5 py-4 sm:flex-row sm:items-center">
                    <span
                      className={cn(
                        "grid h-10 w-10 shrink-0 place-items-center rounded-xl border",
                        tg.linked
                          ? "border-[var(--bull)]/30 bg-[var(--bull)]/10 text-[var(--bull)]"
                          : "border-[var(--d3-line-2)] text-[var(--d3-text-3)]",
                      )}
                    >
                      {tg.linked ? <ShieldCheck className="h-4.5 w-4.5" /> : <BellRing className="h-4.5 w-4.5" />}
                    </span>
                    <div className="min-w-0 flex-1">
                      <p className="flex flex-wrap items-center gap-2 text-[13.5px] font-medium text-[var(--d3-text)]">
                        Alerts delivery
                        <Badge tone={tg.linked ? "jade" : tg.configured ? "gold" : "warn"}>
                          {tg.linked ? "Telegram linked" : tg.configured ? "ready to link" : "not configured"}
                        </Badge>
                      </p>
                      <p className="mt-0.5 text-[12.5px] leading-relaxed text-[var(--d3-text-3)]">
                        {tg.linked
                          ? `Alerts and plan re-checks are delivered to chat ${tg.chat_id}.`
                          : tg.configured
                            ? "Connect your Telegram chat in Settings to receive alerts and re-checks."
                            : "This server has no bot token yet, so Telegram delivery is off. In-app alerts still work."}
                      </p>
                    </div>
                    <Link
                      href="/dashboard/settings#telegram"
                      className="shrink-0 rounded-lg border border-[var(--d3-line-2)] px-3 py-1.5 text-[12.5px] text-[var(--d3-text-2)] hover:border-[var(--accent)]/40 hover:text-[var(--d3-text)]"
                    >
                      Telegram settings →
                    </Link>
                  </div>
                </Panel>
              )}
            </Async>
          </div>
        )
      ) : null}

      {tab === "Open" ? (
        <Async query={trades}>
          {(data) => {
            const open = data.trades.filter((t) => !CLOSED_TRADE.has(t.state));
            if (!open.length) {
              return (
                <Panel>
                  <div className="flex flex-col items-center gap-3 py-6 text-center">
                    <span className="grid h-11 w-11 place-items-center rounded-xl border border-[var(--d3-line-2)] text-[var(--d3-text-3)]">
                      <Target className="h-5 w-5" />
                    </span>
                    <div>
                      <p className="text-[14px] font-medium text-[var(--d3-text)]">No open trades</p>
                      <p className="mt-1 text-[13px] text-[var(--d3-text-3)]">
                        Record a trade above or take a checked plan from the Terminal.
                      </p>
                    </div>
                    <div className="flex gap-2">
                      <button
                        type="button"
                        onClick={() => setTradeOpen(true)}
                        className="rounded-lg bg-[var(--accent)] px-3.5 py-2 text-[13px] font-semibold text-[var(--ink-solid-on)]"
                      >
                        Record a trade
                      </button>
                      <Link
                        href="/dashboard/terminal"
                        className="rounded-lg border border-[var(--d3-line-2)] px-3.5 py-2 text-[13px] text-[var(--d3-text-2)] hover:text-[var(--d3-text)]"
                      >
                        Open Terminal
                      </Link>
                    </div>
                  </div>
                </Panel>
              );
            }
            return (
              <div className="grid gap-4 xl:grid-cols-2">
                {open.map((t) => {
                  const buy = t.side === "BUY";
                  const dir = buy ? 1 : -1;
                  const quote = market.quotes[t.symbol];
                  const digits = quote?.digits ?? digitsOf(t.symbol);
                  const price = quote?.price ?? null;
                  const risk = Math.abs(t.entry - t.stop);
                  const liveR = price != null && risk > 0 ? ((price - t.entry) * dir) / risk : null;
                  const target = t.tp1 ?? t.tp2 ?? null;
                  const progress =
                    price != null && target != null && Math.abs(target - t.stop) > 0
                      ? Math.max(0, Math.min(100, (((price - t.stop) * dir) / ((target - t.stop) * dir)) * 100))
                      : null;
                  const rr = target != null && risk > 0 ? Math.abs(target - t.entry) / risk : null;
                  return (
                    <Panel key={t.id} className="!p-0 overflow-hidden">
                      <div className="flex">
                        <span aria-hidden className="w-[3px] shrink-0" style={{ background: buy ? "var(--bull)" : "var(--bear)", opacity: 0.8 }} />
                        <div className="min-w-0 flex-1">
                          <div className="flex flex-wrap items-center gap-2.5 border-b border-[var(--d3-line)] px-4 py-3">
                            <PairMark symbol={t.symbol} size={32} status="open" />
                            <span className="font-display text-[17px] font-bold tracking-tight text-[var(--d3-text)]">{t.symbol}</span>
                            <Badge tone={buy ? "bull" : "bear"}>{t.side}</Badge>
                            <span className="rounded-md border border-[var(--d3-line-2)] px-1.5 py-[2px] font-mono text-[11px] text-[var(--d3-text-2)]">
                              {t.size} lots
                            </span>
                            <span className="ml-auto flex items-center gap-2">
                              {price != null ? (
                                <span className="font-mono text-[11.5px] tabular-nums text-[var(--d3-text-3)]">
                                  last <span className="text-[var(--d3-text)]">{fmtPrice(price, digits)}</span>
                                </span>
                              ) : (
                                <span className="font-mono text-[11px] text-[var(--d3-text-3)]">feed offline</span>
                              )}
                              {liveR != null ? (
                                <span
                                  className={cn(
                                    "rounded-md border px-2 py-0.5 font-mono text-[11.5px] font-semibold tabular-nums",
                                    liveR >= 0
                                      ? "border-[var(--bull)]/30 bg-[var(--bull)]/10 text-[var(--bull)]"
                                      : "border-[var(--bear)]/30 bg-[var(--bear)]/10 text-[var(--bear)]",
                                  )}
                                >
                                  {fmtR(liveR)}
                                </span>
                              ) : null}
                            </span>
                          </div>

                          <div className="grid grid-cols-2 gap-2 px-4 py-3 sm:grid-cols-4 lg:grid-cols-5">
                            <LevelBox label="Entry" value={fmtPrice(t.entry, digits)} />
                            <LevelBox label="Stop" value={fmtPrice(t.stop, digits)} tone="bear" />
                            <LevelBox label="TP1" value={t.tp1 != null ? fmtPrice(t.tp1, digits) : "—"} tone="bull" />
                            <LevelBox label="TP2" value={t.tp2 != null ? fmtPrice(t.tp2, digits) : "—"} tone="bull" />
                            <LevelBox label="TP3" value={t.tp3 != null ? fmtPrice(t.tp3, digits) : "—"} tone="bull" />
                          </div>

                          <div className="px-4 pb-3">
                            <div className="flex items-center justify-between font-mono text-[10.5px] tracking-[0.06em] text-[var(--d3-text-3)] uppercase">
                              <span>{progress != null ? "Stop → TP1 progress" : "Opened " + when(t.opened_at)}</span>
                              <span>{rr != null ? `R:R 1:${rr.toFixed(2)}` : ""}</span>
                            </div>
                            {progress != null ? (
                              <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-[var(--d3-surface-2)]">
                                <div
                                  className="h-full rounded-full transition-[width] duration-500"
                                  style={{
                                    width: `${progress}%`,
                                    background: progress >= 50 ? "var(--bull)" : "var(--warn)",
                                  }}
                                />
                              </div>
                            ) : null}
                            {t.note ? (
                              <p className="mt-2 line-clamp-2 text-[12px] leading-relaxed text-[var(--d3-text-3)]">{t.note}</p>
                            ) : null}
                          </div>

                          <div className="flex items-center gap-2 border-t border-[var(--d3-line)] px-4 py-2.5">
                            <button
                              type="button"
                              onClick={() => {
                                setClosingId(closingId === t.id ? null : t.id);
                                setCloseExit("");
                                setCloseState("closed");
                              }}
                              className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--accent)]/40 bg-[var(--accent-soft)] px-3 py-1.5 text-[12.5px] font-medium text-[var(--accent)]"
                            >
                              {closingId === t.id ? <X className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
                              {closingId === t.id ? "Cancel" : "Close trade"}
                            </button>
                            <span className="font-mono text-[10.5px] text-[var(--d3-text-3)]">opened {when(t.opened_at)}</span>
                            <button
                              type="button"
                              onClick={() => void removeTrade(t.id)}
                              aria-label="Delete trade"
                              className="ml-auto rounded-md border border-[var(--d3-line-2)] p-1.5 text-[var(--d3-text-3)] transition-colors hover:border-[var(--bear)]/40 hover:text-[var(--bear)]"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          </div>

                          {closingId === t.id ? (
                            <div className="flex flex-wrap items-end gap-2.5 border-t border-[var(--d3-line)] bg-[var(--d3-surface-2)]/50 px-4 py-3">
                              <div className="w-[140px]">
                                <Field label="Exit price">
                                  <input className={inputClass} type="number" step="any" value={closeExit} onChange={(e) => setCloseExit(e.target.value)} />
                                </Field>
                              </div>
                              <div className="w-[160px]">
                                <Field label="Outcome">
                                  <select className={inputClass} value={closeState} onChange={(e) => setCloseState(e.target.value)}>
                                    {CLOSE_STATES.map((s) => <option key={s} value={s}>{s.replace(/_/g, " ")}</option>)}
                                  </select>
                                </Field>
                              </div>
                              <button
                                type="button"
                                onClick={() => void submitClose(t.id)}
                                disabled={busy || !closeExit}
                                className="rounded-lg bg-[var(--accent)] px-3.5 py-2 text-[12.5px] font-semibold text-[var(--ink-solid-on)] disabled:opacity-50"
                              >
                                {busy ? "Saving…" : "Save result"}
                              </button>
                            </div>
                          ) : null}
                        </div>
                      </div>
                    </Panel>
                  );
                })}
              </div>
            );
          }}
        </Async>
      ) : null}

      {tab === "History" ? (
        <Async query={trades}>
          {(data) => {
            const closed = data.trades
              .filter((t) => CLOSED_TRADE.has(t.state))
              .sort((a, b) => (b.closed_at ?? 0) - (a.closed_at ?? 0));
            if (!closed.length) {
              return (
                <Panel>
                  <Empty>No closed trades yet. Close an open position or record one above to start your history.</Empty>
                </Panel>
              );
            }
            const histWins = closed.filter((t) => (t.r_multiple ?? 0) > 0).length;
            const histR = closed.reduce((sum, t) => sum + (t.r_multiple ?? 0), 0);
            return (
              <Panel className="!p-0 overflow-hidden">
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--d3-line)] px-5 py-4">
                  <SectionTitle>Closed trades</SectionTitle>
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone="neutral">{closed.length} closed</Badge>
                    <Badge tone={histWins * 2 >= closed.length ? "bull" : "bear"}>
                      {histWins}W · {closed.length - histWins}L
                    </Badge>
                    <span
                      className={cn(
                        "rounded-md border px-2 py-1 font-mono text-[12px] font-semibold tabular-nums",
                        histR > 0
                          ? "border-[var(--bull)]/30 bg-[var(--bull)]/10 text-[var(--bull)]"
                          : "border-[var(--bear)]/30 bg-[var(--bear)]/10 text-[var(--bear)]",
                      )}
                    >
                      {fmtR(histR)}
                    </span>
                  </div>
                </div>
                <div className="divide-y divide-[var(--d3-line)]">
                  {closed.map((t: TradeRow) => {
                    const win = (t.r_multiple ?? 0) > 0;
                    const exit = t.exit ?? t.exit_price ?? null;
                    const digits = digitsOf(t.symbol);
                    return (
                      <div
                        key={t.id}
                        className="flex items-center gap-3 px-5 py-3 transition-colors hover:bg-[color-mix(in_srgb,var(--d3-text)_3%,transparent)]"
                      >
                        <PairMark symbol={t.symbol} size={32} status={win ? "win" : "loss"} />
                        <div className="min-w-0 flex-1">
                          <p className="flex flex-wrap items-center gap-2 font-mono text-[13px]">
                            <span className="font-semibold text-[var(--d3-text)]">{t.symbol}</span>
                            <Badge tone={t.side === "BUY" ? "bull" : "bear"}>{t.side}</Badge>
                            <span className="text-[var(--d3-text-3)]">
                              {fmtPrice(t.entry, digits)} → {exit != null ? fmtPrice(exit, digits) : "—"}
                            </span>
                            <span className="rounded border border-[var(--d3-line-2)] px-1.5 py-[1px] text-[10.5px] text-[var(--d3-text-3)] capitalize">
                              {String(t.state).replace(/_/g, " ")}
                            </span>
                          </p>
                          <p className="mt-0.5 font-mono text-[10.5px] text-[var(--d3-text-3)]">
                            {t.size} lots · {t.origin} · closed {when(t.closed_at)}
                          </p>
                        </div>
                        <span
                          className={cn(
                            "shrink-0 rounded-lg border px-2.5 py-1 font-mono text-[13px] font-bold tabular-nums",
                            win
                              ? "border-[var(--bull)]/30 bg-[var(--bull)]/10 text-[var(--bull)]"
                              : "border-[var(--bear)]/30 bg-[var(--bear)]/10 text-[var(--bear)]",
                          )}
                        >
                          {fmtR(t.r_multiple)}
                        </span>
                        <button
                          type="button"
                          onClick={() => void removeTrade(t.id)}
                          aria-label="Delete trade"
                          className="shrink-0 rounded-md border border-transparent p-1.5 text-[var(--d3-text-3)] transition-colors hover:border-[var(--bear)]/40 hover:text-[var(--bear)]"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    );
                  })}
                </div>
              </Panel>
            );
          }}
        </Async>
      ) : null}

      {tab === "Journal" ? (
        <div className="space-y-4">
          <Async query={journal}>
            {(data) => {
              const entries = data.entries;
              const rated = entries.filter((entry) => typeof entry.rating === "number");
              const avgRating = rated.length
                ? rated.reduce((sum, entry) => sum + (entry.rating ?? 0), 0) / rated.length
                : null;
              const linked = entries.filter((entry) => entry.trade_id).length;
              const week = entries.filter((entry) => entry.created_at >= Date.now() - 7 * 86_400_000).length;
              const reviewed = entries.filter((entry) => entry.thesis || entry.review || entry.lesson).length;
              return (
                <div className="flex flex-wrap items-center gap-x-5 gap-y-1.5 rounded-xl border border-[var(--d3-line)] bg-[var(--d3-surface)]/70 px-4 py-2.5 font-mono text-[11px] text-[var(--d3-text-3)]">
                  <span className="flex items-center gap-1.5 tracking-[0.1em] text-[var(--d3-text-2)] uppercase">
                    <NotebookPen className="h-3.5 w-3.5 text-[var(--accent)]" /> Journal
                  </span>
                  <span>
                    Entries <b className="font-semibold text-[var(--d3-text)]">{entries.length}</b>
                  </span>
                  <span>
                    This week <b className="font-semibold text-[var(--d3-text)]">{week}</b>
                  </span>
                  <span>
                    Avg execution{" "}
                    <b className="font-semibold text-[var(--d3-text)]">
                      {avgRating != null ? `${avgRating.toFixed(1)}/5` : "—"}
                    </b>
                  </span>
                  <span>
                    Linked trades <b className="font-semibold text-[var(--d3-text)]">{linked}</b>
                  </span>
                  <span>
                    Structured reviews <b className="font-semibold text-[var(--d3-text)]">{reviewed}</b>
                  </span>
                </div>
              );
            }}
          </Async>

          <div className="grid gap-4 lg:grid-cols-[380px_minmax(0,1fr)] lg:items-start">
            <div
              id="journal-editor"
              className="scroll-mt-24 lg:sticky lg:top-4 lg:max-h-[calc(100vh-2rem)] lg:overflow-y-auto lg:rounded-2xl"
            >
              <Panel className="!p-0 overflow-hidden">
                <div className="border-b border-[var(--d3-line)] px-5 py-4">
                  <SectionTitle right={<NotebookPen className="h-4 w-4 text-[var(--accent)]" />}>
                    {editingId ? "Edit journal entry" : "New journal entry"}
                  </SectionTitle>
                  <p className="-mt-3 text-[12.5px] leading-relaxed text-[var(--d3-text-3)]">
                    {editingId
                      ? "Update the review, rating or tags, then save."
                      : "A structured trade review: why you took it, what happened, what you will change."}
                  </p>
                </div>
                <div className="space-y-3.5 px-5 py-4">
                  <div className="flex items-center gap-3 rounded-xl border border-[var(--d3-line)] bg-[var(--d3-surface-2)]/70 px-3 py-2.5">
                    <PairMark symbol={jSymbol} size={40} status={jSide === "BUY" ? "win" : "loss"} />
                    <div className="min-w-0 flex-1">
                      <p className="font-display text-[15px] leading-none font-bold tracking-tight text-[var(--d3-text)]">
                        {jSymbol}
                      </p>
                      <p className="mt-1 font-mono text-[10.5px] text-[var(--d3-text-3)]">
                        {jTimeframe} · {jTradeId ? "linked to a trade" : "note only"}
                      </p>
                    </div>
                    <Badge tone={jSide === "BUY" ? "bull" : "bear"}>{jSide}</Badge>
                  </div>

                  <div className="grid grid-cols-3 gap-2.5">
                    <Field label="Symbol">
                      <select className={inputClass} value={jSymbol} onChange={(e) => setJSymbol(e.target.value)}>
                        {SYMBOLS.map((s) => (
                          <option key={s} value={s}>
                            {s}
                          </option>
                        ))}
                      </select>
                    </Field>
                    <Field label="Side">
                      <select className={inputClass} value={jSide} onChange={(e) => setJSide(e.target.value)}>
                        <option value="BUY">BUY</option>
                        <option value="SELL">SELL</option>
                      </select>
                    </Field>
                    <Field label="Timeframe">
                      <select className={inputClass} value={jTimeframe} onChange={(e) => setJTimeframe(e.target.value)}>
                        {J_TIMEFRAMES.map((tf) => (
                          <option key={tf} value={tf}>
                            {tf}
                          </option>
                        ))}
                      </select>
                    </Field>
                  </div>

                  <Field label="Link to trade (optional)">
                    <select className={inputClass} value={jTradeId} onChange={(e) => setJTradeId(e.target.value)}>
                      <option value="">Note only — no linked trade</option>
                      {tradeRows.map((t) => (
                        <option key={t.id} value={t.id}>
                          {t.symbol} {t.side} · {String(t.state).replace(/_/g, " ")}
                          {t.r_multiple != null ? ` · ${fmtR(t.r_multiple)}` : ""} · {when(t.opened_at)}
                        </option>
                      ))}
                    </select>
                  </Field>

                  <Field label="Setup / strategy">
                    <input
                      className={inputClass}
                      value={jSetup}
                      maxLength={60}
                      onChange={(e) => setJSetup(e.target.value)}
                      placeholder="e.g. Pullback to 20 EMA"
                    />
                  </Field>

                  <div>
                    <p className="d3-label mb-1.5 block text-[13px]">Execution rating</p>
                    <div className="flex items-center gap-2 rounded-lg border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-3 py-2">
                      <div className="flex items-center gap-1">
                        {[1, 2, 3, 4, 5].map((n) => (
                          <button
                            key={n}
                            type="button"
                            onClick={() => setJRating(jRating === n ? null : n)}
                            aria-label={`${n} of 5 — ${RATING_LABELS[n]}`}
                            className="d3-focus rounded p-0.5 transition-transform hover:scale-110"
                          >
                            <Star
                              className={cn(
                                "h-5 w-5",
                                jRating != null && n <= jRating
                                  ? "fill-[var(--accent)] text-[var(--accent)]"
                                  : "text-[var(--d3-line-2)]",
                              )}
                            />
                          </button>
                        ))}
                      </div>
                      <span className="font-mono text-[11px] text-[var(--d3-text-3)]">
                        {jRating ? `${jRating}/5 · ${RATING_LABELS[jRating]}` : "unrated"}
                      </span>
                    </div>
                  </div>

                  <Field label="Thesis — why I entered">
                    <textarea
                      className={cn(inputClass, "min-h-[84px] resize-y leading-relaxed")}
                      value={jThesis}
                      maxLength={4000}
                      onChange={(e) => setJThesis(e.target.value)}
                      placeholder="Bias, level, confirmation, invalidation…"
                    />
                  </Field>
                  <Field label="Execution — what happened">
                    <textarea
                      className={cn(inputClass, "min-h-[84px] resize-y leading-relaxed")}
                      value={jReview}
                      maxLength={4000}
                      onChange={(e) => setJReview(e.target.value)}
                      placeholder="Fill, management, outcome, how the market behaved…"
                    />
                  </Field>
                  <Field label="Lesson — what to repeat or change">
                    <textarea
                      className={cn(inputClass, "min-h-[74px] resize-y leading-relaxed")}
                      value={jLesson}
                      maxLength={4000}
                      onChange={(e) => setJLesson(e.target.value)}
                      placeholder="One concrete rule for next time…"
                    />
                  </Field>
                  <Field label="Additional notes">
                    <textarea
                      className={cn(inputClass, "min-h-[64px] resize-y leading-relaxed")}
                      value={jBody}
                      maxLength={4000}
                      onChange={(e) => setJBody(e.target.value)}
                      placeholder="Anything else — notes saved from the Terminal land here."
                    />
                  </Field>

                  <div>
                    <p className="d3-label mb-1.5 block text-[13px]">Tags</p>
                    <div className="flex items-center gap-1.5">
                      <input
                        className={cn(inputClass, "h-9 py-1.5")}
                        value={jTagDraft}
                        maxLength={24}
                        onChange={(e) => setJTagDraft(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" || e.key === ",") {
                            e.preventDefault();
                            addJournalTag(jTagDraft);
                          }
                        }}
                        placeholder="Add a tag and press Enter"
                      />
                      <button
                        type="button"
                        onClick={() => addJournalTag(jTagDraft)}
                        disabled={!jTagDraft.trim()}
                        className="h-9 shrink-0 rounded-lg border border-[var(--d3-line-2)] px-3 text-[12.5px] text-[var(--d3-text-2)] hover:text-[var(--d3-text)] disabled:opacity-40"
                      >
                        Add
                      </button>
                    </div>
                    {jTags.length ? (
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {jTags.map((tag) => (
                          <button
                            key={tag}
                            type="button"
                            onClick={() => toggleJournalTag(tag)}
                            className="inline-flex items-center gap-1 rounded-full border border-[var(--accent)]/50 bg-[var(--accent-soft)] px-2 py-0.5 font-mono text-[10.5px] text-[var(--accent)]"
                          >
                            #{tag}
                            <X className="h-2.5 w-2.5" />
                          </button>
                        ))}
                      </div>
                    ) : null}
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {PRESET_TAGS.map((tag) => (
                        <button
                          key={tag}
                          type="button"
                          onClick={() => toggleJournalTag(tag)}
                          className={cn(
                            "rounded-full border px-2 py-0.5 font-mono text-[10.5px] transition-colors",
                            jTags.includes(tag)
                              ? "border-[var(--accent)]/50 bg-[var(--accent-soft)] text-[var(--accent)]"
                              : "border-[var(--d3-line-2)] text-[var(--d3-text-3)] hover:text-[var(--d3-text)]",
                          )}
                        >
                          {tag}
                        </button>
                      ))}
                    </div>
                  </div>

                  <p className="font-mono text-[10.5px] leading-relaxed text-[var(--d3-text-3)]">
                    At least one of thesis / execution / lesson / notes is required · plain text · line breaks kept
                  </p>

                  <div className="flex items-center gap-2 pt-1">
                    <button
                      type="button"
                      onClick={() => void submitJournal()}
                      disabled={
                        busy ||
                        !jSetup.trim() ||
                        !(jThesis.trim() || jReview.trim() || jLesson.trim() || jBody.trim())
                      }
                      className="flex-1 rounded-lg bg-[var(--accent)] px-4 py-2.5 text-[13px] font-semibold text-[var(--ink-solid-on)] transition-opacity disabled:opacity-50"
                    >
                      {busy ? "Saving…" : editingId ? "Update entry" : "Save journal entry"}
                    </button>
                    {editingId ||
                    jSetup ||
                    jBody ||
                    jThesis ||
                    jReview ||
                    jLesson ||
                    jTags.length ? (
                      <button
                        type="button"
                        onClick={resetJournalForm}
                        className="rounded-lg border border-[var(--d3-line-2)] px-3.5 py-2.5 text-[12.5px] text-[var(--d3-text-2)] hover:text-[var(--d3-text)]"
                      >
                        Cancel
                      </button>
                    ) : null}
                  </div>
                </div>
              </Panel>
            </div>

            <Async query={journal}>
              {(data) => {
                const query = jQuery.trim().toLowerCase();
                const allTags = Array.from(new Set(data.entries.flatMap((entry) => entry.tags ?? []))).sort();
                const filtered = data.entries.filter((entry) => {
                  if (jSideFilter !== "All" && entry.side !== jSideFilter) return false;
                  if (jSymbolFilter !== "All" && entry.symbol !== jSymbolFilter) return false;
                  if (jTagFilter && !(entry.tags ?? []).includes(jTagFilter)) return false;
                  if (query) {
                    const haystack = [
                      entry.symbol,
                      entry.setup,
                      entry.thesis ?? "",
                      entry.review ?? "",
                      entry.lesson ?? "",
                      entry.body,
                      ...(entry.tags ?? []),
                    ]
                      .join(" ")
                      .toLowerCase();
                    if (!haystack.includes(query)) return false;
                  }
                  return true;
                });
                const groups: Array<{ label: string; items: JournalRow[] }> = [];
                for (const entry of filtered) {
                  const label = dayLabel(entry.created_at);
                  const last = groups[groups.length - 1];
                  if (last && last.label === label) last.items.push(entry);
                  else groups.push({ label, items: [entry] });
                }
                const filtering =
                  Boolean(query) || jSideFilter !== "All" || jSymbolFilter !== "All" || jTagFilter !== null;
                return (
                  <Panel className="!p-0 overflow-hidden">
                    <div className="border-b border-[var(--d3-line)] px-5 py-4">
                      <div className="flex flex-wrap items-center justify-between gap-3">
                        <SectionTitle>Journal entries</SectionTitle>
                        <Badge tone="neutral">
                          {filtering ? `${filtered.length} of ${data.entries.length}` : `${data.entries.length} entries`}
                        </Badge>
                      </div>
                      <div className="-mt-1 flex flex-wrap items-center gap-2">
                        <div className="relative min-w-[190px] flex-1">
                          <Search className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-[var(--d3-text-3)]" />
                          <input
                            value={jQuery}
                            onChange={(e) => setJQuery(e.target.value)}
                            placeholder="Search setups, reviews, lessons, tags…"
                            aria-label="Search the journal"
                            className={cn(inputClass, "h-9 py-1.5 pl-8 text-[12.5px]")}
                          />
                        </div>
                        <div className="flex items-center gap-1 rounded-lg border border-[var(--d3-line-2)] bg-[var(--d3-surface-2)] p-0.5">
                          {(["All", "BUY", "SELL"] as const).map((side) => (
                            <button
                              key={side}
                              type="button"
                              onClick={() => setJSideFilter(side)}
                              className={cn(
                                "rounded-md px-2.5 py-1 font-mono text-[11px] tracking-[0.06em] uppercase transition-colors",
                                jSideFilter === side
                                  ? "bg-[var(--accent-soft)] text-[var(--accent)]"
                                  : "text-[var(--d3-text-3)] hover:text-[var(--d3-text)]",
                              )}
                            >
                              {side}
                            </button>
                          ))}
                        </div>
                        <select
                          value={jSymbolFilter}
                          onChange={(e) => setJSymbolFilter(e.target.value)}
                          aria-label="Filter journal by symbol"
                          className="h-9 rounded-lg border border-[var(--d3-line-2)] bg-[var(--d3-surface-2)] px-2.5 text-[12.5px] text-[var(--d3-text)] outline-none focus:border-[var(--accent)]"
                        >
                          <option value="All">All symbols</option>
                          {SYMBOLS.map((s) => (
                            <option key={s} value={s}>
                              {s}
                            </option>
                          ))}
                        </select>
                      </div>
                      {allTags.length ? (
                        <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
                          <span className="font-mono text-[10px] tracking-[0.1em] text-[var(--d3-text-3)] uppercase">
                            Tag
                          </span>
                          {allTags.map((tag) => (
                            <button
                              key={tag}
                              type="button"
                              onClick={() => setJTagFilter(jTagFilter === tag ? null : tag)}
                              className={cn(
                                "rounded-full border px-2 py-0.5 font-mono text-[10.5px] transition-colors",
                                jTagFilter === tag
                                  ? "border-[var(--accent)]/50 bg-[var(--accent-soft)] text-[var(--accent)]"
                                  : "border-[var(--d3-line-2)] text-[var(--d3-text-3)] hover:text-[var(--d3-text)]",
                              )}
                            >
                              #{tag}
                            </button>
                          ))}
                        </div>
                      ) : null}
                    </div>

                    {data.entries.length === 0 ? (
                      <div className="px-5 py-6">
                        <Empty>
                          No journal entries yet. Save a card from the Terminal with Journal, or write your first trade
                          review on the left.
                        </Empty>
                      </div>
                    ) : filtered.length === 0 ? (
                      <div className="flex flex-col items-center gap-3 px-5 py-8 text-center">
                        <p className="text-[13px] text-[var(--d3-text-3)]">No entries match these filters.</p>
                        <button
                          type="button"
                          onClick={() => {
                            setJQuery("");
                            setJSideFilter("All");
                            setJSymbolFilter("All");
                            setJTagFilter(null);
                          }}
                          className="rounded-lg border border-[var(--d3-line-2)] px-3 py-1.5 text-[12.5px] text-[var(--d3-text-2)] hover:text-[var(--d3-text)]"
                        >
                          Clear filters
                        </button>
                      </div>
                    ) : (
                      <div>
                        {groups.map((group) => (
                          <section key={group.label}>
                            <div className="flex items-center gap-3 border-b border-[var(--d3-line)] bg-[var(--d3-surface-2)]/50 px-5 py-1.5">
                              <span className="font-mono text-[10.5px] font-medium tracking-[0.12em] text-[var(--d3-text-3)] uppercase">
                                {group.label}
                              </span>
                              <span className="h-px flex-1 bg-[var(--d3-line)]" />
                              <span className="font-mono text-[10.5px] text-[var(--d3-text-3)]">
                                {group.items.length}
                              </span>
                            </div>
                            <div className="divide-y divide-[var(--d3-line)]">
                              {group.items.map((entry) => {
                                const buy = entry.side === "BUY";
                                const digits = digitsOf(entry.symbol);
                                const trade = entry.trade ?? null;
                                const tradeWin = trade?.r_multiple != null ? trade.r_multiple > 0 : null;
                                const status = trade
                                  ? tradeWin == null
                                    ? ("open" as const)
                                    : tradeWin
                                      ? ("win" as const)
                                      : ("loss" as const)
                                  : undefined;
                                const rating = entry.rating ?? null;
                                const sections = (
                                  [
                                    ["Thesis", entry.thesis],
                                    ["Execution", entry.review],
                                    ["Lesson", entry.lesson],
                                    ["Notes", entry.body],
                                  ] as Array<[string, string | null | undefined]>
                                ).filter((row): row is [string, string] => Boolean(row[1] && row[1].trim()));
                                const editing = editingId === entry.id;
                                return (
                                  <article
                                    key={entry.id}
                                    className={cn(
                                      "relative px-5 py-4 transition-colors",
                                      editing
                                        ? "bg-[var(--accent-soft)]/25"
                                        : "hover:bg-[color-mix(in_srgb,var(--d3-text)_2.5%,transparent)]",
                                    )}
                                  >
                                    <span
                                      aria-hidden
                                      className="absolute inset-y-0 left-0 w-[3px]"
                                      style={{ background: buy ? "var(--bull)" : "var(--bear)", opacity: 0.75 }}
                                    />
                                    <div className="flex items-start gap-3.5">
                                      <PairMark symbol={entry.symbol} size={36} status={status} className="mt-0.5" />
                                      <div className="min-w-0 flex-1">
                                        <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-2">
                                          <div className="min-w-0">
                                            <div className="flex flex-wrap items-center gap-2">
                                              <span className="font-display text-[15px] font-bold tracking-tight text-[var(--d3-text)]">
                                                {entry.symbol}
                                              </span>
                                              {entry.timeframe ? (
                                                <span className="rounded border border-[var(--d3-line-2)] px-1.5 py-[1px] font-mono text-[10.5px] text-[var(--d3-text-3)]">
                                                  {entry.timeframe}
                                                </span>
                                              ) : null}
                                              <Badge tone={buy ? "bull" : "bear"}>{entry.side}</Badge>
                                              {rating ? <Stars value={rating} /> : null}
                                              {editing ? <Badge tone="gold">editing</Badge> : null}
                                            </div>
                                            <p className="mt-1 text-[13.5px] font-medium text-[var(--d3-text)]">
                                              {entry.setup}
                                            </p>
                                          </div>
                                          <div className="flex shrink-0 items-center gap-0.5">
                                            <span className="mr-1.5 font-mono text-[10.5px] text-[var(--d3-text-3)]">
                                              {new Date(entry.created_at).toLocaleTimeString([], {
                                                hour: "2-digit",
                                                minute: "2-digit",
                                              })}
                                            </span>
                                            <button
                                              type="button"
                                              title="Edit entry"
                                              aria-label="Edit journal entry"
                                              onClick={() => startEdit(entry)}
                                              className="rounded-md border border-transparent p-1.5 text-[var(--d3-text-3)] transition-colors hover:border-[var(--d3-line-2)] hover:text-[var(--d3-text)]"
                                            >
                                              <Pencil className="h-3.5 w-3.5" />
                                            </button>
                                            <button
                                              type="button"
                                              title="Delete entry"
                                              aria-label="Delete journal entry"
                                              onClick={() => setDeleteId(deleteId === entry.id ? null : entry.id)}
                                              className="rounded-md border border-transparent p-1.5 text-[var(--d3-text-3)] transition-colors hover:border-[var(--bear)]/40 hover:text-[var(--bear)]"
                                            >
                                              <Trash2 className="h-3.5 w-3.5" />
                                            </button>
                                            <button
                                              type="button"
                                              title="Copy note"
                                              aria-label="Copy journal entry"
                                              onClick={() => void copyNote(entry)}
                                              className="rounded-md border border-transparent p-1.5 text-[var(--d3-text-3)] transition-colors hover:border-[var(--d3-line-2)] hover:text-[var(--d3-text)]"
                                            >
                                              {copiedId === entry.id ? (
                                                <Check className="h-3.5 w-3.5 text-[var(--bull)]" />
                                              ) : (
                                                <Copy className="h-3.5 w-3.5" />
                                              )}
                                            </button>
                                          </div>
                                        </div>

                                        {trade ? (
                                          <div className="mt-2.5 flex flex-wrap items-center gap-2 rounded-lg border border-[var(--d3-line)] bg-[var(--d3-surface-2)]/70 px-3 py-1.5 font-mono text-[11px]">
                                            <Link2 className="h-3.5 w-3.5 shrink-0 text-[var(--d3-text-3)]" />
                                            <span className="text-[10px] tracking-[0.08em] text-[var(--d3-text-3)] uppercase">
                                              Linked trade
                                            </span>
                                            <span className="text-[var(--d3-text-2)]">
                                              {entry.symbol} {trade.side} · {fmtPrice(trade.entry, digits)} →{" "}
                                              {trade.exit != null ? fmtPrice(trade.exit, digits) : "open"}
                                            </span>
                                            <span className="rounded border border-[var(--d3-line-2)] px-1.5 py-[1px] text-[10.5px] text-[var(--d3-text-3)] capitalize">
                                              {String(trade.state).replace(/_/g, " ")}
                                            </span>
                                            {trade.r_multiple != null ? (
                                              <span
                                                className={cn(
                                                  "rounded-md border px-2 py-0.5 font-semibold tabular-nums",
                                                  tradeWin
                                                    ? "border-[var(--bull)]/30 bg-[var(--bull)]/10 text-[var(--bull)]"
                                                    : "border-[var(--bear)]/30 bg-[var(--bear)]/10 text-[var(--bear)]",
                                                )}
                                              >
                                                {fmtR(trade.r_multiple)}
                                              </span>
                                            ) : null}
                                          </div>
                                        ) : null}

                                        {sections.length ? (
                                          <div className="mt-3 space-y-2.5">
                                            {sections.map(([label, text]) => (
                                              <div key={label} className="border-l-2 border-[var(--d3-line-2)] pl-3">
                                                <p className="font-mono text-[10px] tracking-[0.12em] text-[var(--d3-text-3)] uppercase">
                                                  {label}
                                                </p>
                                                <p className="mt-0.5 max-w-[76ch] whitespace-pre-wrap text-[13px] leading-[1.7] text-[var(--d3-text-2)]">
                                                  {text}
                                                </p>
                                              </div>
                                            ))}
                                          </div>
                                        ) : null}

                                        {entry.tags && entry.tags.length ? (
                                          <div className="mt-3 flex flex-wrap gap-1.5">
                                            {entry.tags.map((tag) => (
                                              <button
                                                key={tag}
                                                type="button"
                                                onClick={() => setJTagFilter(jTagFilter === tag ? null : tag)}
                                                className={cn(
                                                  "rounded-full border px-2 py-0.5 font-mono text-[10px] transition-colors",
                                                  jTagFilter === tag
                                                    ? "border-[var(--accent)]/50 bg-[var(--accent-soft)] text-[var(--accent)]"
                                                    : "border-[var(--d3-line)] text-[var(--d3-text-3)] hover:text-[var(--d3-text)]",
                                                )}
                                              >
                                                #{tag}
                                              </button>
                                            ))}
                                          </div>
                                        ) : null}

                                        {deleteId === entry.id ? (
                                          <div className="mt-3 flex flex-wrap items-center gap-2 rounded-lg border border-[var(--bear)]/35 bg-[var(--bear)]/10 px-3 py-2 text-[12.5px] text-[var(--d3-text-2)]">
                                            Delete this journal entry?
                                            <button
                                              type="button"
                                              onClick={() => void deleteJournalEntry(entry)}
                                              className="rounded-md border border-[var(--bear)]/40 px-2.5 py-1 font-mono text-[11px] text-[var(--bear)]"
                                            >
                                              Delete
                                            </button>
                                            <button
                                              type="button"
                                              onClick={() => setDeleteId(null)}
                                              className="rounded-md border border-[var(--d3-line-2)] px-2.5 py-1 font-mono text-[11px] text-[var(--d3-text-2)]"
                                            >
                                              Keep
                                            </button>
                                          </div>
                                        ) : null}

                                        <div className="mt-2.5 flex flex-wrap items-center gap-2 font-mono text-[10px] tracking-[0.06em] text-[var(--d3-text-3)] uppercase">
                                          <span>
                                            {entry.updated_at && entry.updated_at > entry.created_at
                                              ? `Edited ${when(entry.updated_at)}`
                                              : `Logged ${when(entry.created_at)}`}
                                          </span>
                                          {entry.tags && entry.tags.length ? (
                                            <span>· {entry.tags.length} tags</span>
                                          ) : null}
                                        </div>
                                      </div>
                                    </div>
                                  </article>
                                );
                              })}
                            </div>
                          </section>
                        ))}
                      </div>
                    )}
                  </Panel>
                );
              }}
            </Async>
          </div>
        </div>
      ) : null}

      {tab === "Performance" ? (
        me.data && !canSignals ? (
          <PlanLocked
            title="Your performance stats are part of the signals dashboard"
            body="Upgrade to Pro to keep the full performance view (equity curve, win rate, expectancy and per-symbol split) beside the desk's track record."
          />
        ) : (
          <Async query={perf}>
            {(data) => {
              const hasClosed = data.closed > 0;
              return (
                <div className="space-y-4">
                  <div className="grid gap-4 lg:grid-cols-3">
                    <Panel className="!p-0 lg:col-span-2">
                      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[var(--d3-line)] px-5 pt-5 pb-4">
                        <div>
                          <p className="d3-label text-[var(--d3-text-3)]">Your cumulative R</p>
                          <div className="mt-1.5 flex flex-wrap items-baseline gap-2.5">
                            <span
                              className="font-mono text-[2.2rem] leading-none font-bold tracking-tight tabular-nums"
                              style={{ color: data.total_r > 0 ? "var(--bull)" : data.total_r < 0 ? "var(--bear)" : "var(--d3-text)" }}
                            >
                              {hasClosed ? fmtR(data.total_r) : "—"}
                            </span>
                            <span className="font-mono text-[12px] text-[var(--d3-text-3)]">
                              {hasClosed && data.expectancy_r != null
                                ? `expectancy ${fmtR(data.expectancy_r)} / trade`
                                : "close a trade to start the curve"}
                            </span>
                          </div>
                        </div>
                        <button
                          type="button"
                          onClick={() => perf.reload()}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--d3-line-2)] px-2.5 py-1.5 font-mono text-[11px] text-[var(--d3-text-2)] hover:text-[var(--d3-text)]"
                        >
                          <RefreshCw className="h-3 w-3" /> refresh
                        </button>
                      </div>
                      <div className="px-5 pt-4 pb-5">
                        <EquityCurve
                          points={data.equity}
                          height={224}
                          emptyLabel="Close at least two trades to draw your equity curve."
                        />
                      </div>
                      <div className="grid grid-cols-2 gap-2.5 border-t border-[var(--d3-line)] px-5 py-4 sm:grid-cols-3">
                        <LevelBox label="Closed trades" value={String(data.closed)} />
                        <LevelBox label="Wins / losses" value={`${data.wins} / ${data.losses}`} />
                        <LevelBox label="Max drawdown" value={`${data.max_drawdown_r}R`} tone="bear" />
                      </div>
                    </Panel>

                    <Panel className="!p-0">
                      <div className="border-b border-[var(--d3-line)] px-5 pt-5 pb-4">
                        <SectionTitle right={<Badge tone={hasClosed ? (data.win_rate != null && data.win_rate >= 50 ? "bull" : "bear") : "neutral"}>n = {data.closed}</Badge>}>
                          Win rate
                        </SectionTitle>
                        <div className="flex items-baseline gap-2">
                          <span
                            className="font-mono text-[2rem] leading-none font-bold tabular-nums"
                            style={{ color: hasClosed ? (data.win_rate != null && data.win_rate >= 50 ? "var(--bull)" : "var(--bear)") : "var(--d3-text-3)" }}
                          >
                            {data.win_rate != null ? `${data.win_rate}%` : "—"}
                          </span>
                          <span className="font-mono text-[11.5px] text-[var(--d3-text-3)]">
                            {hasClosed ? `${data.wins}W · ${data.losses}L` : "no closed trades yet"}
                          </span>
                        </div>
                      </div>
                      <div className="space-y-4 px-5 py-4">
                        {hasClosed ? (
                          <div className="flex h-2 overflow-hidden rounded-full bg-[var(--d3-surface-2)]">
                            <div className="h-full bg-[var(--bull)]" style={{ width: `${data.win_rate ?? 0}%` }} />
                            <div className="h-full bg-[var(--bear)]" style={{ width: `${100 - (data.win_rate ?? 0)}%` }} />
                          </div>
                        ) : null}
                        <dl className="divide-y divide-[var(--d3-line)] text-[12.5px]">
                          {[
                            ["Trades recorded", `${data.trades}`],
                            ["Expectancy / trade", hasClosed && data.expectancy_r != null ? fmtR(data.expectancy_r) : "—"],
                            ["Max drawdown", `${data.max_drawdown_r}R`],
                            ["Open now", `${data.open.length}`],
                          ].map(([label, value]) => (
                            <div key={label} className="flex items-center justify-between gap-3 py-2">
                              <dt className="text-[var(--d3-text-3)]">{label}</dt>
                              <dd className="font-mono text-[12.5px] font-semibold tabular-nums text-[var(--d3-text)]">{value}</dd>
                            </div>
                          ))}
                        </dl>
                        {!hasClosed ? (
                          <div className="rounded-xl border border-dashed border-[var(--d3-line-2)] bg-[var(--d3-surface-2)]/50 px-3 py-3 text-center text-[12px] text-[var(--d3-text-3)]">
                            Close a trade to see your first stats.
                          </div>
                        ) : null}
                      </div>
                    </Panel>
                  </div>

                  {data.by_symbol.length ? (
                    <Panel className="!p-0 overflow-hidden">
                      <div className="px-5 pt-5 pb-3">
                        <SectionTitle>By symbol</SectionTitle>
                      </div>
                      <div className="divide-y divide-[var(--d3-line)] border-t border-[var(--d3-line)]">
                        {data.by_symbol
                          .slice()
                          .sort((a, b) => b.trades - a.trades)
                          .map((row) => {
                            const rate = row.win_rate ?? (row.trades ? (row.wins / row.trades) * 100 : 0);
                            return (
                              <div key={row.symbol} className="px-5 py-3">
                                <div className="flex items-center justify-between gap-3 font-mono text-[13px]">
                                  <span className="flex items-center gap-2.5">
                                    <PairMark symbol={row.symbol} size={24} />
                                    <span className="font-semibold text-[var(--d3-text)]">{row.symbol}</span>
                                    <span className="text-[11px] text-[var(--d3-text-3)]">
                                      {row.trades} trades · {row.wins}W
                                    </span>
                                  </span>
                                  <span
                                    className={cn(
                                      "font-semibold tabular-nums",
                                      row.total_r > 0 ? "text-[var(--bull)]" : row.total_r < 0 ? "text-[var(--bear)]" : "text-[var(--d3-text-3)]",
                                    )}
                                  >
                                    {fmtR(row.total_r)}
                                  </span>
                                </div>
                                <div className="mt-2 flex items-center gap-2.5">
                                  <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-[var(--d3-surface-2)]">
                                    <div
                                      className="h-full rounded-full"
                                      style={{
                                        width: `${Math.max(0, Math.min(100, rate))}%`,
                                        background: rate >= 50 ? "var(--bull)" : "var(--bear)",
                                        opacity: 0.85,
                                      }}
                                    />
                                  </div>
                                  <span className="w-[42px] text-right font-mono text-[11px] tabular-nums text-[var(--d3-text-3)]">
                                    {rate.toFixed(0)}%
                                  </span>
                                </div>
                              </div>
                            );
                          })}
                      </div>
                    </Panel>
                  ) : null}

                  <Panel>
                    <p className="font-mono text-[11px] leading-relaxed text-[var(--d3-text-3)]">{data.rule}</p>
                  </Panel>
                </div>
              );
            }}
          </Async>
        )
      ) : null}
    </div>
  );
}
