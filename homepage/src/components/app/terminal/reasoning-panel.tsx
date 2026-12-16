"use client";

/**
 * SABAY ANALYTICS — AI reasoning panel.
 *
 * Seven sections, in the order a trader reads them: the decision first, then
 * why, then the evidence that could break it. Every line comes from the analysis
 * endpoint, which computes it from the same live bars the chart draws.
 */

import { AlertTriangle, Ban, BarChart3, Brain, GitBranch, Layers, Minus, ShieldCheck, Sparkles, Target, TrendingDown, TrendingUp } from "lucide-react";
import { cn } from "@/lib/utils";
import { fmtPrice } from "@/lib/market";
import type { AiRead, Evidence, Reasoning } from "@/lib/analysis-types";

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
  const tint =
    tone === "good" ? "text-[#0ecb81]" : tone === "warn" ? "text-[#ff9f43]" : tone === "bad" ? "text-[#f6465d]" : "text-[#e3af35]";
  const chipBg =
    tone === "good"
      ? "bg-[#0ecb81]/[0.12]"
      : tone === "warn"
        ? "bg-[#ff9f43]/[0.12]"
        : tone === "bad"
          ? "bg-[#f6465d]/[0.12]"
          : "bg-[#e3af35]/[0.10]";
  return (
    <section className="border-t border-[#fafafa]/[0.06] px-3 py-2.5 first:border-t-0">
      <header className="mb-1.5 flex items-center gap-1.5">
        <span className={cn("grid h-5 w-5 shrink-0 place-items-center rounded-md", chipBg)}>
          <Icon className={cn("h-3 w-3", tint)} />
        </span>
        {/* h2, not h3: these are the panel's top-level sections, and an h3 under the
            page's h1 skipped a level for anyone navigating by heading. */}
        <h2 className="font-mono text-[11px] tracking-[0.16em] text-[#9aa6b5] uppercase">{title}</h2>
        {count !== undefined ? <span className="ml-auto font-mono text-[11px] text-[#a1a1aa]">{count}</span> : null}
      </header>
      {children}
    </section>
  );
}

function Row({ e }: { e: Evidence }) {
  const vote = e.vote ?? 0;
  const tone = vote > 0.15 ? "text-[#0ecb81]" : vote < -0.15 ? "text-[#f6465d]" : "text-[#9aa6b5]";
  return (
    <div className="flex items-baseline justify-between gap-2 py-[3px]">
      <span className="min-w-0 truncate font-mono text-[11px] text-[#a1a1aa]">{e.label}</span>
      <span className="flex shrink-0 items-baseline gap-1.5">
        <span className={cn("font-mono text-[11px]", tone)}>{e.state}</span>
        {e.value ? <span className="font-mono text-[11px] tabular-nums text-[#9aa6b5]">{e.value}</span> : null}
      </span>
    </div>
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
          <Brain className="h-3.5 w-3.5 text-[#e3af35]" />
          <span className="font-mono text-[12px] tracking-[0.16em] text-[#9aa6b5] uppercase">AI reasoning</span>
        </div>
        <div className="space-y-2 p-3">
          {["Reading 4 timeframes", "Weighing technical evidence", "Checking ICT / SMC", "Writing the decision"].map((s) => (
            <div key={s} className="flex items-center gap-2">
              <span className="h-1 w-1 rounded-full bg-[#e3af35]" />
              <span className="font-mono text-[11px] text-[#667484]">{s}</span>
            </div>
          ))}
          <div className="mt-3 space-y-1.5">
            {[92, 76, 84, 61, 70].map((w, i) => (
              <div key={i} className="h-1.5 rounded-full bg-white/[0.05]" style={{ width: `${w}%` }} />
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
  const noTrade = d.direction === "NO TRADE";

  return (
    <div className="flex h-full flex-col overflow-y-auto">
      <div className="sticky top-0 z-10 flex items-center gap-2 border-b border-white/[0.06] bg-[#17171b]/95 px-3 py-2.5 backdrop-blur">
        <Brain className="h-3.5 w-3.5 text-[#e3af35]" />
        <span className="font-mono text-[12px] tracking-[0.16em] text-[#9aa6b5] uppercase">AI reasoning</span>
        <span className="ml-auto font-mono text-[11px] tracking-[0.1em] text-[#a1a1aa] uppercase">
          {data.sources.timeframes.join(" / ")}
        </span>
      </div>

      {/* final decision — the hero: direction-colored glow, icon chip, gold hairline */}
      <div
        className={cn(
          "relative overflow-hidden border-b border-[#fafafa]/[0.08] px-3 py-3.5",
          buy ? "bg-[#0ecb81]/[0.06]" : sell ? "bg-[#f6465d]/[0.06]" : "bg-[#fafafa]/[0.02]",
        )}
      >
        <div aria-hidden className="pointer-events-none absolute inset-x-5 top-0 h-px bg-gradient-to-r from-transparent via-[#e3af35]/40 to-transparent" />
        <div
          aria-hidden
          className={cn(
            "pointer-events-none absolute -top-12 -right-10 h-32 w-32 rounded-full blur-3xl",
            buy ? "bg-[#0ecb81]/[0.16]" : sell ? "bg-[#f6465d]/[0.16]" : "bg-[#e3af35]/[0.10]",
          )}
        />
        <div className="relative flex items-center justify-between">
          <div className="flex items-center gap-1.5">
            <Target className="h-3 w-3 text-[#e3af35]" />
            <span className="font-mono text-[11px] tracking-[0.16em] text-[#9aa6b5] uppercase">Final decision</span>
          </div>
          <span className="font-mono text-[11px] text-[#a1a1aa]">score {d.score > 0 ? "+" : ""}{d.score.toFixed(1)}</span>
        </div>
        <div className="relative mt-2 flex items-end justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <span
              className={cn(
                "grid h-10 w-10 shrink-0 place-items-center rounded-xl",
                buy
                  ? "bg-[#0ecb81]/[0.14] text-[#25dca0]"
                  : sell
                    ? "bg-[#f6465d]/[0.14] text-[#ff6b7d]"
                    : "bg-[#fafafa]/[0.07] text-[#ccd3db]",
              )}
            >
              {buy ? <TrendingUp className="h-5 w-5" /> : sell ? <TrendingDown className="h-5 w-5" /> : <Minus className="h-5 w-5" />}
            </span>
            <p
              className={cn(
                "font-display text-[24px] leading-none font-extrabold tracking-[-0.03em]",
                buy ? "text-[#25dca0]" : sell ? "text-[#ff6b7d]" : "text-[#e4e9ef]",
              )}
            >
              {d.direction}
            </p>
          </div>
          <span
            className={cn(
              "rounded-full border px-2 py-[3px] font-mono text-[12px] tabular-nums",
              buy
                ? "border-[#0ecb81]/30 bg-[#0ecb81]/[0.08] text-[#25dca0]"
                : sell
                  ? "border-[#f6465d]/30 bg-[#f6465d]/[0.08] text-[#ff6b7d]"
                  : "border-[#fafafa]/[0.12] bg-[#fafafa]/[0.05] text-[#ccd3db]",
            )}
          >
            {d.confidence}%
          </span>
        </div>
        <div className="relative mt-2.5 h-[5px] overflow-hidden rounded-full bg-[#fafafa]/[0.10]">
          <div
            className={cn("h-full rounded-full", buy ? "bg-[#0ecb81]" : sell ? "bg-[#f6465d]" : "bg-[#98a3b0]")}
            style={{ width: `${d.confidence}%` }}
          />
        </div>

        {!noTrade ? (
          <div className="relative mt-2.5 grid grid-cols-4 gap-px overflow-hidden rounded-xl border border-[#fafafa]/[0.08] bg-[#fafafa]/[0.06]">
            {[
              ["Entry", fmtPrice(d.entry, digits), "#eff1ed"],
              ["Stop", fmtPrice(d.stop, digits), "var(--bear)"],
              ["TP 1", fmtPrice(d.tp1, digits), "var(--bull)"],
              ["TP 2", fmtPrice(d.tp2, digits), "var(--bull)"],
            ].map(([k, v, c]) => (
              <div key={k} className="bg-[#1e242e] px-1.5 py-1.5 text-center">
                <p className="font-mono text-[9px] tracking-[0.12em] text-[#71717a] uppercase">{k}</p>
                <p className="mt-0.5 font-mono text-[11px] tabular-nums" style={{ color: c }}>
                  {v}
                </p>
              </div>
            ))}
          </div>
        ) : (
          <p className="mt-2 font-mono text-[11px] leading-relaxed text-[#a1a1aa]">
            No card: the evidence does not clear the desk threshold. Waiting is the position.
          </p>
        )}
      </div>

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
                "rounded border px-1.5 py-[1px] font-mono text-[11px] tracking-[0.08em] uppercase",
                data.confluence.passed ? "border-[#0ecb81]/35 text-[#0ecb81]" : "border-[#ff9f43]/35 text-[#ff9f43]",
              )}
            >
              {data.confluence.passed ? "cleared" : "short"}
            </span>
          </div>
          <div className="mt-1.5 flex flex-wrap gap-1">
            {data.confluence.checks
              .filter((check) => check.applicable !== false)
              .map((check) => (
                <span
                  key={check.name}
                  title={check.detail}
                  className={cn(
                    "rounded border px-1.5 py-[1px] font-mono text-[11px]",
                    check.met
                      ? "border-[#0ecb81]/25 text-[#7fe8c4]"
                      : "border-[#f6465d]/25 text-[#ffa8b0] line-through decoration-[#f6465d]/60",
                  )}
                >
                  {check.name}
                </span>
              ))}
          </div>
          {data.confluence.failed.length ? (
            <p className="mt-1.5 font-mono text-[11px] leading-relaxed text-[#ff9f43]">
              Missing: {data.confluence.failed.join(", ")}
            </p>
          ) : null}
          <div className="mt-2 space-y-[3px] border-t border-white/[0.06] pt-1.5">
            <div className="flex items-baseline justify-between gap-2">
              <span className="font-mono text-[11px] text-[#a1a1aa]">
                {data.htf?.timeframe ?? "higher"} timeframe
              </span>
              <span
                className={cn(
                  "font-mono text-[11px] uppercase",
                  data.htf?.agreement === "confirms"
                    ? "text-[#0ecb81]"
                    : data.htf?.agreement === "conflicts"
                      ? "text-[#f6465d]"
                      : "text-[#9aa6b5]",
                )}
              >
                {data.htf?.agreement ?? "unknown"}
              </span>
            </div>
            {d.order_type && d.order_type !== "NONE" ? (
              <div className="flex items-baseline justify-between gap-2">
                <span className="font-mono text-[11px] text-[#a1a1aa]">order</span>
                <span className="font-mono text-[11px] text-[#ccd3db]">
                  {d.order_type}
                  {d.entry_zone ? ` · ${d.entry_zone.kind}` : ""}
                </span>
              </div>
            ) : null}
            {data.audit?.ok === true ? (
              <div className="flex items-baseline justify-between gap-2">
                <span className="font-mono text-[11px] text-[#a1a1aa]">level audit</span>
                <span className="font-mono text-[11px] text-[#0ecb81]">
                  passed · {data.audit.rr_tp1}R
                </span>
              </div>
            ) : data.audit?.ok === false ? (
              <div className="flex items-baseline justify-between gap-2">
                <span className="font-mono text-[11px] text-[#a1a1aa]">level audit</span>
                <span className="font-mono text-[11px] text-[#f6465d]">failed · {data.audit.failed.join(", ")}</span>
              </div>
            ) : null}
            {data.freshness?.market_closed ? (
              <p className="font-mono text-[11px] leading-relaxed text-[#a1a1aa]">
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
            <span className="rounded border border-white/[0.09] px-1.5 py-[1px] font-mono text-[11px] tracking-[0.08em] text-[#ccd3db] uppercase">
              {data.strategy.status}
            </span>
            {data.strategy.bias ? (
              <span
                className={cn(
                  "rounded border px-1.5 py-[1px] font-mono text-[12px] tracking-[0.08em] uppercase",
                  data.strategy.bias === "BUY"
                    ? "border-[#0ecb81]/35 text-[#0ecb81]"
                    : "border-[#f6465d]/35 text-[#f6465d]",
                )}
              >
                reads {data.strategy.bias}
              </span>
            ) : (
              <span className="font-mono text-[11px] text-[#9aa6b5]">no directional verdict</span>
            )}
            {data.strategy.duration_ms !== undefined ? (
              <span className="ml-auto font-mono text-[11px] text-[#a1a1aa]">
                {data.strategy.duration_ms}ms
              </span>
            ) : null}
          </div>
          {data.strategy.evidence.length > 0 ? (
            <ul className="mt-1.5 space-y-1">
              {data.strategy.evidence.slice(0, 3).map((item, index) => (
                <li key={`${item.kind}-${index}`} className="font-mono text-[11px] leading-relaxed text-[#a1a1aa]">
                  {item.statement}
                </li>
              ))}
            </ul>
          ) : null}
          {(data.strategy.warnings ?? []).length > 0 ? (
            <ul className="mt-1.5 space-y-1">
              {(data.strategy.warnings ?? []).slice(0, 3).map((text, index) => (
                <li key={`warn-${index}`} className="flex gap-1.5 font-mono text-[11px] leading-relaxed text-[#ff9f43]">
                  <AlertTriangle className="mt-[1px] h-2.5 w-2.5 shrink-0" />
                  <span>{text}</span>
                </li>
              ))}
            </ul>
          ) : null}
        </Section>
      ) : null}

      {ai?.available ? (
        <Section
          icon={Sparkles}
          title={ai.engine === "llm" ? "AI read (model)" : "AI read (fallback)"}
          count={ai.context.news.count}
          tone={ai.engine === "llm" ? "good" : "warn"}
        >
          <div className="flex items-baseline gap-2">
            <span
              className={cn(
                "font-display text-[16px] font-extrabold",
                ai.side === "BUY" ? "text-[#0ecb81]" : ai.side === "SELL" ? "text-[#f6465d]" : "text-[#ccd3db]",
              )}
            >
              {ai.side === "NO_TRADE" || ai.side === "NO_SETUP" ? "NO SETUP" : ai.side}
            </span>
            <span className="font-mono text-[11px] text-[#9aa6b5]">
              model {Math.round(ai.confidence * 100)}% · {ai.context.engines_run} engines · {ai.elapsed_ms}ms
              {ai.provider ? ` · ${ai.provider}` : ""}
            </span>
          </div>
          <p className="mt-1 font-mono text-[11px] leading-relaxed text-[#ccd3db]">{ai.thesis}</p>

          {ai.context.news.items.length ? (
            <ul className="mt-1.5 space-y-[1px]">
              {ai.context.news.items.slice(0, 3).map((item) => (
                <li key={item.title} className="font-mono text-[11px] leading-relaxed text-[#a1a1aa]">
                  · {item.title.length > 76 ? `${item.title.slice(0, 76)}…` : item.title}{" "}
                  <span className="text-[#a1a1aa]">
                    [{item.source}, {item.age_minutes}m]
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-1.5 font-mono text-[11px] text-[#e8c79a]">No headlines were available for this read.</p>
          )}

          {ai.macro_read ? (
            <p className="mt-1 font-mono text-[11px] leading-relaxed text-[#a1a1aa]">{ai.macro_read}</p>
          ) : null}
          {ai.risks.slice(0, 2).map((risk) => (
            <p key={risk} className="mt-1 font-mono text-[11px] leading-relaxed text-[#e8c79a]">
              ! {risk}
            </p>
          ))}
          {ai.gate ? <p className="mt-1 font-mono text-[11px] leading-relaxed text-[#ff9f43]">gate: {ai.gate}</p> : null}
          {ai.error ? <p className="mt-1 font-mono text-[11px] leading-relaxed text-[#8a6f6f]">model: {ai.error}</p> : null}
        </Section>
      ) : null}

      <Section icon={GitBranch} title="Main reasons" count={data.main_reasons.length}>
        <ol className="space-y-1">
          {data.main_reasons.map((r, i) => (
            <li key={r} className="flex gap-1.5 font-mono text-[11px] leading-relaxed text-[#ccd3db]">
              <span className="text-[#a1a1aa]">{i + 1}.</span>
              <span>{r}</span>
            </li>
          ))}
        </ol>
      </Section>

      <Section icon={BarChart3} title="Technical evidence" count={data.technical.length}>
        {data.technical.map((e) => (
          <Row key={e.label} e={e} />
        ))}
      </Section>

      <Section icon={Layers} title="ICT / SMC evidence" count={data.ict.summary.length} tone="warn">
        {data.ict.summary.map((e) => (
          <Row key={e.label} e={e} />
        ))}
        <p className="mt-1 font-mono text-[11px] leading-relaxed text-[#9aa6b5]">
          {data.ict.raw.zone} of range ({Math.round(data.ict.raw.range_position * 100)}%)
          {data.ict.raw.swing_high ? ` · swing ${fmtPrice(data.ict.raw.swing_low ?? 0, digits)}–${fmtPrice(data.ict.raw.swing_high, digits)}` : ""}
        </p>
      </Section>

      <Section icon={Layers} title="Multi-timeframe evidence" count={data.mtf.length}>
        <div className="grid grid-cols-4 gap-1">
          {data.mtf.map((m) => (
            <div
              key={m.timeframe}
              className={cn(
                "rounded border px-1.5 py-1 text-center",
                m.state === "BUY"
                  ? "border-[#0ecb81]/30 bg-[#0ecb81]/[0.08]"
                  : m.state === "SELL"
                    ? "border-[#f6465d]/30 bg-[#f6465d]/[0.08]"
                    : "border-white/[0.07] bg-white/[0.02]",
              )}
            >
              <p className="font-mono text-[11px] tracking-[0.1em] text-[#9aa6b5] uppercase">{m.timeframe}</p>
              <p
                className={cn(
                  "font-mono text-[11px]",
                  m.state === "BUY" ? "text-[#0ecb81]" : m.state === "SELL" ? "text-[#f6465d]" : "text-[#9aa6b5]",
                )}
              >
                {m.state === "BUY" ? "▲" : m.state === "SELL" ? "▼" : "•"} {m.state === "NEUTRAL" ? "FLAT" : m.state}
              </p>
              <p className="font-mono text-[11px] text-[#a1a1aa]">{m.value}</p>
            </div>
          ))}
        </div>
        <p className="mt-1.5 font-mono text-[11px] text-[#9aa6b5]">
          Aggregate bias <span className="text-[#ccd3db]">{data.mtf_bias}</span>
        </p>
      </Section>

      <Section icon={AlertTriangle} title="Conflicting evidence" count={data.conflicts.length} tone="warn">
        <ul className="space-y-1">
          {data.conflicts.map((c) => (
            <li key={c} className="flex gap-1.5 font-mono text-[11px] leading-relaxed text-[#e8c79a]">
              <AlertTriangle className="mt-[2px] h-2.5 w-2.5 shrink-0 text-[#ff9f43]" />
              {c}
            </li>
          ))}
        </ul>
      </Section>

      <Section icon={Ban} title="Invalidation" count={data.invalidation.length} tone="bad">
        <ul className="space-y-1">
          {data.invalidation.map((c) => (
            <li key={c} className="flex gap-1.5 font-mono text-[11px] leading-relaxed text-[#ccd3db]">
              <ShieldCheck className="mt-[2px] h-2.5 w-2.5 shrink-0 text-[#f6465d]/80" />
              {c}
            </li>
          ))}
        </ul>
      </Section>

      <div className="mt-auto border-t border-white/[0.06] px-3 py-2">
        <p className="font-mono text-[11px] leading-relaxed tracking-[0.06em] text-[#a1a1aa]">
          {data.sources.engine} · {data.bars} closed bars · recomputed on every candle close. Analysis, not advice.
        </p>
      </div>
    </div>
  );
}
