"use client";

/**
 * Signal brief — the deterministic read behind the card, in four sheets.
 *
 *   SETUP      the gate rung, trigger, engine, grade and the caveats it carries
 *   CHECKS     the confluence checklist and the level audit — what passed and why
 *   LEVELS     entry / stop / targets with % distance, R multiples and invalidation
 *   MARKET     the higher timeframe, the MTF vote bars and the ICT structure
 *
 * Every value comes from `reasoning` (GET /markets/analysis) — nothing is
 * recomputed or invented here, and a field the read did not return prints "—".
 */

import type { ComponentType, ReactNode } from "react";
import {
  Activity,
  AlertTriangle,
  Check,
  CircleSlash,
  Gauge,
  Layers,
  ShieldCheck,
  Target,
  X,
} from "lucide-react";

import type { Evidence, Reasoning } from "@/lib/analysis-types";
import { isNoSetup } from "@/lib/analysis-types";
import { fmtPrice } from "@/lib/market";
import { cn } from "@/lib/utils";

const BULL = "var(--sb-bull)";
const BEAR = "var(--sb-bear)";
const GOLD = "var(--sb-gold)";
const WARN = "var(--sb-warn)";
const INFO = "var(--sb-info)";

function tidy(text: string | null | undefined): string {
  if (!text) return "";
  return text.replace(/_/g, " ").replace(/\s+/g, " ").trim();
}

function toneForSide(side: string | null | undefined): string {
  const key = (side ?? "").toUpperCase();
  if (key.includes("BULL") || key === "BUY") return BULL;
  if (key.includes("BEAR") || key === "SELL") return BEAR;
  return "var(--sb-text-3)";
}

function Pill({
  children,
  tone = "var(--sb-text-3)",
  title,
}: {
  children: ReactNode;
  tone?: string;
  title?: string;
}) {
  return (
    <span
      title={title}
      className="inline-flex items-center gap-1 rounded border px-1.5 py-[1px] font-mono text-[11px] leading-[1.5] tracking-[0.05em] uppercase"
      style={{
        color: tone,
        borderColor: `color-mix(in srgb, ${tone} 38%, transparent)`,
        background: `color-mix(in srgb, ${tone} 9%, transparent)`,
      }}
    >
      {children}
    </span>
  );
}

function Sheet({
  icon: Icon,
  title,
  right,
  children,
}: {
  icon: ComponentType<{ className?: string }>;
  title: string;
  right?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="rounded-md border border-[var(--sb-line)] bg-[var(--sb-sheet)] p-2.5">
      <div className="mb-2 flex items-center justify-between gap-2">
        <h3 className="flex items-center gap-1.5 font-mono text-[11px] tracking-[0.14em] text-[var(--sb-muted-2)] uppercase">
          <Icon className="h-3 w-3" />
          {title}
        </h3>
        {right}
      </div>
      {children}
    </section>
  );
}

function KV({ label, value, tone, nowrap = false }: { label: string; value: ReactNode; tone?: string; nowrap?: boolean }) {
  return (
    <div className="min-w-0 rounded border border-[var(--sb-line)] bg-[var(--sb-sheet)] px-2 py-1.5">
      <p className="font-mono text-[11px] tracking-[0.12em] text-[var(--sb-muted-2)] uppercase">{label}</p>
      <p
        className={cn("mt-0.5 font-mono text-[11.5px] leading-snug", nowrap ? "whitespace-nowrap tabular-nums" : "truncate")}
        style={{ color: tone ?? "var(--sb-text)" }}
        title={typeof value === "string" ? value : undefined}
      >
        {value || "—"}
      </p>
    </div>
  );
}

/** Vote bar: bearish left, bullish right, proportional to |vote| / 3. */
function VoteBar({ vote }: { vote: number | undefined }) {
  if (typeof vote !== "number" || !Number.isFinite(vote)) return null;
  const pct = Math.min(100, (Math.abs(vote) / 3) * 100) / 2;
  const bull = vote >= 0;
  return (
    <span className="relative h-1 w-14 shrink-0 overflow-hidden rounded-full bg-[var(--sb-line)]" aria-hidden>
      <span className="absolute inset-y-0 left-1/2 w-px bg-[var(--sb-line-strong)]" />
      <span
        className="absolute inset-y-0 rounded-full"
        style={{
          left: bull ? "50%" : `${50 - pct}%`,
          width: `${pct}%`,
          background: bull ? BULL : BEAR,
        }}
      />
    </span>
  );
}

function bulletList(items: string[], max: number, tone: string): ReactNode {
  const shown = items.filter(Boolean).slice(0, max);
  if (!shown.length) return <p className="font-mono text-[11px] text-[var(--sb-muted-2)]">—</p>;
  return (
    <ul className="space-y-1">
      {shown.map((item) => (
        <li key={item} className="flex gap-1.5 font-mono text-[11px] leading-relaxed" style={{ color: tone }}>
          <span aria-hidden className="mt-[6px] h-1 w-1 shrink-0 rounded-full bg-current opacity-70" />
          <span className="min-w-0 text-[var(--sb-text-2)]" title={item}>
            {item}
          </span>
        </li>
      ))}
    </ul>
  );
}

function EvidenceRows({ rows, max }: { rows: Evidence[]; max: number }) {
  const shown = rows.filter(Boolean).slice(0, max);
  if (!shown.length) return <p className="font-mono text-[11px] text-[var(--sb-muted-2)]">—</p>;
  return (
    <ul className="space-y-1">
      {shown.map((row) => (
        <li key={`${row.label}-${row.state}`} className="flex items-center gap-2" title={row.note ?? undefined}>
          <span className="min-w-0 flex-1 truncate font-mono text-[11px] text-[var(--sb-text-2)]">
            <span className="text-[var(--sb-muted)]">{tidy(row.label)}</span> {tidy(row.state)}
          </span>
          <VoteBar vote={row.vote} />
        </li>
      ))}
    </ul>
  );
}

export function SignalBrief({
  reasoning,
  digits,
  stacked = false,
}: {
  reasoning: Reasoning;
  digits: number;
  /** One column: the rail is ~350px wide, so sheets stack instead of pairing. */
  stacked?: boolean;
}) {
  const d = reasoning.decision;
  const noTrade = isNoSetup(d.direction);
  const setup = reasoning.setup;
  const htf = reasoning.htf;
  const confluence = reasoning.confluence;
  const audit = reasoning.audit;
  const ict = reasoning.ict?.raw;
  const risk = Math.abs(d.entry - d.stop);
  const pct = (value: number) => (d.entry ? (Math.abs(value - d.entry) / d.entry) * 100 : null);
  const sideColor = toneForSide(d.direction);
  const quality = d.quality ?? (noTrade ? "low" : null);
  const qualityLabel = quality === "high" ? "full gate" : quality === "medium" ? "partial gate" : noTrade ? "no trade" : "weak gate";
  const qualityColor = quality === "high" ? BULL : quality === "medium" ? GOLD : WARN;

  return (
    <div
      className={cn(
        "signal-brief grid gap-2.5 border-t border-[var(--sb-line)] bg-[var(--sb-bg)] px-3 py-2.5",
        stacked ? "grid-cols-1" : "md:grid-cols-2",
      )}
    >
      {/* ── SETUP ─────────────────────────────────────────────────── */}
      <Sheet
        icon={Gauge}
        title="Setup"
        right={<Pill tone={qualityColor} title={d.tier_label ?? undefined}>{qualityLabel}</Pill>}
      >
        <div className="mb-2 flex flex-wrap items-center gap-1.5">
          <Pill tone={sideColor}>{tidy(d.direction)}</Pill>
          <Pill tone={d.order_type === "LIMIT" ? GOLD : "var(--sb-text-3)"}>
            {d.order_type === "LIMIT" ? "limit order" : d.order_type === "NONE" ? "no order" : "market order"}
          </Pill>
          {d.trade_ready === true ? <Pill tone={BULL}>trade ready</Pill> : <Pill tone={WARN}>plan only</Pill>}
          {d.grade || typeof d.strength === "number" ? (
            <Pill tone={GOLD} title={d.tier_label ?? undefined}>
              {d.grade ? `grade ${d.grade}` : ""}
              {typeof d.strength === "number" ? ` · ${Math.round(d.strength * 100)}/100` : ""}
            </Pill>
          ) : null}
        </div>
        <div className="grid grid-cols-2 gap-1.5">
          <KV label="Trigger" value={tidy(setup?.trigger ?? "—")} />
          <KV label="Stop" value={setup?.stop_atr ? `${setup.stop_atr}× ATR` : "—"} />
          <KV label="HTF trend" value={tidy(setup?.htf_trend ?? htf?.bias ?? "—")} tone={toneForSide(htf?.bias)} />
          <KV
            label="Engine"
            value={d.engine_label ?? "SABAY Engine v26.0"}
            tone={GOLD}
          />
        </div>
        {setup?.trigger_note ? (
          <p className="mt-2 line-clamp-2 font-mono text-[11px] leading-relaxed text-[var(--sb-text-3)]" title={setup.trigger_note}>
            {tidy(setup.trigger_note)}
          </p>
        ) : null}
        {d.tier_label ? (
          <p className="mt-1 font-mono text-[11px] text-[var(--sb-muted-2)]">{tidy(d.tier_label)}</p>
        ) : null}
        {d.warnings && d.warnings.length > 0 ? (
          <p className="mt-2 flex items-start gap-1.5 rounded border border-[var(--sb-gold)]/40 bg-[var(--sb-gold-soft)] px-2 py-1.5 font-mono text-[11px] leading-relaxed text-[var(--sb-warn-ink)]" title={d.warnings.join(" ")}>
            <AlertTriangle className="mt-[1px] h-3 w-3 shrink-0" style={{ color: WARN }} />
            <span className="line-clamp-2">{tidy(d.warnings[0])}</span>
          </p>
        ) : null}
      </Sheet>

      {/* ── CHECKS ────────────────────────────────────────────────── */}
      <Sheet
        icon={ShieldCheck}
        title="Checks"
        right={
          confluence ? (
            <Pill tone={confluence.passed ? BULL : WARN}>
              confluence {confluence.met}/{confluence.total}
            </Pill>
          ) : undefined
        }
      >
        {confluence ? (
          <ul className="space-y-1">
            {confluence.checks.filter((check) => check.applicable !== false).slice(0, 6).map((check) => (
              <li key={check.name} className="flex items-start gap-1.5" title={check.detail}>
                {check.met ? (
                  <Check className="mt-[1px] h-3 w-3 shrink-0" style={{ color: BULL }} />
                ) : (
                  <X className="mt-[1px] h-3 w-3 shrink-0" style={{ color: WARN }} />
                )}
                <span className="min-w-0 flex-1">
                  <span className="font-mono text-[11px] text-[var(--sb-text)]">{tidy(check.name)}</span>
                  <span className="ml-1 block truncate font-mono text-[11px] text-[var(--sb-muted-2)]">{tidy(check.detail)}</span>
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="font-mono text-[11px] text-[var(--sb-muted-2)]">No confluence checklist on this read.</p>
        )}

        {audit ? (
          <div className="mt-2 border-t border-[var(--sb-line)] pt-2">
            <div className="flex items-center justify-between gap-2">
              <span className="font-mono text-[11px] tracking-[0.12em] text-[var(--sb-muted-2)] uppercase">Level audit</span>
              {audit.ok === true ? <Pill tone={BULL}>levels ok</Pill> : audit.ok === false ? <Pill tone={BEAR}>levels refused</Pill> : <Pill tone="var(--sb-text-3)">skipped</Pill>}
            </div>
            {audit.failed.length > 0 ? (
              <p className="mt-1 font-mono text-[11px] leading-relaxed" style={{ color: BEAR }}>
                {audit.failed.join(" · ")}
              </p>
            ) : (
              <p className="mt-1 truncate font-mono text-[11px] text-[var(--sb-muted-2)]" title={audit.checks.filter((c) => c.ok).map((c) => c.name).join(" · ")}>
                {audit.checks.filter((c) => c.ok).map((c) => c.name).join(" · ") || "no checks"}
              </p>
            )}
          </div>
        ) : null}

        {reasoning.conflicts.filter(Boolean).length > 0 ? (
          <div className="mt-2 border-t border-[var(--sb-line)] pt-2">
            <span className="font-mono text-[11px] tracking-[0.12em] text-[var(--sb-muted-2)] uppercase">Conflicts</span>
            <div className="mt-1">{bulletList(reasoning.conflicts, 2, WARN)}</div>
          </div>
        ) : null}
      </Sheet>

      {/* ── LEVELS & RISK ─────────────────────────────────────────── */}
      <Sheet
        icon={Target}
        title="Levels & risk"
        right={
          <Pill tone={GOLD}>
            R:R 1:{d.rr ?? "—"}
          </Pill>
        }
      >
        {noTrade ? (
          <p className="font-mono text-[11px] leading-relaxed text-[var(--sb-text-3)]">
            No priced levels on this read — the engine refused a setup rather than quoting one.
          </p>
        ) : (
          <>
            <div className="grid grid-cols-2 gap-1.5">
              <KV label="Entry" value={fmtPrice(d.entry, digits)} nowrap />
              <KV label="Stop" value={fmtPrice(d.stop, digits)} tone={BEAR} nowrap />
              <KV label="TP 1" value={fmtPrice(d.tp1, digits)} tone={BULL} nowrap />
              <KV label="TP 2" value={fmtPrice(d.tp2, digits)} tone={BULL} nowrap />
              {d.tp3 != null ? <KV label="TP 3" value={fmtPrice(d.tp3, digits)} tone={BULL} nowrap /> : null}
              {d.tp4 != null ? <KV label="TP 4" value={fmtPrice(d.tp4, digits)} tone={BULL} nowrap /> : null}
              {d.tp5 != null ? <KV label="TP 5" value={fmtPrice(d.tp5, digits)} tone={BULL} nowrap /> : null}
            </div>
            <div className="mt-2 grid grid-cols-2 gap-1.5">
              <KV
                label="Risk"
                value={`${pct(d.stop)?.toFixed(2) ?? "—"}% · ${(risk).toLocaleString("en-US", { maximumFractionDigits: digits })}`}
                tone={BEAR}
              />
              <KV
                label="Reward TP1"
                value={`+${pct(d.tp1)?.toFixed(2) ?? "—"}%`}
                tone={BULL}
              />
            </div>
            <div className="mt-2 border-t border-[var(--sb-line)] pt-2">
              <span className="font-mono text-[11px] tracking-[0.12em] text-[var(--sb-muted-2)] uppercase">Voided if</span>
              <div className="mt-1">{bulletList(reasoning.invalidation, 3, WARN)}</div>
            </div>
          </>
        )}
      </Sheet>

      {/* ── MARKET READ ───────────────────────────────────────────── */}
      <Sheet
        icon={Layers}
        title="Market read"
        right={
          htf?.available ? (
            <Pill
              tone={htf.agreement === "confirms" ? BULL : htf.agreement === "conflicts" ? BEAR : "var(--sb-text-3)"}
              title={htf.summary ?? undefined}
            >
              {htf.timeframe} {htf.agreement}
            </Pill>
          ) : undefined
        }
      >
        {htf?.available ? (
          <div className="mb-2">
            <div className="flex flex-wrap items-center gap-1.5">
              <Pill tone={toneForSide(htf.decision ?? htf.bias)}>
                {tidy(htf.decision ?? htf.bias)}
              </Pill>
              {typeof htf.rsi === "number" ? <Pill tone={GOLD}>RSI {htf.rsi.toFixed(1)}</Pill> : null}
              {htf.levels ? (
                <span className="font-mono text-[11px] text-[var(--sb-muted)]">
                  S <span className="text-[var(--sb-text-2)]">{fmtPrice(htf.levels.support, digits)}</span> · R{" "}
                  <span className="text-[var(--sb-text-2)]">{fmtPrice(htf.levels.resistance, digits)}</span>
                </span>
              ) : null}
            </div>
            {htf.summary ? (
              <p className="mt-1.5 line-clamp-2 font-mono text-[11px] leading-relaxed text-[var(--sb-text-3)]" title={htf.summary}>
                {tidy(htf.summary)}
              </p>
            ) : null}
          </div>
        ) : null}

        {reasoning.mtf.length > 0 ? (
          <div className="mb-2">
            <span className="font-mono text-[11px] tracking-[0.12em] text-[var(--sb-muted-2)] uppercase">Timeframes · {tidy(reasoning.mtf_bias) || "—"}</span>
            <div className="mt-1 grid grid-cols-2 gap-x-3 gap-y-1">
              {reasoning.mtf.slice(0, 4).map((row) => (
                <div key={row.timeframe} className="flex items-center gap-1.5" title={row.note ?? undefined}>
                  <span className="w-7 shrink-0 font-mono text-[11px] text-[var(--sb-muted)]">{row.timeframe}</span>
                  <span className="w-8 shrink-0 font-mono text-[11px]" style={{ color: toneForSide(row.state) }}>
                    {row.state === "BUY" ? "BUY" : row.state === "SELL" ? "SELL" : tidy(row.state)}
                  </span>
                  <VoteBar vote={row.vote} />
                </div>
              ))}
            </div>
          </div>
        ) : null}

        {ict ? (
          <div className="border-t border-[var(--sb-line)] pt-2">
            <span className="font-mono text-[11px] tracking-[0.12em] text-[var(--sb-muted-2)] uppercase">Structure</span>
            <div className="mt-1 flex flex-wrap items-center gap-1">
              {ict.bos ? <Pill tone={toneForSide(ict.bos)}>{tidy(ict.bos)}</Pill> : null}
              {ict.zone ? <Pill tone={GOLD}>{tidy(ict.zone)}</Pill> : null}
              {typeof ict.range_position === "number" ? (
                <Pill tone={INFO}>range {Math.round(Math.max(0, Math.min(1, ict.range_position)) * 100)}%</Pill>
              ) : null}
              {ict.fvgs?.length ? <Pill tone="var(--sb-text-3)">{ict.fvgs.length} FVG</Pill> : null}
              {ict.order_block?.kind ? (
                <Pill tone={toneForSide(ict.order_block.kind)}>{ict.order_block.mitigated ? "mitigated OB" : "OB"}</Pill>
              ) : null}
            </div>
            {ict.liquidity_sweep ? (
              <p className="mt-1 truncate font-mono text-[11px] text-[var(--sb-muted)]" title={ict.liquidity_sweep}>
                sweep · {tidy(ict.liquidity_sweep)}
              </p>
            ) : null}
          </div>
        ) : null}

        <p className="mt-2 truncate border-t border-[var(--sb-line)] pt-1.5 font-mono text-[11px] text-[var(--sb-muted-2)]" title={reasoning.sources.timeframes.join(" · ")}>
          {reasoning.sources.provider} · {reasoning.sources.timeframes.join("/")} ·{" "}
          {reasoning.freshness?.age_minutes !== null && reasoning.freshness?.age_minutes !== undefined
            ? `age ${reasoning.freshness.age_minutes.toFixed(0)}m`
            : "age —"}
          {reasoning.freshness?.stale ? " · stale" : ""}
        </p>
      </Sheet>
    </div>
  );
}
