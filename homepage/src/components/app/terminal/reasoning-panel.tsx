"use client";

/**
 * SABAY ANALYTICS — AI reasoning panel.
 *
 * Seven sections, in the order a trader reads them: the decision first, then
 * why, then the evidence that could break it. Every line comes from the analysis
 * endpoint, which computes it from the same live bars the chart draws.
 *
 * Design notes (why it looks the way it does):
 * - one accent per meaning: gold = the desk's own read, jade = agrees/bull,
 *   coral = disagrees/bear, amber = caution. Nothing else is colored.
 * - evidence rows carry a tiny **vote bar**: the engine publishes a vote in
 *   [-1, +1] per indicator, and a number nobody can see at a glance is not a
 *   vote. The bar grows from a centre tick — left is bearish, right bullish —
 *   so a page of rows reads as a balance sheet, not a table.
 * - the decision hero keeps a direction accent edge and a soft glow, but no
 *   gradient banners: the numbers are the design.
 */

import { AlertTriangle, Ban, BarChart3, Brain, GitBranch, Layers, Minus, ShieldCheck, Sparkles, Target, TrendingDown, TrendingUp } from "lucide-react";
import { cn } from "@/lib/utils";
import { fmtPrice } from "@/lib/market";
import { isNoSetup } from "@/lib/analysis-types";
import type { AiRead, Evidence, Reasoning } from "@/lib/analysis-types";

const JADE = "#25dca0";
const CORAL = "#ff6b7d";
const AMBER = "#ff9f43";
const GOLD = "#fbd34d";

function Section({
  icon: Icon,
  title,
  count,
  children,
  tone = "neutral",
}: {
  icon: typeof Brain;
  title: string;
  count?: number;
  children: React.ReactNode;
  tone?: "neutral" | "good" | "warn" | "bad";
}) {
  const tint = tone === "good" ? JADE : tone === "warn" ? AMBER : tone === "bad" ? CORAL : GOLD;
  const chipBg =
    tone === "good"
      ? "bg-[#0ecb81]/[0.12]"
      : tone === "warn"
        ? "bg-[#ff9f43]/[0.12]"
        : tone === "bad"
          ? "bg-[#f6465d]/[0.12]"
          : "bg-[#f0b90b]/[0.10]";
  return (
    <section className="border-t border-white/[0.06] px-3 py-3 first:border-t-0">
      <header className="mb-2 flex items-center gap-2">
        <span className={cn("grid h-5 w-5 shrink-0 place-items-center rounded-md", chipBg)}>
          <Icon className="h-3 w-3" style={{ color: tint }} />
        </span>
        {/* h2, not h3: these are the panel's top-level sections, and an h3 under the
            page's h1 skipped a level for anyone navigating by heading. */}
        <h2 className="font-mono text-[11px] tracking-[0.16em] text-[#9aa6b5] uppercase">{title}</h2>
        {count !== undefined ? (
          <span className="ml-auto rounded-full border border-white/[0.09] bg-white/[0.03] px-1.5 py-[1px] font-mono text-[11px] tabular-nums text-[#8d99a6]">
            {count}
          </span>
        ) : null}
      </header>
      {children}
    </section>
  );
}

/** The vote bar: zero in the middle, bullish grows right, bearish grows left. */
function VoteBar({ vote }: { vote: number }) {
  const magnitude = Math.min(1, Math.abs(vote));
  const bullish = vote > 0;
  return (
    <span
      aria-hidden
      className="relative h-1 w-9 shrink-0 overflow-hidden rounded-full bg-white/[0.07]"
      title={`vote ${vote >= 0 ? "+" : ""}${vote.toFixed(2)}`}
    >
      {/* the centre tick is where "no opinion" sits */}
      <span className="absolute left-1/2 top-0 h-full w-px bg-white/[0.18]" />
      <span
        className="absolute top-0 h-full rounded-full"
        style={{
          width: `${magnitude * 50}%`,
          left: bullish ? "50%" : `${50 - magnitude * 50}%`,
          background: bullish ? JADE : CORAL,
          opacity: 0.85,
        }}
      />
    </span>
  );
}

function Row({ e }: { e: Evidence }) {
  const vote = e.vote ?? 0;
  const tone = vote > 0.15 ? JADE : vote < -0.15 ? CORAL : "#9aa6b5";
  return (
    <div className="group flex items-center justify-between gap-2 border-b border-white/[0.04] py-[5px] last:border-b-0">
      <span className="min-w-0 flex-1 truncate font-mono text-[11px] text-[#8d99a6] transition-colors group-hover:text-[#aab5c4]">
        {e.label}
      </span>
      <span className="flex shrink-0 items-center gap-2">
        {e.value ? <span className="font-mono text-[11px] tabular-nums text-[#9aa6b5]">{e.value}</span> : null}
        <span className="w-14 shrink-0 text-right font-mono text-[11px]" style={{ color: tone }}>
          {e.state}
        </span>
        <VoteBar vote={vote} />
      </span>
    </div>
  );
}

/**
 * The short read: the engine's own main reasons, promoted above the evidence
 * tables. A trader should be able to answer "why?" without scrolling through
 * seven technical sections.
 */
function ReasonDigest({ data }: { data: Reasoning }) {
  const reasons = data.main_reasons.filter(Boolean).slice(0, 4);
  const caution =
    (data.confluence?.failed.length ? `Missing checks: ${data.confluence.failed.join(", ")}.` : null) ??
    (data.setup && !data.setup.available ? data.setup.reason : null);

  if (!reasons.length && !caution) return null;

  return (
    <section className="border-b border-white/[0.08] px-3.5 py-3.5">
      <div className="flex items-center gap-2">
        <GitBranch className="h-3.5 w-3.5 text-[#f0b90b]" aria-hidden />
        <h2 className="font-mono text-[11px] tracking-[0.16em] text-[#9aa6b5] uppercase">Why this read</h2>
        <span className="ml-auto font-mono text-[11px] text-[#7c8794]">
          {reasons.length} {reasons.length === 1 ? "reason" : "reasons"}
        </span>
      </div>
      {reasons.length ? (
        <ol className="mt-2.5 space-y-1.5">
          {reasons.map((text, index) => (
            <li key={`${index}-${text}`} className="flex gap-2.5 rounded-lg bg-white/[0.025] px-2.5 py-2">
              <span
                aria-hidden
                className="grid h-[18px] w-[18px] shrink-0 place-items-center rounded-md bg-[#f0b90b]/[0.12] font-mono text-[11px] font-semibold text-[#fbd34d]"
              >
                {index + 1}
              </span>
              <span className="min-w-0 text-[12px] leading-[1.55] text-[#d5dbd1]">{text}</span>
            </li>
          ))}
        </ol>
      ) : null}
      {caution ? (
        <p className="mt-2.5 rounded-lg border-l-2 border-[#ff9f43]/60 bg-[#ff9f43]/[0.05] px-2.5 py-2 text-[12px] leading-relaxed text-[#e8c79a]">
          {caution}
        </p>
      ) : null}
    </section>
  );
}

/** A caution card: amber or coral edge, so the eye separates them from reasons. */
function Caution({ text, tone }: { text: string; tone: "warn" | "bad" }) {
  const color = tone === "warn" ? AMBER : CORAL;
  return (
    <li
      className="flex gap-2 rounded-md border-l-2 bg-white/[0.02] px-2 py-1.5"
      style={{ borderLeftColor: color }}
    >
      <AlertTriangle className="mt-[2px] h-2.5 w-2.5 shrink-0" style={{ color }} />
      <span className="min-w-0 font-mono text-[11px] leading-relaxed text-[#d5dbd1]">{text}</span>
    </li>
  );
}

export function ReasoningPanel({
  data,
  loading,
  error,
  digits,
  ai = null,
}: {
  data: Reasoning | null;
  loading: boolean;
  error: string | null;
  digits: number;
  ai?: AiRead | null;
}) {
  if (loading) {
    return (
      <div className="flex h-full flex-col">
        <div className="flex items-center gap-2 border-b border-white/[0.06] px-3 py-2.5">
          <Brain className="h-3.5 w-3.5 text-[#f0b90b]" />
          <span className="font-mono text-[12px] tracking-[0.16em] text-[#9aa6b5] uppercase">AI reasoning</span>
        </div>
        <div className="space-y-2 p-3">
          {["Reading 4 timeframes", "Weighing technical evidence", "Checking ICT / SMC", "Writing the decision"].map((s) => (
            <div key={s} className="flex items-center gap-2">
              <span className="h-1 w-1 animate-pulse rounded-full bg-[#f0b90b]" />
              <span className="font-mono text-[11px] text-[#667484]">{s}</span>
            </div>
          ))}
          <div className="mt-3 space-y-1.5">
            {[92, 76, 84, 61, 70].map((w, i) => (
              <div key={i} className="h-1.5 animate-pulse rounded-full bg-white/[0.05]" style={{ width: `${w}%` }} />
            ))}
          </div>
        </div>
      </div>
    );
  }

  if (error || !data || !data.available) {
    return (
      <div className="flex h-full flex-col">
        <div className="flex items-center gap-2 border-b border-white/[0.06] px-3 py-2.5">
          <Brain className="h-3.5 w-3.5 text-[#ff9f43]" />
          <span className="font-mono text-[12px] tracking-[0.16em] text-[#9aa6b5] uppercase">AI reasoning</span>
        </div>
        <div className="p-3">
          <p className="font-mono text-[11px] leading-relaxed text-[#ff9f43]">
            {error ?? data?.reason ?? "No read available for this instrument."}
          </p>
          <p className="mt-2 font-mono text-[11px] leading-relaxed text-[#9aa6b5]">
            The panel only prints what the engine can prove from closed bars. It will not fill this space with a guess.
          </p>
        </div>
      </div>
    );
  }

  const d = data.decision;
  const buy = d.direction === "BUY";
  const sell = d.direction === "SELL";
  const noTrade = isNoSetup(d.direction);
  const accent = buy ? JADE : sell ? CORAL : "#98a3b0";

  return (
    <div className="flex h-full flex-col overflow-y-auto">
      <div className="sticky top-0 z-10 flex items-center gap-2 border-b border-white/[0.06] bg-[#141a26]/95 px-3 py-2.5 backdrop-blur">
        <Brain className="h-3.5 w-3.5 text-[#f0b90b]" />
        <span className="font-mono text-[12px] tracking-[0.16em] text-[#9aa6b5] uppercase">AI reasoning</span>
        <span className="ml-auto font-mono text-[11px] tracking-[0.1em] text-[#8d99a6] uppercase">
          {data.sources.timeframes.join(" / ")}
        </span>
      </div>

      {/* final decision — the hero: direction accent edge, soft glow, level tiles */}
      <div
        className={cn(
          "relative overflow-hidden border-b border-white/[0.08]",
          buy ? "bg-[#0ecb81]/[0.06]" : sell ? "bg-[#f6465d]/[0.06]" : "bg-white/[0.02]",
        )}
      >
        {/* the edge the eye anchors on: direction colour, full height, left */}
        <span aria-hidden className="absolute inset-y-0 left-0 w-[3px]" style={{ background: accent, opacity: 0.7 }} />
        <div
          aria-hidden
          className={cn(
            "pointer-events-none absolute -right-10 -top-12 h-32 w-32 rounded-full blur-3xl",
            buy ? "bg-[#0ecb81]/[0.14]" : sell ? "bg-[#f6465d]/[0.14]" : "bg-[#f0b90b]/[0.08]",
          )}
        />
        <div className="relative px-3.5 py-3.5">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-1.5">
              <Target className="h-3 w-3 text-[#f0b90b]" />
              <span className="font-mono text-[11px] tracking-[0.16em] text-[#9aa6b5] uppercase">Final decision</span>
            </div>
            <span className="rounded-full border border-white/[0.09] bg-white/[0.03] px-1.5 py-[1px] font-mono text-[11px] tabular-nums text-[#9aa6b5]">
              score {d.score > 0 ? "+" : ""}
              {d.score.toFixed(1)}
            </span>
          </div>

          <div className="mt-2.5 flex items-end justify-between gap-2">
            <div className="flex items-center gap-2.5">
              <span
                className="grid h-11 w-11 shrink-0 place-items-center rounded-xl border"
                style={{
                  background: buy ? "rgba(14,203,129,0.12)" : sell ? "rgba(246,70,93,0.12)" : "rgba(255,255,255,0.05)",
                  borderColor: buy ? "rgba(14,203,129,0.35)" : sell ? "rgba(246,70,93,0.35)" : "rgba(255,255,255,0.12)",
                }}
              >
                {buy ? (
                  <TrendingUp className="h-5 w-5" style={{ color: JADE }} />
                ) : sell ? (
                  <TrendingDown className="h-5 w-5" style={{ color: CORAL }} />
                ) : (
                  <Minus className="h-5 w-5 text-[#ccd3db]" />
                )}
              </span>
              <div>
                <p
                  className="font-display text-[26px] leading-none font-extrabold tracking-[-0.03em]"
                  style={{ color: buy ? JADE : sell ? CORAL : "#e4e9ef" }}
                >
                  {d.direction}
                </p>
                <p className="mt-1 font-mono text-[11px] tracking-[0.14em] text-[#7c8794] uppercase">
                  {noTrade ? "waiting is the position" : buy ? "long bias" : "short bias"}
                </p>
              </div>
            </div>
            <div className="text-right">
              <p
                className="font-display text-[22px] leading-none font-extrabold tabular-nums"
                style={{ color: buy ? JADE : sell ? CORAL : "#ccd3db" }}
              >
                {d.confidence}%
              </p>
              <p className="mt-1 font-mono text-[11px] tracking-[0.14em] text-[#7c8794] uppercase">confidence</p>
            </div>
          </div>

          <div className="relative mt-3 h-[5px] overflow-hidden rounded-full bg-white/[0.08]">
            <div
              className="h-full rounded-full"
              style={{
                width: `${d.confidence}%`,
                background: buy ? "linear-gradient(90deg, rgba(14,203,129,0.5), #0ecb81)" : sell ? "linear-gradient(90deg, rgba(246,70,93,0.5), #f6465d)" : "#98a3b0",
              }}
            />
          </div>

          {!noTrade ? (
            <div className="mt-3 grid grid-cols-4 gap-1.5">
              {[
                ["Entry", fmtPrice(d.entry, digits), "#e4e9ef"],
                ["Stop", fmtPrice(d.stop, digits), CORAL],
                ["TP 1", fmtPrice(d.tp1, digits), JADE],
                ["TP 2", fmtPrice(d.tp2, digits), JADE],
                ...(d.tp3 != null ? [["TP 3", fmtPrice(d.tp3, digits), JADE] as const] : []),
                ...(d.tp4 != null ? [["TP 4", fmtPrice(d.tp4, digits), JADE] as const] : []),
                ...(d.tp5 != null ? [["TP 5", fmtPrice(d.tp5, digits), JADE] as const] : []),
              ].map(([k, v, c]) => (
                <div
                  key={k}
                  className="rounded-lg border border-white/[0.07] bg-[#10151c] px-1.5 py-1.5"
                  style={{ borderTopColor: c as string, borderTopWidth: 2 }}
                >
                  <p className="font-mono text-[11px] tracking-[0.12em] text-[#7c8794] uppercase">{k}</p>
                  <p className="mt-0.5 font-mono text-[11px] font-semibold tabular-nums" style={{ color: c }}>
                    {v}
                  </p>
                </div>
              ))}
            </div>
          ) : (
            <p className="mt-3 rounded-lg border border-[#ff9f43]/25 bg-[#ff9f43]/[0.06] px-2.5 py-2 font-mono text-[11px] leading-relaxed text-[#e8c79a]">
              No card: the evidence does not clear the desk threshold. Waiting is the position.
            </p>
          )}
        </div>
      </div>

      <ReasonDigest data={data} />

      {data.confluence ? (
        <Section
          icon={ShieldCheck}
          title="Confluence"
          count={data.confluence.met}
          tone={data.confluence.passed ? "good" : "warn"}
        >
          <div className="flex items-center justify-between gap-2">
            <span className="font-mono text-[11px] text-[#9aa6b5]">
              {data.confluence.met}/{data.confluence.total} checks · floor {data.confluence.required}
            </span>
            <span
              className={cn(
                "rounded-full border px-2 py-[1px] font-mono text-[11px] tracking-[0.1em] uppercase",
                data.confluence.passed
                  ? "border-[#0ecb81]/35 bg-[#0ecb81]/[0.08] text-[#25dca0]"
                  : "border-[#ff9f43]/35 bg-[#ff9f43]/[0.08] text-[#ff9f43]",
              )}
            >
              {data.confluence.passed ? "cleared" : "short"}
            </span>
          </div>
          <div className="mt-2 flex flex-wrap gap-1">
            {data.confluence.checks
              .filter((check) => check.applicable !== false)
              .map((check) => (
                <span
                  key={check.name}
                  title={check.detail}
                  className={cn(
                    "flex items-center gap-1 rounded-full border px-2 py-[2px] font-mono text-[11px]",
                    check.met
                      ? "border-[#0ecb81]/25 bg-[#0ecb81]/[0.06] text-[#7fe8c4]"
                      : "border-[#f6465d]/25 bg-[#f6465d]/[0.05] text-[#ffa8b0] line-through decoration-[#f6465d]/60",
                  )}
                >
                  <span className={cn("h-1 w-1 rounded-full", check.met ? "bg-[#0ecb81]" : "bg-[#f6465d]")} />
                  {check.name}
                </span>
              ))}
          </div>
          {data.confluence.failed.length ? (
            <p className="mt-2 font-mono text-[11px] leading-relaxed text-[#ff9f43]">
              Missing: {data.confluence.failed.join(", ")}
            </p>
          ) : null}
          <div className="mt-2.5 space-y-[5px] border-t border-white/[0.06] pt-2">
            <div className="flex items-baseline justify-between gap-2">
              <span className="font-mono text-[11px] text-[#8d99a6]">{data.htf?.timeframe ?? "higher"} timeframe</span>
              <span
                className="font-mono text-[11px] uppercase"
                style={{
                  color:
                    data.htf?.agreement === "confirms" ? JADE : data.htf?.agreement === "conflicts" ? CORAL : "#9aa6b5",
                }}
              >
                {data.htf?.agreement ?? "unknown"}
              </span>
            </div>
            {d.order_type && d.order_type !== "NONE" ? (
              <div className="flex items-baseline justify-between gap-2">
                <span className="font-mono text-[11px] text-[#8d99a6]">order</span>
                <span className="font-mono text-[11px] text-[#ccd3db]">
                  {d.order_type}
                  {d.entry_zone ? ` · ${d.entry_zone.kind}` : ""}
                </span>
              </div>
            ) : null}
            {data.audit?.ok === true ? (
              <div className="flex items-baseline justify-between gap-2">
                <span className="font-mono text-[11px] text-[#8d99a6]">level audit</span>
                <span className="font-mono text-[11px]" style={{ color: JADE }}>
                  passed · {data.audit.rr_tp1}R
                </span>
              </div>
            ) : data.audit?.ok === false ? (
              <div className="flex items-baseline justify-between gap-2">
                <span className="font-mono text-[11px] text-[#8d99a6]">level audit</span>
                <span className="font-mono text-[11px]" style={{ color: CORAL }}>
                  failed · {data.audit.failed.join(", ")}
                </span>
              </div>
            ) : null}
            {data.freshness?.market_closed ? (
              <p className="font-mono text-[11px] leading-relaxed text-[#8d99a6]">
                Session closed — this is the last price of the week, not a dead feed.
              </p>
            ) : data.freshness?.stale ? (
              <p className="font-mono text-[11px] leading-relaxed text-[#ff9f43]">
                Last bar is {data.freshness.age_bars} bars old — the feed is not publishing.
              </p>
            ) : null}
          </div>
        </Section>
      ) : null}

      {data.strategy ? (
        <Section
          icon={Layers}
          title={`Strategy · ${data.strategy.name}`}
          tone={data.strategy.status === "success" ? "good" : "warn"}
        >
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="rounded-full border border-white/[0.09] bg-white/[0.03] px-2 py-[2px] font-mono text-[11px] tracking-[0.1em] text-[#ccd3db] uppercase">
              {data.strategy.status}
            </span>
            {data.strategy.bias ? (
              <span
                className="rounded-full border px-2 py-[2px] font-mono text-[11px] tracking-[0.1em] uppercase"
                style={{
                  color: data.strategy.bias === "BUY" ? JADE : CORAL,
                  borderColor: data.strategy.bias === "BUY" ? "rgba(14,203,129,0.35)" : "rgba(246,70,93,0.35)",
                }}
              >
                reads {data.strategy.bias}
              </span>
            ) : (
              <span className="font-mono text-[11px] text-[#9aa6b5]">no directional verdict</span>
            )}
            {data.strategy.duration_ms !== undefined ? (
              <span className="ml-auto font-mono text-[11px] text-[#8d99a6]">{data.strategy.duration_ms}ms</span>
            ) : null}
          </div>
          {data.strategy.evidence.length > 0 ? (
            <ul className="mt-2 space-y-1.5">
              {data.strategy.evidence.slice(0, 3).map((item, index) => (
                <li
                  key={`${item.kind}-${index}`}
                  className="rounded-md border-l-2 border-[#f0b90b]/50 bg-white/[0.02] px-2 py-1.5 font-mono text-[11px] leading-relaxed text-[#b9c2d4]"
                >
                  {item.statement}
                </li>
              ))}
            </ul>
          ) : null}
          {(data.strategy.warnings ?? []).length > 0 ? (
            <ul className="mt-2 space-y-1.5">
              {(data.strategy.warnings ?? []).slice(0, 3).map((text, index) => (
                <Caution key={`warn-${index}`} text={text} tone="warn" />
              ))}
            </ul>
          ) : null}
        </Section>
      ) : null}

      {ai?.available ? (
        <Section
          icon={Sparkles}
          title={ai.engine === "llm" ? "AI read (model)" : "AI read (fallback)"}
          tone={ai.engine === "llm" ? "good" : "warn"}
        >
          {/* verdict line: side + confidence, then one muted meta line — the
              model's paperwork never outweighs its thesis */}
          <div className="flex items-center justify-between gap-2">
            <span
              className="font-display text-[16px] font-extrabold tracking-[-0.01em]"
              style={{ color: ai.side === "BUY" ? JADE : ai.side === "SELL" ? CORAL : "#ccd3db" }}
            >
              {ai.side === "NO_TRADE" || ai.side === "NO_SETUP" ? "NO SETUP" : ai.side}
            </span>
            <span
              className="font-display text-[14px] font-extrabold tabular-nums"
              style={{ color: ai.side === "BUY" ? JADE : ai.side === "SELL" ? CORAL : "#ccd3db" }}
            >
              {Math.round(ai.confidence * 100)}%
            </span>
          </div>
          <p className="font-mono text-[11px] tracking-[0.08em] text-[#667484]">
            {ai.context.engines_run} engines · {ai.elapsed_ms}ms{ai.provider ? ` · ${ai.provider}` : ""}
          </p>

          {/* the thesis is the point of this section — give it a real card,
              not one more bordered mono fragment */}
          <p className="mt-2 rounded-lg border border-white/[0.07] border-l-2 border-l-[#fbd34d] bg-white/[0.02] px-2.5 py-2 text-[12px] leading-relaxed text-[#d5dbd1]">
            {ai.thesis}
          </p>

          {ai.context.news.items.length ? (
            <div className="mt-2">
              <p className="font-mono text-[11px] tracking-[0.12em] text-[#667484] uppercase">Headlines it weighed</p>
              <ul className="mt-1 space-y-[3px]">
                {ai.context.news.items.slice(0, 3).map((item) => (
                  <li key={item.title} className="flex items-baseline gap-1.5 font-mono text-[11px] leading-relaxed">
                    <span className="min-w-0 flex-1 truncate text-[#9aa6b5]" title={item.title}>
                      {item.title.length > 76 ? `${item.title.slice(0, 76)}…` : item.title}
                    </span>
                    <span className="shrink-0 rounded-full bg-white/[0.05] px-1.5 py-[1px] font-mono text-[11px] tracking-[0.06em] text-[#7c8794]">
                      {item.source} · {item.age_minutes}m
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          {ai.macro_read ? (
            <p className="mt-2 rounded-lg bg-white/[0.02] px-2.5 py-1.5 font-mono text-[11px] leading-relaxed text-[#9aa6b5]">
              {ai.macro_read}
            </p>
          ) : null}
          {ai.risks.slice(0, 2).map((risk) => (
            <Caution key={risk} text={risk} tone="warn" />
          ))}
          {ai.gate ? (
            <Caution text={`gate: ${ai.gate}`} tone="warn" />
          ) : null}
          {ai.error ? (
            <Caution text={`model: ${ai.error}`} tone="bad" />
          ) : null}
        </Section>
      ) : null}

      <Section icon={BarChart3} title="Technical evidence" count={data.technical.length}>
        {data.technical.map((e) => (
          <Row key={e.label} e={e} />
        ))}
      </Section>

      <Section icon={Layers} title="ICT / SMC evidence" count={data.ict.summary.length} tone="warn">
        {data.ict.summary.map((e) => (
          <Row key={e.label} e={e} />
        ))}
        <div className="mt-2 rounded-lg border border-white/[0.07] bg-white/[0.02] px-2.5 py-2">
          <div className="flex items-center justify-between font-mono text-[11px]">
            <span className="text-[#9aa6b5]">{data.ict.raw.zone} of range</span>
            <span className="tabular-nums text-[#ccd3db]">{Math.round(data.ict.raw.range_position * 100)}%</span>
          </div>
          <div className="mt-1.5 h-1 overflow-hidden rounded-full bg-white/[0.06]">
            <div
              className="h-full rounded-full bg-gradient-to-r from-[#f6465d]/60 via-[#f0b90b]/70 to-[#0ecb81]/60"
              style={{ width: `${Math.round(data.ict.raw.range_position * 100)}%` }}
            />
          </div>
          {data.ict.raw.swing_high ? (
            <p className="mt-1.5 font-mono text-[11px] text-[#7c8794]">
              swing {fmtPrice(data.ict.raw.swing_low ?? 0, digits)} – {fmtPrice(data.ict.raw.swing_high, digits)}
            </p>
          ) : null}
        </div>
      </Section>

      <Section icon={Layers} title="Multi-timeframe evidence" count={data.mtf.length}>
        <div className="grid grid-cols-4 gap-1.5">
          {data.mtf.map((m) => {
            const up = m.state === "BUY";
            const down = m.state === "SELL";
            return (
              <div
                key={m.timeframe}
                className="rounded-lg border px-1.5 py-1.5 text-center"
                style={{
                  borderColor: up ? "rgba(14,203,129,0.3)" : down ? "rgba(246,70,93,0.3)" : "rgba(255,255,255,0.07)",
                  background: up ? "rgba(14,203,129,0.06)" : down ? "rgba(246,70,93,0.06)" : "rgba(255,255,255,0.02)",
                }}
              >
                <p className="font-mono text-[11px] tracking-[0.1em] text-[#9aa6b5] uppercase">{m.timeframe}</p>
                <p
                  className="mt-0.5 font-mono text-[12px] font-semibold"
                  style={{ color: up ? JADE : down ? CORAL : "#9aa6b5" }}
                >
                  {up ? "▲" : down ? "▼" : "•"} {m.state === "NEUTRAL" ? "FLAT" : m.state}
                </p>
                <p className="mt-0.5 truncate font-mono text-[11px] text-[#7c8794]" title={m.value}>
                  {m.value}
                </p>
              </div>
            );
          })}
        </div>
        <div className="mt-2 flex items-center justify-between rounded-lg border border-white/[0.07] bg-white/[0.02] px-2.5 py-1.5">
          <span className="font-mono text-[11px] tracking-[0.12em] text-[#8d99a6] uppercase">Aggregate bias</span>
          <span
            className="font-mono text-[12px] font-semibold uppercase"
            style={{ color: data.mtf_bias === "BULLISH" ? JADE : data.mtf_bias === "BEARISH" ? CORAL : "#ccd3db" }}
          >
            {data.mtf_bias}
          </span>
        </div>
      </Section>

      {data.conflicts.length ? (
        <Section icon={AlertTriangle} title="Conflicting evidence" count={data.conflicts.length} tone="warn">
          <ul className="space-y-1.5">
            {data.conflicts.map((c) => (
              <Caution key={c} text={c} tone="warn" />
            ))}
          </ul>
        </Section>
      ) : null}

      {data.invalidation.length ? (
        <Section icon={Ban} title="Invalidation" count={data.invalidation.length} tone="bad">
          <ul className="space-y-1.5">
            {data.invalidation.map((c) => (
              <li
                key={c}
                className="flex items-start gap-2 rounded-md border-l-2 border-[#f6465d]/60 bg-[#f6465d]/[0.04] px-2 py-1.5"
              >
                <ShieldCheck className="mt-[2px] h-2.5 w-2.5 shrink-0" style={{ color: CORAL }} />
                <span className="min-w-0 font-mono text-[11px] leading-relaxed text-[#d5dbd1]">{c}</span>
              </li>
            ))}
          </ul>
        </Section>
      ) : null}

      <div className="mt-auto border-t border-white/[0.06] px-3 py-2">
        <p className="font-mono text-[11px] leading-relaxed tracking-[0.06em] text-[#667484]">
          {data.sources.engine} · {data.bars} closed bars · recomputed on every candle close. Analysis, not advice.
        </p>
      </div>
    </div>
  );
}
