"use client";

/**
 * My Trades — the personal side of the desk.
 *
 * Tracking: plans and trades the desk is still following (live feed rows).
 * Open / History: your recorded trades, with close and remove actions.
 * Journal: saved notes and card reads, with a manual entry form.
 * Performance: your own closed-trade statistics; only closed trades count.
 */

import { useState } from "react";
import Link from "next/link";
import { Bookmark, BellRing, Plus, Trash2, X } from "lucide-react";

import { ActionError, Async, errorMessage } from "@/components/app/async";
import { Badge, Empty, Field, PageHead, Panel, SectionTitle, Sparkline, Stat, Tabs } from "@/components/app/ui";
import type { JournalRow, TradeRow } from "@/lib/desk-api";
import { deskApi } from "@/lib/desk-api";
import { fmtPrice } from "@/lib/market";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

const TABS = ["Tracking", "Open", "History", "Journal", "Performance"] as const;
const SYMBOLS = ["XAUUSD", "BTCUSDT", "ETHUSDT", "EURUSD", "GBPUSD", "NAS100", "USO"];
const CLOSE_STATES = ["closed", "tp1", "tp2", "tp3", "stopped", "tp1_sl", "tp2_sl", "timed_out"] as const;
const CLOSED_TRADE = new Set(["closed", "stopped", "tp1", "tp2", "tp3", "tp1_sl", "tp2_sl", "timed_out"]);
const ACTIVE_SIGNAL = new Set(["pending", "not_filled", "open", "tp1", "tp2_hit"]);

const inputClass =
  "w-full rounded-lg border border-[var(--d3-line-2)] bg-[var(--d3-surface-2)] px-3 py-2 text-[13.5px] text-[var(--d3-text)] outline-none focus:border-[var(--accent)]";

function when(ms: number | null | undefined): string {
  if (!ms) return "—";
  try {
    return new Date(ms).toLocaleString(undefined, { month: "short", day: "2-digit", hour: "2-digit", minute: "2-digit" });
  } catch {
    return "—";
  }
}

function PlanLocked({ title, body }: { title: string; body: string }) {
  return (
    <Panel>
      <SectionTitle right={<Badge tone="gold">upgrade</Badge>}>{title}</SectionTitle>
      <p className="text-[13.5px] leading-relaxed text-[var(--d3-text-2)]">{body}</p>
      <div className="mt-3 flex flex-wrap gap-2">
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
          Open the Terminal →
        </Link>
      </div>
    </Panel>
  );
}

export default function MyTradesPage() {
  const [tab, setTab] = useState<(typeof TABS)[number]>("Tracking");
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
  const [jBody, setJBody] = useState("");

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
      await deskApi.addJournal({ symbol: jSymbol, side: jSide, setup: jSetup.trim(), body: jBody.trim() });
      setJSetup("");
      setJBody("");
      journal.reload();
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-5">
      <PageHead
        eyebrow="My Trades"
        title="Trades, journal and performance"
        sub="The plans the desk is tracking, your recorded trades, the notes behind them and your own closed-trade statistics. A trade without a stop is refused by the API — risk is never optional."
        right={
          <button
            type="button"
            onClick={() => setTradeOpen((v) => !v)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--accent)]/40 bg-[var(--accent-soft)] px-3 py-2 text-[13px] font-medium text-[var(--accent)]"
          >
            {tradeOpen ? <X className="h-3.5 w-3.5" /> : <Plus className="h-3.5 w-3.5" />}
            {tradeOpen ? "Close form" : "Record a trade"}
          </button>
        }
      />

      <Tabs tabs={TABS} active={tab} onChange={(next) => setTab(next as (typeof TABS)[number])} />
      <ActionError message={error} />

      {tradeOpen ? (
        <Panel>
          <SectionTitle right={<span className="font-mono text-[11px] text-[var(--d3-text-3)]">manual record · not a broker order</span>}>
            Record a trade
          </SectionTitle>
          <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-5">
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
          <button
            type="button"
            onClick={() => void submitTrade()}
            disabled={busy || !tradeForm.entry || !tradeForm.stop || !tradeForm.size}
            className="mt-3 rounded-lg bg-[var(--accent)] px-4 py-2 text-[13px] font-semibold text-[var(--ink-solid-on)] disabled:opacity-50"
          >
            {busy ? "Saving…" : "Save trade"}
          </button>
        </Panel>
      ) : null}

      {tab === "Tracking" ? (
        me.data && !canSignals ? (
          <PlanLocked
            title="Tracking follows the signals feed"
            body="The live desk feed and the tracking list are included with Pro and Premium. Your own trades, journal and alerts stay available on every plan."
          />
        ) : (
        <>
          <Async query={feed}>
            {(data) => {
              const active = data.signals.filter((row) => ACTIVE_SIGNAL.has(row.state));
              return (
                <Panel className="!p-0">
                  <div className="px-4 pt-4">
                    <SectionTitle right={<span className="font-mono text-[11px] text-[var(--d3-text-3)]">{active.length} active</span>}>
                      Tracking · desk feed
                    </SectionTitle>
                  </div>
                  {active.length ? (
                    <div className="divide-y divide-[var(--d3-line)]">
                      {active.map((row) => (
                        <div key={row.id} className="flex flex-wrap items-center gap-x-4 gap-y-1.5 px-4 py-2.5">
                          <span className="font-mono text-[14px] font-semibold">{row.symbol}</span>
                          <span className="font-mono text-[12px] text-[var(--d3-text-3)]">{row.timeframe}</span>
                          <Badge tone={row.direction === "BUY" ? "bull" : "bear"}>{row.direction}</Badge>
                          <Badge tone={row.kind === "TRADE_NOW" ? "jade" : "neutral"}>
                            {row.kind === "TRADE_NOW" ? "trade now" : row.kind === "RESTING" ? "resting order" : "plan"}
                          </Badge>
                          <span className="font-mono text-[12px] tabular-nums text-[var(--d3-text-2)]">
                            entry {fmtPrice(row.entry, 2)} · stop {fmtPrice(row.stop, 2)} · tp1 {fmtPrice(row.tp1 ?? row.target, 2)}
                          </span>
                          <span className="ml-auto font-mono text-[11px] tracking-[0.08em] text-[var(--accent)] uppercase">
                            {String(row.state).replace(/_/g, " ")}
                          </span>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div className="px-4 pb-4">
                      <Empty>Nothing is being tracked right now. Run Analyze in the Terminal to start a plan.</Empty>
                    </div>
                  )}
                </Panel>
              );
            }}
          </Async>

          <Async query={telegram}>
            {(tg) => (
              <Panel>
                <SectionTitle right={<BellRing className="h-3.5 w-3.5 text-[var(--accent)]" />}>Alerts delivery</SectionTitle>
                <div className="flex flex-wrap items-center gap-3 text-[13.5px] text-[var(--d3-text-2)]">
                  <Badge tone={tg.linked ? "jade" : tg.configured ? "gold" : "warn"}>
                    {tg.linked ? "Telegram linked" : tg.configured ? "Telegram ready to link" : "Telegram not configured"}
                  </Badge>
                  <span>
                    {tg.linked
                      ? `Alerts and plan re-checks are delivered to chat ${tg.chat_id}.`
                      : tg.configured
                        ? "Connect your Telegram chat in Settings to receive alerts and re-checks."
                        : "This server has no bot token yet, so Telegram delivery is off. In-app alerts still work."}
                  </span>
                  <Link href="/dashboard/settings#telegram" className="ml-auto rounded-lg border border-[var(--d3-line-2)] px-3 py-1.5 text-[12.5px] text-[var(--d3-text-2)] hover:text-[var(--d3-text)]">
                    Open Telegram settings →
                  </Link>
                </div>
              </Panel>
            )}
          </Async>
        </>
        )
      ) : null}

      {tab === "Open" ? (
        <Async query={trades}>
          {(data) => {
            const open = data.trades.filter((t) => !CLOSED_TRADE.has(t.state));
            if (!open.length) return <Panel><Empty>No open trades. Record one above or take a plan from the Terminal.</Empty></Panel>;
            return (
              <div className="space-y-3">
                {open.map((t) => (
                  <Panel key={t.id} className="!p-0">
                    <div className="flex flex-wrap items-center gap-3 px-4 py-3">
                      <span className="font-mono text-[14px] font-semibold">{t.symbol}</span>
                      <Badge tone={t.side === "BUY" ? "bull" : "bear"}>{t.side}</Badge>
                      <span className="font-mono text-[12px] text-[var(--d3-text-3)]">
                        {t.size} lots · entry {fmtPrice(t.entry, 2)} · SL {fmtPrice(t.stop, 2)}
                        {t.tp1 != null ? ` · TP1 ${fmtPrice(t.tp1, 2)}` : ""}
                      </span>
                      <span className="ml-auto flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => {
                            setClosingId(closingId === t.id ? null : t.id);
                            setCloseExit("");
                            setCloseState("closed");
                          }}
                          className="rounded-md border border-[var(--d3-line-2)] px-2.5 py-1.5 text-[12.5px] text-[var(--d3-text-2)] hover:text-[var(--d3-text)]"
                        >
                          {closingId === t.id ? "Cancel" : "Close trade"}
                        </button>
                        <button type="button" onClick={() => void removeTrade(t.id)} aria-label="Delete trade" className="rounded-md border border-[var(--d3-line-2)] p-1.5 text-[var(--d3-text-3)] hover:text-[var(--bear)]">
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </span>
                    </div>
                    {closingId === t.id ? (
                      <div className="flex flex-wrap items-end gap-2 border-t border-[var(--d3-line)] px-4 py-3">
                        <div className="w-[150px]">
                          <Field label="Exit price">
                            <input className={inputClass} type="number" step="any" value={closeExit} onChange={(e) => setCloseExit(e.target.value)} />
                          </Field>
                        </div>
                        <div className="w-[170px]">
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
                          className="rounded-lg bg-[var(--accent)] px-3 py-2 text-[13px] font-semibold text-[var(--ink-solid-on)] disabled:opacity-50"
                        >
                          {busy ? "Saving…" : "Save result"}
                        </button>
                      </div>
                    ) : null}
                  </Panel>
                ))}
              </div>
            );
          }}
        </Async>
      ) : null}

      {tab === "History" ? (
        <Async query={trades}>
          {(data) => {
            const closed = data.trades.filter((t) => CLOSED_TRADE.has(t.state));
            if (!closed.length) return <Panel><Empty>No closed trades yet.</Empty></Panel>;
            return (
              <Panel className="!p-0">
                <div className="overflow-x-auto">
                  <table className="w-full min-w-[640px] text-left font-mono text-[12.5px] tabular-nums">
                    <thead>
                      <tr className="border-b border-[var(--d3-line)] text-[11px] tracking-[0.1em] text-[var(--d3-text-3)] uppercase">
                        <th className="px-4 py-2 font-medium">Symbol</th>
                        <th className="px-3 py-2 font-medium">Side</th>
                        <th className="px-3 py-2 text-right font-medium">Entry</th>
                        <th className="px-3 py-2 text-right font-medium">Exit</th>
                        <th className="px-3 py-2 font-medium">Outcome</th>
                        <th className="px-3 py-2 text-right font-medium">R</th>
                        <th className="px-3 py-2 font-medium">Closed</th>
                        <th className="px-4 py-2" />
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--d3-line)]">
                      {closed.map((t: TradeRow) => {
                        const win = (t.r_multiple ?? 0) > 0;
                        return (
                          <tr key={t.id}>
                            <td className="px-4 py-2 font-semibold">{t.symbol}</td>
                            <td className="px-3 py-2">{t.side}</td>
                            <td className="px-3 py-2 text-right">{fmtPrice(t.entry, 2)}</td>
                            <td className="px-3 py-2 text-right">{t.exit != null ? fmtPrice(t.exit, 2) : "—"}</td>
                            <td className="px-3 py-2">{String(t.state).replace(/_/g, " ")}</td>
                            <td className={cn("px-3 py-2 text-right font-semibold", win ? "text-[var(--bull)]" : "text-[var(--bear)]")}>
                              {t.r_multiple != null ? `${t.r_multiple > 0 ? "+" : ""}${t.r_multiple}R` : "—"}
                            </td>
                            <td className="px-3 py-2 text-[var(--d3-text-3)]">{when(t.closed_at)}</td>
                            <td className="px-4 py-2 text-right">
                              <button type="button" onClick={() => void removeTrade(t.id)} aria-label="Delete trade" className="text-[var(--d3-text-3)] hover:text-[var(--bear)]">
                                <Trash2 className="h-3.5 w-3.5" />
                              </button>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </Panel>
            );
          }}
        </Async>
      ) : null}

      {tab === "Journal" ? (
        <div className="space-y-4">
          <Panel>
            <SectionTitle right={<Bookmark className="h-3.5 w-3.5 text-[var(--accent)]" />}>New journal entry</SectionTitle>
            <div className="grid gap-3 sm:grid-cols-3">
              <Field label="Symbol">
                <select className={inputClass} value={jSymbol} onChange={(e) => setJSymbol(e.target.value)}>
                  {SYMBOLS.map((s) => <option key={s} value={s}>{s}</option>)}
                </select>
              </Field>
              <Field label="Side">
                <select className={inputClass} value={jSide} onChange={(e) => setJSide(e.target.value)}>
                  <option value="BUY">BUY</option>
                  <option value="SELL">SELL</option>
                </select>
              </Field>
              <Field label="Setup">
                <input className={inputClass} value={jSetup} onChange={(e) => setJSetup(e.target.value)} placeholder="e.g. TRADE NOW BUY XAUUSD 15m" />
              </Field>
            </div>
            <div className="mt-3">
              <Field label="Note">
                <textarea className={cn(inputClass, "min-h-[96px] resize-y")} value={jBody} onChange={(e) => setJBody(e.target.value)} placeholder="What did you see? What would you repeat or avoid?" />
              </Field>
            </div>
            <button
              type="button"
              onClick={() => void submitJournal()}
              disabled={busy || !jSetup.trim() || !jBody.trim()}
              className="mt-3 rounded-lg bg-[var(--accent)] px-4 py-2 text-[13px] font-semibold text-[var(--ink-solid-on)] disabled:opacity-50"
            >
              {busy ? "Saving…" : "Add to journal"}
            </button>
          </Panel>

          <Async query={journal}>
            {(data) => (
              <Panel className="!p-0">
                <div className="px-4 pt-4">
                  <SectionTitle right={<span className="font-mono text-[11px] text-[var(--d3-text-3)]">{data.entries.length} entries</span>}>
                    Saved notes
                  </SectionTitle>
                </div>
                {data.entries.length ? (
                  <div className="divide-y divide-[var(--d3-line)]">
                    {data.entries.map((entry: JournalRow) => (
                      <article key={entry.id} className="px-4 py-3">
                        <div className="flex flex-wrap items-center gap-2 font-mono text-[12px]">
                          <span className="font-semibold">{entry.symbol}</span>
                          <Badge tone={entry.side === "BUY" ? "bull" : "bear"}>{entry.side}</Badge>
                          <span className="text-[var(--d3-text-2)]">{entry.setup}</span>
                          <span className="ml-auto text-[11px] text-[var(--d3-text-3)]">{when(entry.created_at)}</span>
                        </div>
                        <p className="mt-1.5 whitespace-pre-wrap text-[13.5px] leading-relaxed text-[var(--d3-text-2)]">{entry.body}</p>
                      </article>
                    ))}
                  </div>
                ) : (
                  <div className="px-4 pb-4"><Empty>No journal entries yet. Save a card from the Terminal or write one above.</Empty></div>
                )}
              </Panel>
            )}
          </Async>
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
          {(data) => (
            <>
              <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                <Stat label="Closed trades (n)" value={data.closed} hint={`${data.wins} wins · ${data.losses} losses`} tone="gold" />
                <Stat
                  label="Win rate"
                  value={data.win_rate != null ? `${data.win_rate}%` : "—"}
                  hint={data.closed ? "closed trades only" : "close a trade to see this"}
                  tone={data.win_rate != null ? (data.win_rate >= 50 ? "bull" : "bear") : undefined}
                />
                <Stat
                  label="Total R"
                  value={data.closed ? `${data.total_r > 0 ? "+" : ""}${data.total_r}R` : "—"}
                  hint={data.expectancy_r != null ? `expectancy ${data.expectancy_r > 0 ? "+" : ""}${data.expectancy_r}R` : "sum of closed R"}
                  tone={data.total_r > 0 ? "bull" : data.total_r < 0 ? "bear" : undefined}
                />
                <Stat label="Max drawdown" value={`${data.max_drawdown_r}R`} hint={`${data.trades} trades recorded`} />
              </div>

              <Panel>
                <SectionTitle>Equity curve (R)</SectionTitle>
                {data.equity.length > 1 ? (
                  <Sparkline points={data.equity} tone={data.total_r >= 0 ? "bull" : "bear"} className="h-16 w-full" />
                ) : (
                  <Empty>Close at least two trades to draw the curve.</Empty>
                )}
                <p className="mt-3 font-mono text-[11px] leading-relaxed text-[var(--d3-text-3)]">{data.rule}</p>
              </Panel>

              {data.by_symbol.length ? (
                <Panel className="!p-0">
                  <div className="px-4 pt-4"><SectionTitle>By symbol</SectionTitle></div>
                  <div className="overflow-x-auto">
                    <table className="w-full min-w-[420px] text-left font-mono text-[12.5px] tabular-nums">
                      <thead>
                        <tr className="border-y border-[var(--d3-line)] text-[11px] tracking-[0.1em] text-[var(--d3-text-3)] uppercase">
                          <th className="px-4 py-2 font-medium">Symbol</th>
                          <th className="px-3 py-2 text-right font-medium">Trades</th>
                          <th className="px-3 py-2 text-right font-medium">Wins</th>
                          <th className="px-3 py-2 text-right font-medium">Win rate</th>
                          <th className="px-4 py-2 text-right font-medium">Total R</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[var(--d3-line)]">
                        {data.by_symbol.map((row) => (
                          <tr key={row.symbol}>
                            <td className="px-4 py-2 font-semibold">{row.symbol}</td>
                            <td className="px-3 py-2 text-right">{row.trades}</td>
                            <td className="px-3 py-2 text-right">{row.wins}</td>
                            <td className="px-3 py-2 text-right">{row.win_rate}%</td>
                            <td className={cn("px-4 py-2 text-right font-semibold", row.total_r > 0 ? "text-[var(--bull)]" : "text-[var(--bear)]")}>
                              {row.total_r > 0 ? "+" : ""}{row.total_r}R
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </Panel>
              ) : null}
            </>
          )}
        </Async>
        )
      ) : null}
    </div>
  );
}
