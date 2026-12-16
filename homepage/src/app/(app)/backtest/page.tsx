"use client";

/**
 * Backtest — two kinds of replay, both honest about their sample.
 *
 *  • Strategy: any of the desk's 99 catalog strategies, replayed bar by bar through
 *    the real cycle and graded with the same grader that scores live signals.
 *  • Rule preset: three hand-written rule sets, kept because they are inspectable.
 *
 * The page used to send the preset's *description* as the rule-set id, so every run
 * failed with "Input should be 'ema_pullback', 'box_breakout' or 'macd_continue'".
 * Selection is now keyed by id.
 */

import { useMemo, useState } from "react";
import { FlaskConical, Play } from "lucide-react";

import { ActionError, Async, errorMessage } from "@/components/app/async";
import { Badge, Field, PageHead, Panel, SectionTitle, Sparkline, Stat } from "@/components/app/ui";
import { deskApi, type BacktestResult, type StrategyBacktestResult } from "@/lib/desk-api";
import { useApi } from "@/lib/use-api";

const SYMBOLS = ["XAUUSD", "BTCUSDT", "ETHUSDT", "EURUSD", "GBPUSD", "NAS100", "USO"];
const TIMEFRAMES = ["5m", "15m", "1h", "4h", "1d"];

const inputClass =
  "w-full rounded-lg border border-[#fafafa]/[0.12] bg-[#17171b] px-3 py-2 font-mono text-[14px] text-[#d5dbd1] outline-none focus:border-[#fafafa]/35";
const selectClass =
  "w-full appearance-none rounded-lg border border-[#fafafa]/[0.12] bg-[#17171b] px-3 py-2 font-mono text-[13px] text-[#d5dbd1] outline-none focus:border-[#fafafa]/35";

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
            <div className="flex rounded-lg border border-[#fafafa]/[0.12] p-0.5">
              {(["strategy", "rules"] as const).map((option) => (
                <button
                  key={option}
                  type="button"
                  onClick={() => setMode(option)}
                  aria-pressed={mode === option}
                  className={`flex-1 rounded px-2 py-1.5 text-[13px] font-semibold capitalize ${
                    mode === option ? "bg-[#e3af35]/15 text-[#e3af35]" : "text-[#a1a1aa]"
                  }`}
                >
                  {option === "strategy" ? "Strategy" : "Rule preset"}
                </button>
              ))}
            </div>

            {mode === "strategy" ? (
              <Field label={`Strategy (${totalStrategies})`}>
                <select
                  aria-label="Strategy"
                  value={strategy}
                  onChange={(event) => setStrategy(event.target.value)}
                  className={selectClass}
                >
                  {grouped.map(([key, group]) => (
                    <optgroup key={key} label={group.label} className="bg-[#17171b]">
                      {group.items.map((row) => (
                        <option key={row.id} value={row.id} className="bg-[#17171b]">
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
                        <option key={preset.id} value={preset.id} className="bg-[#17171b]">
                          {preset.name}
                        </option>
                      ))}
                    </select>
                  </Field>
                )}
              </Async>
            )}

            <Field label="Symbol">
              <select
                aria-label="Symbol"
                value={symbol}
                onChange={(event) => setSymbol(event.target.value)}
                className={selectClass}
              >
                {SYMBOLS.map((row) => (
                  <option key={row} value={row} className="bg-[#17171b]">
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
                  <option key={row} value={row} className="bg-[#17171b]">
                    {row}
                  </option>
                ))}
              </select>
            </Field>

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
              className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-gradient-to-b from-[#f2c14e] to-[#e3af35] px-3 py-2.5 text-[14px] font-semibold text-[#1a1d23] transition-transform hover:-translate-y-px disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" /> {busy ? "Replaying…" : "Run backtest"}
            </button>
            <p className="text-[13px] leading-relaxed text-[#71717a]">
              {mode === "strategy"
                ? "Each sample replays the full cycle on the bars before that point, keeps the setup this strategy argued for, and grades it forward."
                : `${presets.data?.limits.min_bars ?? 80}–${presets.data?.limits.max_bars ?? 2000} bars. Win rate publishes only above ${presets.data?.limits.min_trades_for_win_rate ?? 30} trades.`}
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
              <ul className="space-y-1.5 text-[14px] leading-relaxed text-[#9aa6b5]">
                <li>• Context is built only from bars closed before each sample — no look-ahead.</li>
                <li>• A stop and a target in the same bar counts as the stop.</li>
                <li>• Unfilled setups are not results; they are counted separately.</li>
                <li>• A win rate under ten graded trades is hidden, not rounded up.</li>
              </ul>
            </Panel>
          )}
        </div>
      </div>
    </div>
  );
}

function StrategyReport({ result }: { result: StrategyBacktestResult }) {
  return (
    <>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Trades" value={result.trades} hint={`${result.samples} samples · ${result.setups} filled`} />
        <Stat
          label="Win rate"
          value={result.win_rate_visible ? `${result.win_rate}%` : "—"}
          hint={`${result.wins}W / ${result.losses}L`}
          tone={(result.total_r ?? 0) >= 0 ? "bull" : "bear"}
        />
        <Stat
          label="Total R"
          value={`${result.total_r > 0 ? "+" : ""}${result.total_r}R`}
          hint={result.expectancy === null ? "no graded trades" : `expectancy ${result.expectancy}R`}
        />
        <Stat label="Max drawdown" value={`${result.max_drawdown}R`} hint="peak to trough" tone="bear" />
      </div>

      <Panel>
        <SectionTitle right={<Badge tone="neutral">{result.strategy.id}</Badge>}>
          {result.strategy.name}
        </SectionTitle>
        <p className="mb-2 text-[13px] text-[#a1a1aa]">
          {result.strategy.family_name ?? result.strategy.family} · {result.symbol} {result.timeframe}
        </p>
        {result.equity.length > 1 ? (
          <div className="rounded-xl border border-[#fafafa]/[0.08] bg-gradient-to-b from-[#e3af35]/[0.05] to-transparent p-4">
            <Sparkline points={result.equity} tone={result.total_r >= 0 ? "bull" : "bear"} className="h-24" />
          </div>
        ) : (
          <p className="text-[14px] text-[#a1a1aa]">No closed trades in this sample — nothing to draw.</p>
        )}
        <p className="mt-2 text-[13px] leading-relaxed text-[#71717a]">{result.note}</p>
      </Panel>

      {result.recent.length ? (
        <Panel>
          <SectionTitle>Last {result.recent.length} setups</SectionTitle>
          <div className="overflow-x-auto">
            <table className="w-full text-left font-mono text-[12px]">
              <thead className="text-[#71717a]">
                <tr>
                  <th className="py-1 pr-3 font-normal">bar</th>
                  <th className="py-1 pr-3 font-normal">side</th>
                  <th className="py-1 pr-3 font-normal">entry</th>
                  <th className="py-1 pr-3 font-normal">stop</th>
                  <th className="py-1 pr-3 font-normal">target</th>
                  <th className="py-1 pr-3 font-normal">state</th>
                  <th className="py-1 font-normal">R</th>
                </tr>
              </thead>
              <tbody className="text-[#c3ccc4]">
                {result.recent.map((trade) => (
                  <tr key={`${trade.at}-${trade.side}`} className="border-t border-white/[0.06]">
                    <td className="py-1 pr-3">{new Date(trade.at).toLocaleString()}</td>
                    <td className="py-1 pr-3">{trade.side}</td>
                    <td className="py-1 pr-3">{trade.entry}</td>
                    <td className="py-1 pr-3">{trade.stop}</td>
                    <td className="py-1 pr-3">{trade.target}</td>
                    <td className="py-1 pr-3">{trade.state}</td>
                    <td className="py-1" style={{ color: (trade.r ?? 0) >= 0 ? "#35c79a" : "#f0656f" }}>
                      {trade.r === null ? "—" : `${trade.r > 0 ? "+" : ""}${trade.r}R`}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      ) : null}
    </>
  );
}

function RuleReport({ result }: { result: BacktestResult }) {
  return (
    <>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Trades" value={result.trades} hint={`${result.bars} bars · ${result.timeframe}`} />
        <Stat
          label="Win rate"
          value={result.win_rate_visible ? `${result.win_rate}%` : "—"}
          hint={`${result.wins}W / ${result.losses}L`}
          tone={result.win_rate >= 43 ? "bull" : "bear"}
        />
        <Stat label="Total R" value={`${result.total_r > 0 ? "+" : ""}${result.total_r}R`} hint="sum of closed trades" />
        <Stat label="Max drawdown" value={`${result.max_drawdown}R`} hint="peak to trough" tone="bear" />
      </div>

      <Panel>
        <SectionTitle right={<Badge tone="neutral">{result.rules}</Badge>}>Equity</SectionTitle>
        {result.equity && result.equity.length > 1 ? (
          <div className="rounded-xl border border-[#fafafa]/[0.08] bg-gradient-to-b from-[#e3af35]/[0.05] to-transparent p-4">
            <Sparkline points={result.equity} tone={result.total_r >= 0 ? "bull" : "bear"} className="h-24" />
          </div>
        ) : (
          <p className="text-[14px] text-[#a1a1aa]">No equity series returned for this run.</p>
        )}
        <p className="mt-2 text-[14px] leading-relaxed text-[#a1a1aa]">
          {result.note ?? `Average hold ${result.avg_bars_held} bars.`}
        </p>
        {result.window_limited ? (
          <p className="mt-1 font-mono text-[12px] tracking-[0.04em] text-[#ff9f43]">
            Window limited · {result.bars_available} bars available from the provider
          </p>
        ) : null}
        <p className="mt-2 text-[13px] text-[#71717a]">
          Expectancy {result.expectancy}R · profit factor {result.profit_factor ?? "—"} · sample {result.trades} trades
        </p>
      </Panel>
    </>
  );
}
