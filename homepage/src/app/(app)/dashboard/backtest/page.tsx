"use client";

/**
 * Backtest — two kinds of replay, both honest about their sample.
 *
 *  • Strategy: any of the desk's catalog strategies, replayed bar by bar through
 *    that strategy's own detector and graded with the same grader that scores
 *    live signals.
 *  • Rule preset: three hand-written rule sets, kept because they are inspectable.
 *
 * Every report shows what it measured: sample size, graded count, friction
 * charged in R, outcome split and data provenance. A win rate under the sample
 * floor is withheld rather than dressed up.
 */

import { useMemo, useState } from "react";
import { FlaskConical, Play } from "lucide-react";

import { ActionError, Async, errorMessage } from "@/components/app/async";
import { Badge, Field, PageHead, Panel, SectionTitle, Sparkline, Stat } from "@/components/app/ui";
import { deskApi, type BacktestResult, type StrategyBacktestResult } from "@/lib/desk-api";
import { useApi } from "@/lib/use-api";

const SYMBOLS = ["XAUUSD", "BTCUSDT", "ETHUSDT", "EURUSD", "GBPUSD", "NAS100", "USO"];
const TIMEFRAMES = ["5m", "15m", "1h", "4h", "1d"];
const DIGITS: Record<string, number> = { XAUUSD: 2, BTCUSDT: 2, ETHUSDT: 2, EURUSD: 5, GBPUSD: 5, NAS100: 1, USO: 2 };
const STRATEGY_MIN_TRADES = 10;
const RULES_MIN_TRADES = 30;

function fmtPrice(value: number, digits: number): string {
  return value.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

function signed(value: number, digits = 2): string {
  return `${value > 0 ? "+" : ""}${value.toFixed(digits)}R`;
}

const inputClass =
  "w-full rounded-lg border border-[var(--d3-line-2)] bg-[var(--d3-surface-2)] px-3 py-2 font-mono text-[14px] text-[var(--d3-text)] outline-none focus:border-[var(--accent)]/55";
const selectClass =
  "w-full appearance-none rounded-lg border border-[var(--d3-line-2)] bg-[var(--d3-surface-2)] px-3 py-2 font-mono text-[13px] text-[var(--d3-text)] outline-none focus:border-[var(--accent)]/55";

export default function BacktestPage() {
  const presets = useApi(() => deskApi.backtestPresets(), []);
  const catalogue = useApi(() => deskApi.backtestStrategies(), []);

  const [mode, setMode] = useState<"strategy" | "rules">("strategy");
  const [strategy, setStrategy] = useState("smc.bos");
  const [rules, setRules] = useState("ema_pullback");
  const [symbol, setSymbol] = useState("BTCUSDT");
  const [timeframe, setTimeframe] = useState("15m");
  const [bars, setBars] = useState("400");
  const [samples, setSamples] = useState("40");
  const [rr, setRr] = useState("1.6");

  const [strategyResult, setStrategyResult] = useState<StrategyBacktestResult | null>(null);
  const [ruleResult, setRuleResult] = useState<BacktestResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const grouped = useMemo(() => {
    const rows = catalogue.data?.strategies ?? [];
    const byFamily = new Map<string, { label: string; items: typeof rows }>();
    for (const row of rows) {
      const key = row.family ?? "other";
      const label = row.family_name ?? key.replace(/_/g, " ");
      if (!byFamily.has(key)) byFamily.set(key, { label, items: [] });
      byFamily.get(key)!.items.push(row);
    }
    return [...byFamily.entries()].sort((a, b) => a[1].label.localeCompare(b[1].label));
  }, [catalogue.data]);

  const selectedFamily = useMemo(() => {
    const row = (catalogue.data?.strategies ?? []).find((item) => item.id === strategy);
    return row?.family_name ?? row?.family ?? null;
  }, [catalogue.data, strategy]);

  async function run() {
    setBusy(true);
    setError(null);
    try {
      if (mode === "strategy") {
        const payload = await deskApi.backtestStrategy({
          strategy,
          symbol,
          timeframe,
          bars: Number(bars),
          samples: Number(samples),
        });
        setStrategyResult(payload);
      } else {
        const payload = await deskApi.backtest({
          rules,
          symbol,
          timeframe,
          bars: Number(bars),
          rr: Number(rr),
        });
        setRuleResult(payload);
      }
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  }

  const totalStrategies = catalogue.data?.strategies.length ?? 0;
  const minBars = presets.data?.limits.min_bars ?? 80;
  const maxBars = presets.data?.limits.max_bars ?? 2000;

  return (
    <div className="space-y-5">
      <PageHead
        eyebrow="Backtest"
        title="Rules against history"
        sub="Replay a strategy on the bars the desk prices from. Every result carries its sample size; a small sample is not a strategy."
        right={
          <Badge tone="gold">
            <FlaskConical className="h-2.5 w-2.5" /> {totalStrategies} strategies · deterministic replay
          </Badge>
        }
      />

      <ActionError message={error} />

      <div className="grid gap-4 lg:grid-cols-[340px_1fr]">
        <Panel>
          <SectionTitle>Setup</SectionTitle>
          <div className="space-y-3">
            <div className="flex rounded-lg border border-[var(--d3-line-2)] p-0.5">
              {(["strategy", "rules"] as const).map((option) => (
                <button
                  key={option}
                  type="button"
                  onClick={() => setMode(option)}
                  aria-pressed={mode === option}
                  className={`flex-1 rounded px-2 py-1.5 text-[13px] font-semibold capitalize transition-colors ${
                    mode === option
                      ? "bg-[var(--accent-soft)] text-[var(--accent)]"
                      : "text-[var(--d3-text-3)] hover:text-[var(--d3-text)]"
                  }`}
                >
                  {option === "strategy" ? "Strategy" : "Rule preset"}
                </button>
              ))}
            </div>

            {mode === "strategy" ? (
              <Field label={`Strategy (${totalStrategies}${selectedFamily ? ` · ${selectedFamily}` : ""})`}>
                <select
                  aria-label="Strategy"
                  value={strategy}
                  onChange={(event) => setStrategy(event.target.value)}
                  className={selectClass}
                >
                  {grouped.map(([key, group]) => (
                    <optgroup key={key} label={group.label} className="bg-[var(--d3-surface)]">
                      {group.items.map((row) => (
                        <option key={row.id} value={row.id} className="bg-[var(--d3-surface)]">
                          {row.name}
                        </option>
                      ))}
                    </optgroup>
                  ))}
                </select>
              </Field>
            ) : (
              <Async query={presets}>
                {(data) => (
                  <Field label="Rule set">
                    <select
                      aria-label="Rule set"
                      value={rules}
                      onChange={(event) => setRules(event.target.value)}
                      className={selectClass}
                    >
                      {data.presets.map((preset) => (
                        <option key={preset.id} value={preset.id} className="bg-[var(--d3-surface)]">
                          {preset.name}
                        </option>
                      ))}
                    </select>
                  </Field>
                )}
              </Async>
            )}

            <div className="grid grid-cols-2 gap-2">
              <Field label="Symbol">
                <select
                  aria-label="Symbol"
                  value={symbol}
                  onChange={(event) => setSymbol(event.target.value)}
                  className={selectClass}
                >
                  {SYMBOLS.map((row) => (
                    <option key={row} value={row} className="bg-[var(--d3-surface)]">
                      {row}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Timeframe">
                <select
                  aria-label="Timeframe"
                  value={timeframe}
                  onChange={(event) => setTimeframe(event.target.value)}
                  className={selectClass}
                >
                  {TIMEFRAMES.map((row) => (
                    <option key={row} value={row} className="bg-[var(--d3-surface)]">
                      {row}
                    </option>
                  ))}
                </select>
              </Field>
            </div>

            <div className="grid grid-cols-2 gap-2">
              <Field label="Bars">
                <input value={bars} onChange={(event) => setBars(event.target.value)} inputMode="numeric" className={inputClass} />
              </Field>
              {mode === "strategy" ? (
                <Field label="Samples">
                  <input value={samples} onChange={(event) => setSamples(event.target.value)} inputMode="numeric" className={inputClass} />
                </Field>
              ) : (
                <Field label="R:R">
                  <input value={rr} onChange={(event) => setRr(event.target.value)} inputMode="decimal" className={inputClass} />
                </Field>
              )}
            </div>

            <button
              type="button"
              onClick={run}
              disabled={busy}
              className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-gradient-to-b from-[#ffd75e] to-[#f0b90b] px-3 py-2.5 text-[14px] font-semibold text-[#1a1d23] transition-transform hover:-translate-y-px disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" /> {busy ? "Replaying…" : "Run backtest"}
            </button>
            <p className="text-[13px] leading-relaxed text-[var(--d3-text-3)]">
              {mode === "strategy"
                ? "Each cut replays the bars closed before it through this strategy's detector, prices the plan with its family's stop/target model, and grades it forward with the same grader live signals use."
                : `${minBars}–${maxBars} bars. Win rate publishes only above ${RULES_MIN_TRADES} trades.`}
            </p>
          </div>
        </Panel>

        <div className="space-y-4">
          {mode === "strategy" && strategyResult ? (
            <StrategyReport result={strategyResult} />
          ) : mode === "rules" && ruleResult ? (
            <RuleReport result={ruleResult} />
          ) : (
            <Panel>
              <SectionTitle>How to read it</SectionTitle>
              <ul className="space-y-1.5 text-[14px] leading-relaxed text-[var(--d3-text-2)]">
                <li>• Context is built only from bars closed before each sample — no look-ahead.</li>
                <li>• A stop and a target in the same bar counts as the stop.</li>
                <li>• Unfilled setups are not results; they are counted separately.</li>
                <li>• Friction (spread + slippage + commission) is charged once, in R, on each trade&apos;s own risk.</li>
                <li>• A win rate under the sample floor (10 graded trades for a strategy, 30 for a rule preset) is withheld, not rounded up.</li>
              </ul>
            </Panel>
          )}
        </div>
      </div>
    </div>
  );
}

/* ── shared bits ────────────────────────────────────────────────────── */

function EquityBlock({ equity, totalR }: { equity: number[]; totalR: number }) {
  if (equity.length <= 1) {
    return <p className="text-[14px] text-[var(--d3-text-3)]">No closed trades in this sample — nothing to draw.</p>;
  }
  const peak = Math.max(0, ...equity);
  const trough = Math.min(0, ...equity);
  return (
    <div className="rounded-[var(--d3-r)] border border-[var(--d3-line)] bg-[color-mix(in_srgb,var(--accent)_5%,transparent)] p-4">
      <Sparkline points={equity} tone={totalR >= 0 ? "bull" : "bear"} className="h-24" />
      <div className="mt-2 flex items-center justify-between font-mono text-[10.5px] tabular-nums text-[var(--d3-text-3)]">
        <span>start 0.00R</span>
        <span>
          peak <span className="text-[var(--d3-text-2)]">{signed(peak)}</span> · trough{" "}
          <span className="text-[var(--d3-text-2)]">{trough.toFixed(2)}R</span>
        </span>
        <span>
          end <span style={{ color: totalR >= 0 ? "var(--bull)" : "var(--bear)" }}>{signed(totalR)}</span>
        </span>
      </div>
    </div>
  );
}

function Fact({ label, value, tone }: { label: string; value: React.ReactNode; tone?: string }) {
  return (
    <div className="rounded-[var(--d3-r)] border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-3 py-2">
      <p className="d3-label text-[10px] tracking-[0.12em]">{label}</p>
      <p className="mt-1 font-mono text-[12.5px] leading-snug tabular-nums" style={{ color: tone ?? "var(--d3-text)" }}>
        {value}
      </p>
    </div>
  );
}

function OutcomeChip({ label, pct, tone: override }: { label: string; pct: number | null | undefined; tone?: string }) {
  if (pct === null || pct === undefined) return null;
  const tone = override ?? (label.startsWith("TP") ? "var(--bull)" : "var(--bear)");
  return (
    <span
      className="inline-flex items-center gap-1.5 rounded-full border px-2 py-[3px] font-mono text-[10.5px] tracking-[0.06em] uppercase"
      style={{
        color: tone,
        borderColor: `color-mix(in srgb, ${tone} 38%, transparent)`,
        background: `color-mix(in srgb, ${tone} 9%, transparent)`,
      }}
    >
      {label} <span className="tabular-nums">{pct}%</span>
    </span>
  );
}

/* ── strategy replay report ─────────────────────────────────────────── */

function StrategyReport({ result }: { result: StrategyBacktestResult }) {
  const digits = DIGITS[result.symbol] ?? 2;
  const friction = result.costs;
  const outcomes = result.outcomes;
  const sessions = Object.entries(result.by_session ?? {});
  const winHidden = !result.win_rate_visible;

  return (
    <>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Stat
          label="Trades"
          value={result.trades}
          hint={`${result.samples} samples · ${result.directional ?? result.setups} directional · ${result.setups} filled`}
        />
        <Stat
          label="Win rate"
          value={winHidden ? "—" : `${result.win_rate}%`}
          hint={
            winHidden
              ? `${result.wins}W / ${result.losses}L · withheld until ${STRATEGY_MIN_TRADES} graded`
              : `${result.wins}W / ${result.losses}L`
          }
          tone={winHidden ? undefined : result.total_r >= 0 ? "bull" : "bear"}
        />
        <Stat
          label="Total R"
          value={signed(result.total_r)}
          hint={result.expectancy === null ? "no graded trades" : `expectancy ${result.expectancy}R`}
          tone={result.total_r >= 0 ? "bull" : "bear"}
        />
        <Stat label="Max drawdown" value={`${result.max_drawdown.toFixed(2)}R`} hint="peak to trough" tone="bear" />
      </div>

      <Panel>
        <SectionTitle
          right={
            <div className="flex items-center gap-1.5">
              <Badge tone="neutral">{result.strategy.id}</Badge>
              <Badge tone="gold">{result.symbol} {result.timeframe}</Badge>
            </div>
          }
        >
          {result.strategy.name}
        </SectionTitle>
        <p className="mb-3 text-[13px] text-[var(--d3-text-3)]">
          {result.strategy.family_name ?? result.strategy.family ?? "strategy"} · {result.bars} bars requested ·{" "}
          {result.bars_available} available from {result.data_source?.provider ?? "provider"}
          {result.data_source?.source === "test_fixture" ? " (test fixture)" : ""}
        </p>

        <EquityBlock equity={result.equity} totalR={result.total_r} />

        <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
          <Fact
            label="Friction charged"
            value={
              friction
                ? `${friction.friction_r_per_trade.toFixed(3)}R / trade`
                : "—"
            }
            tone="var(--warn)"
          />
          <Fact
            label="Friction total"
            value={friction ? `${friction.friction_r_total.toFixed(2)}R over ${result.trades} trades` : "—"}
            tone="var(--warn)"
          />
          <Fact
            label="Avg R per trade"
            value={result.avg_r === null ? "—" : signed(result.avg_r)}
            tone={(result.avg_r ?? 0) >= 0 ? "var(--bull)" : "var(--bear)"}
          />
          <Fact
            label="Sample floor"
            value={winHidden ? `needs ${STRATEGY_MIN_TRADES - result.trades} more graded` : "sample sufficient"}
            tone={winHidden ? "var(--warn)" : "var(--bull)"}
          />
        </div>

        {outcomes && (outcomes.tp2_rate !== null || outcomes.sl_rate !== null || outcomes.stop_rate !== null) ? (
          <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-[var(--d3-line)] pt-3">
            <span className="font-mono text-[10px] tracking-[0.12em] text-[var(--d3-text-3)] uppercase">Outcome split</span>
            <OutcomeChip label="TP2 hit" pct={outcomes.tp2_rate} />
            <OutcomeChip label="TP1 → BE" pct={outcomes.tp1_then_be_rate} tone="var(--bull)" />
            <OutcomeChip label="Stopped" pct={outcomes.sl_rate ?? outcomes.stop_rate} />
            <OutcomeChip label="Timed out" pct={outcomes.timed_out_rate} tone="var(--d3-text-3)" />
            {typeof outcomes.tp1_rate === "number" ? (
              <span className="ml-auto font-mono text-[10.5px] text-[var(--d3-text-3)]" title="TP1 reached at least once (includes TP2 and TP1-then-break-even)">
                TP1 reached {outcomes.tp1_rate}%
              </span>
            ) : null}
          </div>
        ) : null}

        {sessions.length > 0 ? (
          <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1.5 border-t border-[var(--d3-line)] pt-3">
            <span className="font-mono text-[10px] tracking-[0.12em] text-[var(--d3-text-3)] uppercase">By session</span>
            {sessions.map(([name, row]) => (
              <span key={name} className="font-mono text-[11px] text-[var(--d3-text-2)]">
                {name.replace("_", " ")}{" "}
                <span className="text-[var(--d3-text-3)]">
                  {row.trades}t · {signed(row.total_r)}
                </span>
              </span>
            ))}
          </div>
        ) : null}

        <p className="mt-3 text-[12.5px] leading-relaxed text-[var(--d3-text-3)]">{result.note}</p>
        {result.caveats && result.caveats.length > 0 ? (
          <ul className="mt-2 space-y-1 border-t border-[var(--d3-line)] pt-2.5">
            {result.caveats.map((line) => (
              <li key={line} className="text-[12px] leading-relaxed text-[var(--d3-text-3)]">
                · {line}
              </li>
            ))}
          </ul>
        ) : null}
      </Panel>

      {result.recent.length ? (
        <Panel>
          <SectionTitle
            right={<span className="font-mono text-[10.5px] text-[var(--d3-text-3)]">last {result.recent.length}</span>}
          >
            Setups graded
          </SectionTitle>
          <div className="deck-scroll overflow-x-auto">
            <table className="w-full min-w-[760px] text-left font-mono text-[12px]">
              <thead className="text-[var(--d3-text-3)]">
                <tr className="border-b border-[var(--d3-line)]">
                  {["bar", "side", "found", "entry", "stop", "target", "state", "R"].map((head) => (
                    <th key={head} className="py-1.5 pr-3 text-[10px] tracking-[0.12em] uppercase">
                      {head}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="text-[var(--d3-text-2)]">
                {result.recent.map((trade, index) => {
                  const win = (trade.r ?? 0) > 0;
                  const buy = trade.side === "BUY";
                  return (
                    <tr
                      key={`${trade.at}-${trade.side}-${index}`}
                      className="border-b border-[var(--d3-line)] transition-colors last:border-0 hover:bg-[var(--d3-surface-2)]"
                    >
                      <td className="py-1.5 pr-3 whitespace-nowrap tabular-nums">
                        {new Date(trade.at).toLocaleString("en-GB", {
                          day: "2-digit",
                          month: "short",
                          hour: "2-digit",
                          minute: "2-digit",
                          hour12: false,
                        })}
                      </td>
                      <td className="py-1.5 pr-3">
                        <span
                          className="inline-flex items-center gap-1 rounded-full border px-1.5 py-[1px] font-mono text-[10px] tracking-[0.08em] uppercase"
                          style={{
                            color: buy ? "var(--bull)" : "var(--bear)",
                            borderColor: buy
                              ? "color-mix(in srgb, var(--bull) 38%, transparent)"
                              : "color-mix(in srgb, var(--bear) 38%, transparent)",
                          }}
                        >
                          {buy ? "▲" : "▼"} {trade.side}
                        </span>
                      </td>
                      <td className="py-1.5 pr-3 text-[10.5px] tracking-[0.04em] text-[var(--d3-text-3)] uppercase">
                        {trade.status ? `${trade.status.toLowerCase()}${typeof trade.confidence === "number" ? ` ${Math.round(trade.confidence * 100)}%` : ""}` : "—"}
                      </td>
                      <td className="py-1.5 pr-3 tabular-nums">{fmtPrice(trade.entry, digits)}</td>
                      <td className="py-1.5 pr-3 tabular-nums" style={{ color: "var(--bear)" }}>
                        {fmtPrice(trade.stop, digits)}
                      </td>
                      <td className="py-1.5 pr-3 tabular-nums" style={{ color: "var(--bull)" }}>
                        {fmtPrice(trade.target, digits)}
                      </td>
                      <td
                        className="py-1.5 pr-3"
                        style={{
                          color:
                            trade.state === "tp2" || trade.state === "tp1"
                              ? "var(--bull)"
                              : trade.state === "sl"
                                ? "var(--bear)"
                                : "var(--d3-text-3)",
                        }}
                      >
                        {trade.state}
                      </td>
                      <td
                        className="py-1.5 font-semibold tabular-nums"
                        style={{ color: trade.r === null ? "var(--d3-text-3)" : win ? "var(--bull)" : "var(--bear)" }}
                      >
                        {trade.r === null ? "—" : signed(trade.r)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Panel>
      ) : (
        <Panel>
          <SectionTitle>No graded setups</SectionTitle>
          <p className="text-[14px] leading-relaxed text-[var(--d3-text-2)]">
            The detector produced no directional signal on these {result.samples} cuts. Try more bars, more samples, or a
            different timeframe — the replay is deterministic, so the same inputs give the same empty answer.
          </p>
        </Panel>
      )}
    </>
  );
}

/* ── rule-preset report ─────────────────────────────────────────────── */

function RuleReport({ result }: { result: BacktestResult }) {
  const digits = DIGITS[result.symbol] ?? 2;
  const winHidden = !result.win_rate_visible;
  const ruleset = typeof result.ruleset === "object" && result.ruleset ? result.ruleset : null;
  const sides = Object.entries(result.by_side ?? {}).filter(([, row]) => row.trades > 0);
  const friction = result.costs;

  return (
    <>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Trades" value={result.trades} hint={`${result.bars} bars · ${result.timeframe}`} />
        <Stat
          label="Win rate"
          value={winHidden ? "—" : `${result.win_rate}%`}
          hint={
            winHidden
              ? `${result.wins}W / ${result.losses}L · withheld until ${RULES_MIN_TRADES} trades`
              : `${result.wins}W / ${result.losses}L`
          }
          tone={winHidden ? undefined : result.win_rate >= 43 ? "bull" : "bear"}
        />
        <Stat
          label="Total R"
          value={signed(result.total_r)}
          hint={result.expectancy === null ? "no closed trades" : `expectancy ${result.expectancy}R`}
          tone={result.total_r >= 0 ? "bull" : "bear"}
        />
        <Stat label="Max drawdown" value={`${result.max_drawdown.toFixed(2)}R`} hint="peak to trough" tone="bear" />
      </div>

      <Panel>
        <SectionTitle
          right={
            <div className="flex items-center gap-1.5">
              <Badge tone="neutral">{result.rules}</Badge>
              <Badge tone="gold">{result.symbol} {result.timeframe}</Badge>
            </div>
          }
        >
          {ruleset ? ruleset.name : "Equity"}
        </SectionTitle>
        {ruleset ? <p className="mb-3 text-[13px] text-[var(--d3-text-3)]">{ruleset.rules}</p> : null}

        <EquityBlock equity={result.equity} totalR={result.total_r} />

        <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
          <Fact
            label="Friction"
            value={
              friction
                ? `${friction.friction_r_per_trade.toFixed(3)}R / trade · ${friction.friction_r_total.toFixed(2)}R total`
                : "—"
            }
            tone="var(--warn)"
          />
          <Fact
            label="Profit factor"
            value={result.profit_factor === null ? "—" : result.profit_factor.toFixed(2)}
            tone={(result.profit_factor ?? 0) >= 1 ? "var(--bull)" : "var(--bear)"}
          />
          <Fact label="Avg hold" value={`${result.avg_bars_held} bars`} />
          <Fact
            label="Sample"
            value={
              winHidden
                ? `${result.trades} trades · needs ${RULES_MIN_TRADES - result.trades} more`
                : `${result.trades} trades · sufficient`
            }
            tone={winHidden ? "var(--warn)" : "var(--bull)"}
          />
        </div>

        {sides.length > 0 ? (
          <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1.5 border-t border-[var(--d3-line)] pt-3">
            <span className="font-mono text-[10px] tracking-[0.12em] text-[var(--d3-text-3)] uppercase">By side</span>
            {sides.map(([name, row]) => (
              <span key={name} className="font-mono text-[11px] text-[var(--d3-text-2)]">
                {name}{" "}
                <span className="text-[var(--d3-text-3)]">
                  {row.trades}t · {row.win_rate === null ? "—" : `${row.win_rate}%`} · {signed(row.total_r)}
                </span>
              </span>
            ))}
          </div>
        ) : null}

        {result.window_limited ? (
          <p className="mt-3 rounded-[var(--d3-r)] border border-[var(--warn)]/30 bg-[var(--warn-soft)] px-3 py-2 font-mono text-[11.5px] text-[var(--warn)]">
            Window limited · {result.bars_available} bars available from the provider
            {result.window_note ? ` — ${result.window_note}` : ""}
          </p>
        ) : null}

        <p className="mt-3 text-[13px] leading-relaxed text-[var(--d3-text-2)]">
          {result.note ?? `Average hold ${result.avg_bars_held} bars.`}
        </p>
        {result.caveats && result.caveats.length > 0 ? (
          <ul className="mt-2 space-y-1 border-t border-[var(--d3-line)] pt-2.5">
            {result.caveats.map((line) => (
              <li key={line} className="text-[12px] leading-relaxed text-[var(--d3-text-3)]">
                · {line}
              </li>
            ))}
          </ul>
        ) : null}
        <p className="mt-2 font-mono text-[10.5px] text-[var(--d3-text-3)]">
          {result.symbol} · pip {digits}-digit quote · prices are entries/stops on provider history
        </p>
      </Panel>
    </>
  );
}
