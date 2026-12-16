"use client";

/**
 * SABAY ANALYTICS — analysis dock.
 *
 * The working card that floats over the bottom-left of the chart, exactly like
 * the reference workspace: four tabs (Analysis / Scan / History / News), the
 * scan controls, and the read itself once it lands. It never shows a number the
 * engine did not produce.
 */

import { useEffect, useState } from "react";
import Link from "next/link";
import { ChevronDown, ChevronUp, Sparkles, Zap } from "lucide-react";
import { OrderTicket } from "@/components/app/terminal/order-ticket";
import { ReasoningPanel } from "@/components/app/terminal/reasoning-panel";
import { DecisionHistory } from "@/components/app/terminal/decision-history";
import { SixAgentsPanel } from "@/components/app/terminal/six-agents-panel";
import { cn } from "@/lib/utils";
import { fmtPrice } from "@/lib/market";
import type { EconEvent, Reasoning, SixAgentOutcome } from "@/lib/analysis-types";

export type ScanState = {
  playbook: string;
  risk: string;
  mode: string;
  target: string;
};

export type ScanRow = {
  id: string;
  symbol: string;
  timeframe: string;
  direction: string;
  confidence: number;
  at: number;
};

const TABS = ["Analysis", "Agents", "Scan", "History", "News"] as const;
type Tab = (typeof TABS)[number];

function until(ts: number, now: number) {
  const diff = ts - now;
  if (diff <= 0) return "released";
  const minutes = Math.round(diff / 60_000);
  if (minutes < 60) return `in ${minutes}m`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `in ${hours}h ${minutes % 60}m`;
  return `in ${Math.floor(hours / 24)}d ${hours % 24}h`;
}

export function AnalysisDock({
  symbol,
  timeframe,
  digits,
  playbooks,
  strategyGroups,
  risks,
  modes,
  targets,
  state,
  onState,
  onAnalyze,
  onBestSetup,
  quotaLeft,
  busy,
  reasoning,
  agents,
  agentsBusy,
  agentsError,
  onRunAgents,
  error,
  history,
  lastScan,
  events,
  now,
  spot,
  open,
  onOpen,
  plan,
  readNote,
  modelVerdict,
  onTradePlaced,
}: {
  symbol: string;
  timeframe: string;
  digits: number;
  playbooks: readonly string[];
  /** Every strategy the desk ships, grouped by category (id → display name). */
  strategyGroups?: readonly { label: string; options: readonly { value: string; label: string }[] }[];
  risks: readonly string[];
  modes: readonly string[];
  targets: readonly string[];
  state: ScanState;
  onState: (next: ScanState) => void;
  onAnalyze: () => void;
  onBestSetup: () => void;
  /** Signals left on the plan today; 0 disables both scan buttons before the
   *  request is sent, so the limit is visible rather than a failed click.
   *  `null` means "not known yet" (or unlimited). */
  quotaLeft?: number | null;
  busy: boolean;
  reasoning: Reasoning | null;
  agents: SixAgentOutcome | null;
  agentsBusy: boolean;
  agentsError: string | null;
  onRunAgents: () => void;
  error: string | null;
  history: ScanRow[];
  lastScan: { at: number; ms: number } | null;
  events: EconEvent[];
  now: number;
  spot: number | null;
  open: boolean;
  onOpen: (next: boolean) => void;
  plan: {
    direction: string;
    entry: number;
    stop: number;
    tp1: number;
    tp2: number;
    rr: number;
    confidence: number;
    order_type?: "MARKET" | "LIMIT" | "NONE";
  } | null;
  readNote?: string | null;
  /** The models' own five-way answer, shown beside the desk card. */
  modelVerdict?: { label: string; tone: "buy" | "sell" | "none"; note: string | null } | null;
  onTradePlaced?: (summary: string) => void;
}) {
  const [tab, setTab] = useState<Tab>("Scan");
  // the ticket opens on demand: it sits over the plan bar, not over the chart
  const [ticket, setTicket] = useState(false);
  // A plan at zero cannot start a scan at all: the button says why.
  const blocked = quotaLeft === 0;

  // Opening the tab is a request: the six agents are slow, so they are not run
  // behind the trader's back on every chart change.
  useEffect(() => {
    if (tab !== "Agents" || agents || agentsBusy || agentsError) return;
    onRunAgents();
  }, [tab, agents, agentsBusy, agentsError, onRunAgents]);
  const [advanced, setAdvanced] = useState(false);

  const ready = Boolean(reasoning);
  const nextEvent = now
    ? events.filter((event) => event.ts > now).sort((a, b) => a.ts - b.ts)[0]
    : undefined;

  return (
    <section className="shrink-0 border-t border-[#fafafa]/[0.10] bg-[#17171b]">
      {/* plan bar: always visible, never covers the chart */}
      <div className="flex items-center gap-2 px-3 py-2">
        {plan ? (
          <>
            <span
              className={cn(
                "flex items-center gap-1.5 rounded-md px-2 py-1 font-mono text-[12px] tracking-[0.1em] uppercase",
                plan.direction === "BUY" ? "bg-[#0ecb81]/12 text-[#0ecb81]" : "bg-[#f6465d]/12 text-[#f6465d]",
              )}
            >
              {plan.direction === "BUY" ? "▲" : "▼"} {plan.direction === "BUY" ? "LONG" : "SHORT"}
              <span className="text-[#a1a1aa]">{plan.confidence}%</span>
            </span>
            {/* Market or resting: the entry is a different order depending on it. */}
            <span
              className={cn(
                "shrink-0 rounded border px-1.5 py-[2px] font-mono text-[11px] tracking-[0.08em] uppercase",
                plan.order_type === "LIMIT"
                  ? "border-[#e3af35]/35 text-[#e3af35]"
                  : "border-[#fafafa]/[0.14] text-[#9aa6b5]",
              )}
              title={
                plan.order_type === "LIMIT"
                  ? "Price has to come to the entry before this fills"
                  : "Taken at the price when the order is placed"
              }
            >
              {plan.order_type === "LIMIT" ? "limit" : "market"}
            </span>
            <ul className="flex min-w-0 items-center gap-2 overflow-hidden font-mono text-[12px] text-[#a1a1aa]">
              {[
                ["entry", plan.entry],
                ["stop", plan.stop],
                ["tp1", plan.tp1],
                ["tp2", plan.tp2],
              ].map(([label, value]) => (
                <li key={String(label)} className="flex shrink-0 items-baseline gap-1">
                  <span className="tracking-[0.1em] text-[#a1a1aa] uppercase">{label}</span>
                  <span className="tabular-nums text-[#c2c9d2]">{fmtPrice(Number(value), digits)}</span>
                </li>
              ))}
              <li className="shrink-0 font-mono text-[12px] text-[#a1a1aa]">
                R:R 1:{plan.rr}
              </li>
            </ul>
          </>
        ) : readNote ? (
          <span className="flex min-w-0 items-center gap-1.5 font-mono text-[12px] tracking-[0.08em] text-[#e3af35]">
            <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-[#e3af35]" />
            <span className="shrink-0 uppercase">no trade</span>
            <span className="truncate text-[#a1a1aa] normal-case">{readNote}</span>
          </span>
        ) : (
          <span className="flex items-center gap-1.5 font-mono text-[12px] tracking-[0.1em] text-[#a1a1aa] uppercase">
            <Sparkles className="h-3 w-3 text-[#e3af35]" />
            {symbol} · {timeframe}
          </span>
        )}

        {/* The models' answer, always visible — including when it disagrees with the
            card, and including NO SETUP, which has no levels to print. */}
        {modelVerdict ? (
          <span
            className={cn(
              "ml-auto shrink-0 rounded border px-1.5 py-[2px] font-mono text-[11px] tracking-[0.08em] uppercase",
              modelVerdict.tone === "buy"
                ? "border-[#0ecb81]/30 text-[#0ecb81]"
                : modelVerdict.tone === "sell"
                  ? "border-[#f6465d]/30 text-[#f6465d]"
                  : "border-[#fafafa]/[0.14] text-[#9aa6b5]",
            )}
            title={modelVerdict.note ?? "what the models answered on this scan"}
          >
            models · {modelVerdict.label}
          </span>
        ) : null}

        <div className={cn("flex shrink-0 items-center gap-1.5", modelVerdict ? "" : "ml-auto")}>
          <button
            type="button"
            onClick={() => setTicket((value) => !value)}
            aria-pressed={ticket}
            title="Order ticket — buy or sell at a limit price"
            className={cn(
              "rounded-md border px-2 py-1 font-mono text-[12px] tracking-[0.06em] transition-colors",
              ticket
                ? "border-[#e3af35]/45 bg-[#e3af35]/10 text-[#e3af35]"
                : "border-[#fafafa]/[0.12] text-[#c2c9d2] hover:bg-[#fafafa]/[0.04]",
            )}
          >
            Trade
          </button>
          <button
            type="button"
            onClick={onBestSetup}
            disabled={busy || blocked}
            title={blocked ? "Daily signal limit reached on your plan" : "Scan three timeframes and keep the best"}
            className="rounded-md border border-[#fafafa]/[0.12] px-2 py-1 font-mono text-[12px] tracking-[0.06em] text-[#c2c9d2] transition-colors hover:bg-[#fafafa]/[0.04] disabled:opacity-50"
          >
            Best setup
          </button>
          <button
            type="button"
            onClick={onAnalyze}
            disabled={busy || blocked}
            title={blocked ? "Daily signal limit reached on your plan" : "Read this chart"}
            className="flex items-center gap-1.5 rounded-md bg-gradient-to-b from-[#f6e6c8] to-[#cfa964] px-2.5 py-1 font-mono text-[12px] font-semibold tracking-[0.04em] text-[#1a1d23] disabled:opacity-60"
          >
            <Zap className="h-3 w-3" />
            {busy ? "Scanning" : blocked ? "Limit" : "Analyze"}
          </button>
          <button
            type="button"
            onClick={() => onOpen(!open)}
            aria-label={open ? "Hide the read" : "Show the read"}
            className="grid h-[26px] w-[26px] place-items-center rounded-md border border-[#fafafa]/[0.12] text-[#a1a1aa] transition-colors hover:text-[#fafafa]"
          >
            {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronUp className="h-3.5 w-3.5" />}
          </button>
        </div>
      </div>

      {ticket ? (
        <OrderTicket
          symbol={symbol}
          digits={digits}
          spot={spot}
          plan={plan}
          onClose={() => setTicket(false)}
          onPlaced={onTradePlaced}
        />
      ) : null}

      <div className={cn("min-h-0", open ? "flex flex-col" : "hidden")}>
      {/* header */}
      <div className="flex items-center gap-1 border-b border-[#fafafa]/[0.10] px-2 py-1.5">
        {TABS.map((option) => (
          <button
            key={option}
            type="button"
            onClick={() => setTab(option)}
            className={cn(
              "rounded px-1.5 py-[3px] font-mono text-[12px] tracking-[0.1em] uppercase transition-colors",
              tab === option ? "bg-[#fafafa]/[0.07] text-[#f2c14e]" : "text-[#a1a1aa] hover:text-[#cfdae6]",
            )}
          >
            {option}
          </button>
        ))}

        <span className="ml-1 flex items-center gap-1 rounded border border-[#fafafa]/[0.12] px-1 py-[1px] font-mono text-[12px] text-[#a1a1aa]">
          <span className="bg-[#e3af35] px-[3px] text-[#17171b]">Au</span>
          {symbol} · {timeframe}
        </span>
        <span
          className={cn(
            "ml-auto flex items-center gap-1 font-mono text-[12px] tracking-[0.08em] uppercase",
            ready ? "text-[#0ecb81]" : "text-[#e3af35]",
          )}
        >
          <span className={cn("h-1.5 w-1.5 rounded-full", ready ? "bg-[#0ecb81]" : "bg-[#e3af35]")} />
          {busy ? "Scanning" : lastScan ? `Read ${new Date(lastScan.at).toLocaleTimeString()}` : ready ? "Ready" : "Idle"}
        </span>
      </div>

      {tab === "Analysis" ? (
        <div className="max-h-[34vh] min-h-[168px] overflow-y-auto">
          {reasoning ? (
            <ReasoningPanel data={reasoning} loading={busy} error={error} digits={digits} />
          ) : (
            <div className="grid h-[168px] place-items-center px-6 text-center">
              <p className="font-mono text-[12px] leading-relaxed text-[#a1a1aa]">
                {busy ? "Reading 260 closed bars across four timeframes…" : "No read yet. Press Analyze on the Scan tab."}
              </p>
            </div>
          )}
        </div>
      ) : null}

            {tab === "Agents" ? (
        <div className="max-h-[34vh] min-h-[168px] overflow-y-auto">
          <SixAgentsPanel data={agents} busy={agentsBusy} error={agentsError} digits={digits} onRetry={onRunAgents} />
        </div>
      ) : null}

{tab === "Scan" ? (
        <div className="space-y-2 p-2.5">
          <div className="flex gap-1.5">
            <button
              type="button"
              onClick={onAnalyze}
              disabled={busy || blocked}
              className="flex flex-1 items-center justify-center gap-1.5 rounded-md border border-[#fafafa]/[0.12] bg-[#fafafa]/[0.04] py-1.5 font-mono text-[12px] tracking-[0.08em] text-[#d5dbd1] uppercase transition-colors hover:bg-[#fafafa]/[0.07] disabled:opacity-50"
            >
              {blocked ? "Limit" : "Analyze"}
            </button>
            <button
              type="button"
              onClick={onBestSetup}
              disabled={busy || blocked}
              className="flex flex-1 items-center justify-center gap-1.5 rounded-md bg-[var(--ink-solid)] py-1.5 font-mono text-[12px] tracking-[0.08em] text-[var(--ink-solid-on)] uppercase transition-colors hover:bg-[#17171b] disabled:opacity-50"
            >
              <Zap className="h-3 w-3" />
              Best setup
            </button>
          </div>

          {blocked ? (
            <p className="rounded-md border border-[#e3af35]/30 bg-[#e3af35]/[0.07] px-2 py-1.5 font-mono text-[11px] leading-relaxed text-[#d5dbd1]">
              Daily signal limit reached on your plan.{" "}
              <Link href="/subscription" className="text-[#e3af35] underline decoration-[#e3af35]/40 underline-offset-2">
                Upgrade
              </Link>{" "}
              · resets at midnight.
            </p>
          ) : null}

          <button
            type="button"
            onClick={() => setAdvanced((value) => !value)}
            className="flex w-full items-center gap-1 font-mono text-[12px] tracking-[0.12em] text-[#a1a1aa] uppercase"
          >
            Advanced
            <ChevronDown className={cn("h-3 w-3 transition-transform", advanced && "rotate-180")} />
          </button>

          {advanced ? (
            <div className="space-y-1.5">
              <Select
                label={`Playbook · ${strategyGroups?.reduce((n, g) => n + g.options.length, 0) ?? playbooks.length - 1} strategies`}
                value={state.playbook}
                options={playbooks}
                groups={strategyGroups}
                onChange={(value) => onState({ ...state, playbook: value })}
              />
              <div className="grid grid-cols-3 gap-1.5">
                <Select label="Risk" value={state.risk} options={risks} onChange={(value) => onState({ ...state, risk: value })} />
                <Select label="Mode" value={state.mode} options={modes} onChange={(value) => onState({ ...state, mode: value })} />
                <Select label="Range" value={state.target} options={targets} onChange={(value) => onState({ ...state, target: value })} />
              </div>
            </div>
          ) : (
            <div className="grid grid-cols-3 gap-1.5">
              <Pill label="Risk" value={state.risk} />
              <Pill label="Mode" value={state.mode} />
              <Pill label="Range" value={state.target} />
            </div>
          )}

          <p className="font-mono text-[12px] leading-relaxed text-[#9aa6b5]">
            Target range (auto) lets structure set stop and target distance. The card shows the numbers it actually
            used — no card means the evidence did not clear the threshold.
          </p>

          <p className="font-mono text-[12px] leading-relaxed text-[#a1a1aa]">
            Tap <span className="text-[#d5dbd1]">Analyze</span> for a read of {symbol} {timeframe}
            {spot ? ` · spot ${fmtPrice(spot, digits)}` : ""}, or <span className="text-[#d5dbd1]">Best setup</span> to
            scan 5m and 15m and keep the stronger one.
          </p>

          {error ? <p className="font-mono text-[12px] text-[#f6465d]">{error}</p> : null}
        </div>
      ) : null}

      {tab === "History" ? (
        <div className="max-h-[34vh] min-h-[150px] overflow-y-auto">
          <DecisionHistory symbol={symbol} digits={digits} refreshKey={history.length} />
          <p className="border-t border-[#fafafa]/[0.10] px-3 py-1 font-mono text-[11px] tracking-[0.12em] text-[#a1a1aa] uppercase">
            This session
          </p>
          {history.length ? (
            history.map((row) => (
              <div key={row.id} className="flex items-center gap-2 border-b border-[#fafafa]/[0.08] px-2.5 py-1.5 last:border-0">
                <span className="font-mono text-[12px] text-[#d5dbd1]">{row.symbol}</span>
                <span className="font-mono text-[12px] text-[#a1a1aa]">{row.timeframe}</span>
                <span
                  className={cn(
                    "ml-auto rounded px-1 py-[1px] font-mono text-[12px] uppercase",
                    row.direction === "BUY"
                      ? "bg-[#0ecb81]/15 text-[#0ecb81]"
                      : row.direction === "SELL"
                        ? "bg-[#f6465d]/15 text-[#f6465d]"
                        : "border border-[#fafafa]/[0.14] text-[#a1a1aa]",
                  )}
                >
                  {row.direction === "NO TRADE" ? "no read" : row.direction.toLowerCase()}
                </span>
                <span className="w-8 text-right font-mono text-[12px] text-[#a1a1aa]">{row.confidence}%</span>
                <span className="w-10 text-right font-mono text-[12px] text-[#9aa6b5]">
                  {new Date(row.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
                </span>
              </div>
            ))
          ) : (
            <p className="grid h-[150px] place-items-center px-6 text-center font-mono text-[12px] text-[#a1a1aa]">
              Scans you run in this session appear here.
            </p>
          )}
        </div>
      ) : null}

      {tab === "News" ? (
        <div className="max-h-[34vh] min-h-[150px] overflow-y-auto">
          {events.length ? (
            events
              .filter((event) => event.ts > now - 6 * 3_600_000)
              .sort((a, b) => a.ts - b.ts)
              .slice(0, 14)
              .map((event) => (
                <div
                  key={`${event.ts}-${event.title}`}
                  className="flex items-center gap-2 border-b border-[#fafafa]/[0.08] px-2.5 py-1.5 last:border-0"
                >
                  <span
                    className={cn(
                      "h-1.5 w-1.5 shrink-0 rounded-full",
                      event.impact === "High" ? "bg-[#f6465d]" : "bg-[#e3af35]",
                    )}
                  />
                  <span className="w-6 font-mono text-[12px] text-[#a1a1aa]">{event.country}</span>
                  <span className="min-w-0 flex-1 truncate font-mono text-[12px] text-[#c2c9d2]">{event.title}</span>
                  <span className="font-mono text-[12px] text-[#a1a1aa]">{until(event.ts, now)}</span>
                </div>
              ))
          ) : (
            <p className="grid h-[150px] place-items-center px-6 text-center font-mono text-[12px] text-[#a1a1aa]">
              No release data from the calendar provider right now.
            </p>
          )}
        </div>
      ) : null}

      {/* footer hint */}
      <div className="flex items-center gap-1.5 border-t border-[#fafafa]/[0.09] px-2.5 py-1.5">
        <span className="font-mono text-[12px] tracking-[0.08em] text-[#a1a1aa] uppercase">Session read</span>
        <span className="font-mono text-[12px] text-[#a1a1aa]">
          {nextEvent ? `${nextEvent.country} ${nextEvent.short || nextEvent.title} ${until(nextEvent.ts, now)}` : "no release scheduled"}
        </span>
        <span className="ml-auto font-mono text-[12px] text-[#9aa6b5]">
          {lastScan ? `${lastScan.ms}ms · analysis, not advice` : "analysis, not advice"}
        </span>
      </div>
      </div>
    </section>
  );
}

function Select({
  label,
  value,
  options,
  groups,
  onChange,
}: {
  label: string;
  value: string;
  options: readonly string[];
  groups?: readonly { label: string; options: readonly { value: string; label: string }[] }[];
  onChange: (value: string) => void;
}) {
  return (
    <label className="flex flex-col gap-[2px] rounded border border-[#fafafa]/[0.12] bg-[#17171b] px-1.5 py-1">
      <span className="font-mono text-[11px] tracking-[0.12em] text-[#a1a1aa] uppercase">{label}</span>
      <select
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="w-full bg-transparent font-mono text-[12px] text-[#c2c9d2] outline-none"
      >
        {options.map((option) => (
          <option key={option} value={option} className="bg-[#17171b]">
            {option}
          </option>
        ))}
        {groups?.map((group) => (
          <optgroup key={group.label} label={group.label} className="bg-[#17171b] text-[#a1a1aa]">
            {group.options.map((option) => (
              <option key={option.value} value={option.value} className="bg-[#17171b]">
                {option.label}
              </option>
            ))}
          </optgroup>
        ))}
      </select>
    </label>
  );
}

function Pill({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded border border-[#fafafa]/[0.12] bg-[#17171b] px-1.5 py-1">
      <p className="font-mono text-[11px] tracking-[0.12em] text-[#a1a1aa] uppercase">{label}</p>
      <p className="font-mono text-[12px] text-[#c2c9d2]">{value}</p>
    </div>
  );
}
