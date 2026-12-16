import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "Features",
  description:
    "What the platform computes, what it refuses to do, and which data source each claim rests on.",
};

const GROUPS = [
  {
    title: "Market data",
    items: [
      "One canonical contract for every instrument, with provider, timestamp and quality on every bar.",
      "Status is explicit: live, delayed, stale, offline, unavailable, partial. A delayed feed never shows as live.",
      "Binance spot for crypto, Yahoo for FX/metals/indices, Alpaca (IEX) and Twelve Data when you connect them.",
      "Health per provider, so a missing key is visible instead of silently replaced by another venue.",
    ],
  },
  {
    title: "Analysis engines",
    items: [
      "22 engines, each one published with its parameters, evidence and invalidations.",
      "Indicators: EMA/SMA/WMA, RSI, MACD, ATR, Bollinger, Stochastic, ADX, CCI, ROC, volume and volatility.",
      "Structure and levels: swing points, BOS, CHoCH, clustered S/R, pivot and Fibonacci levels, level confluence.",
      "ICT/SMC: fair value gaps, order blocks, liquidity sweeps, dealing range, premium/discount, kill zones.",
      "Strategies: BBMA (extreme, re-entry, CSA, MSB), Wyckoff range events, harmonic ratio patterns, Ichimoku TK/Kumo.",
      "Volume at price: POC, 70% value area, HVN/LVN and naked POC. Order-flow pressure is a labelled OHLCV proxy.",
      "Multi-timeframe context with conflicts reported rather than averaged away.",
    ],
  },
  {
    title: "Signals and risk",
    items: [
      "Exactly two targets. TP1 must pay at least the risk; TP2 must be beyond TP1.",
      "A plan that fails the risk gate is refused, with the reason kept on the record.",
      "Lifecycle states are tracked, and the history is immutable.",
      "Confidence is rule agreement, not a win probability.",
    ],
  },
  {
    title: "What it does not do",
    items: [
      "No order execution, no broker link, no managed accounts.",
      "No invented prices when a provider fails — the cell says so instead.",
      "No claims that a news event caused a move without evidence.",
      "No promise of profit, and no fixed latency promise for feeds that do not guarantee one.",
    ],
  },
];

export default function FeaturesPage() {
  return (
    <div className="mx-auto max-w-5xl px-5 py-16 sm:px-8">
      <p className="font-mono text-[12px] tracking-[0.2em] text-white/45 uppercase">Features</p>
      <h1 className="mt-3 font-display text-3xl font-bold text-white sm:text-4xl">
        What the desk computes, and what it refuses to fake.
      </h1>
      <p className="mt-4 max-w-2xl text-[16px] leading-relaxed text-white/65">
        Every item below is implemented in the engine that runs when you press Analyze. Where a
        provider is delayed or missing, the interface says so instead of hiding it.
      </p>

      <div className="mt-12 grid gap-10 sm:grid-cols-2">
        {GROUPS.map((group) => (
          <section key={group.title}>
            <h2 className="font-display text-lg font-semibold text-white">{group.title}</h2>
            <ul className="mt-4 space-y-2.5">
              {group.items.map((item) => (
                <li key={item} className="flex gap-2.5 text-[15px] leading-relaxed text-white/65">
                  <span aria-hidden className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-[#e3af35]" />
                  {item}
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>

      <p className="mt-12 text-[14px] text-white/45">
        Data sources and their limits are documented in the{" "}
        <Link href="/legal/risk" className="underline decoration-white/25 hover:text-white/70">
          risk disclosure
        </Link>
        .
      </p>
    </div>
  );
}
