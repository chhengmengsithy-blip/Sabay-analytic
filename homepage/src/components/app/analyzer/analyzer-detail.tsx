"use client";

/**
 * The evidence behind a chart-analyzer verdict.
 *
 * The verdict card answers "what is the plan"; these panels answer "why, and
 * what could make it wrong": the six agents, the higher-timeframe check, the
 * structural read, the case against, what the screenshot actually showed, the
 * four candidates that were scored, and the market snapshot the read ran on.
 * Every value is already on the API response — nothing is inferred here.
 */

import type { ComponentType, ReactNode } from "react";
import {
  Activity,
  Building2,
  Check,
  CircleAlert,
  CircleCheck,
  CircleSlash,
  Eye,
  FileSearch,
  Gauge,
  Layers,
  Newspaper,
  Scale,
  ScanEye,
  ShieldCheck,
  Sigma,
  TriangleAlert,
  Waves,
  X,
} from "lucide-react";

import type { ChartRead } from "@/lib/desk-api";
import type { SixAgentOutcome } from "@/lib/analysis-types";
import { fmtPrice } from "@/lib/market";
import { cn } from "@/lib/utils";
import { tidy, toPoints } from "@/components/app/analyzer/analyzer-verdict";

const BULL = "var(--bull)";
const BEAR = "var(--bear)";
const WARN = "var(--warn)";
const GOLD = "var(--accent)";
const INFO = "var(--info)";
const VIOLET = "var(--violet)";
const INK = "var(--d3-text-3)";
const tint = (color: string, pct = 10) => `color-mix(in srgb, ${color} ${pct}%, transparent)`;

type ChartResult = ChartRead;

function directionTone(dir: string | null | undefined): string {
  const key = (dir ?? "").toUpperCase();
  if (key.startsWith("BULL") || key === "BUY" || key === "APPROVED" || key === "OK") return BULL;
  if (key.startsWith("BEAR") || key === "SELL" || key === "REJECTED" || key === "ERROR") return BEAR;
  if (key === "CONDITIONAL" || key === "WAIT" || key.startsWith("NO")) return WARN;
  return INK;
}

function Chip({
  children,
  tone = INK,
  icon,
  title,
  solid = false,
}: {
  children: ReactNode;
  tone?: string;
  icon?: ReactNode;
  title?: string;
  solid?: boolean;
}) {
  return (
    <span
      title={title}
      className="inline-flex items-center gap-1 rounded-full border px-2 py-[2px] font-mono text-[10px] tracking-[0.06em] whitespace-nowrap uppercase"
      style={{
        color: solid ? "var(--ink-solid-on)" : tone,
        borderColor: solid ? "transparent" : tint(tone, 36),
        background: solid ? tone : tint(tone, 9),
      }}
    >
      {icon}
      {children}
    </span>
  );
}

function Card({
  title,
  icon: Icon,
  right,
  children,
  className,
}: {
  title: string;
  icon?: ComponentType<{ className?: string }>;
  right?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section
      className={cn(
        "rounded-[var(--d3-r)] border border-[var(--d3-line)] bg-[var(--d3-surface)] p-4",
        className,
      )}
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h3 className="flex items-center gap-1.5 font-mono text-[10.5px] tracking-[0.14em] text-[var(--d3-text-3)] uppercase">
          {Icon ? <Icon className="h-3.5 w-3.5" /> : null}
          {title}
        </h3>
        {right}
      </div>
      {children}
    </section>
  );
}

function KV({
  label,
  value,
  tone,
  compact = false,
}: {
  label: string;
  value: ReactNode;
  tone?: string;
  compact?: boolean;
}) {
  return (
    <div className="min-w-0 rounded-[var(--d3-r)] border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-2.5 py-2">
      <p className="d3-label text-[9.5px] tracking-[0.1em]">{label}</p>
      <p
        className={cn("mt-1 font-mono leading-snug break-words", compact ? "text-[11px]" : "text-[12px]")}
        style={{ color: tone ?? "var(--d3-text)" }}
      >
        {value || "—"}
      </p>
    </div>
  );
}

function Bullets({ items, empty, max = 5 }: { items: string[]; empty?: string; max?: number }) {
  const shown = (items ?? []).filter(Boolean).slice(0, max);
  if (!shown.length) {
    return empty ? <p className="text-[12px] leading-relaxed text-[var(--d3-text-3)]">{empty}</p> : null;
  }
  return (
    <ul className="space-y-1.5">
      {shown.map((item) => (
        <li key={item} className="flex gap-2 text-[12.5px] leading-relaxed text-[var(--d3-text-2)]">
          <span aria-hidden className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-[var(--d3-text-3)]" />
          <span className="min-w-0">{tidy(item)}</span>
        </li>
      ))}
    </ul>
  );
}

/* ── six agents ─────────────────────────────────────────────────────── */

function AgentShell({
  icon: Icon,
  name,
  direction,
  confidence,
  status,
  summary,
  missing,
  details,
}: {
  icon: ComponentType<{ className?: string }>;
  name: string;
  direction: string;
  confidence: number;
  status: "ok" | "unavailable" | "error";
  summary: string;
  missing?: string[];
  details?: ReactNode;
}) {
  const tone = directionTone(direction);
  const pct = Math.max(0, Math.min(100, Math.round((confidence || 0) * 100)));
  const hasDetails = Boolean(details);
  return (
    <article className="flex h-full flex-col rounded-[var(--d3-r)] border border-[var(--d3-line)] bg-[var(--d3-surface-2)] p-3">
      <div className="flex items-center justify-between gap-2">
        <span className="flex min-w-0 items-center gap-1.5 text-[12.5px] font-medium text-[var(--d3-text)]">
          <Icon className="h-3.5 w-3.5 shrink-0 text-[var(--d3-text-3)]" />
          <span className="truncate">{name}</span>
        </span>
        <Chip tone={status === "ok" ? tone : BEAR}>{tidy(direction)}</Chip>
      </div>

      {status !== "ok" ? (
        <p className="mt-2 text-[12px] leading-relaxed text-[var(--bear)]">
          {direction === "unavailable" ? "This agent could not run." : "This agent returned an error."}
        </p>
      ) : null}

      {confidence > 0 ? (
        <div className="mt-2 flex items-center gap-2">
          <span className="h-1 flex-1 overflow-hidden rounded-full bg-[var(--d3-line)]">
            <span className="block h-full rounded-full" style={{ width: `${pct}%`, background: tone }} />
          </span>
          <span className="font-mono text-[10px] tabular-nums text-[var(--d3-text-3)]">{pct}%</span>
        </div>
      ) : null}

      {summary ? (
        <p className="mt-2 text-[12px] leading-relaxed text-[var(--d3-text-2)]" title={summary}>
          {tidy(summary)}
        </p>
      ) : null}

      {hasDetails ? (
        <details className="group mt-2 border-t border-[var(--d3-line)] pt-1.5">
          <summary className="cursor-pointer list-none font-mono text-[10px] tracking-[0.08em] text-[var(--d3-text-3)] uppercase transition-colors select-none hover:text-[var(--d3-text)]">
            <span className="group-open:hidden">+ details</span>
            <span className="hidden group-open:inline">− hide details</span>
          </summary>
          <div className="mt-2 space-y-2">{details}</div>
        </details>
      ) : null}

      {missing && missing.length > 0 ? (
        <details className="mt-1.5">
          <summary className="cursor-pointer list-none font-mono text-[10px] tracking-[0.08em] text-[var(--d3-text-3)] uppercase select-none hover:text-[var(--d3-text)]">
            could not see · {missing.length}
          </summary>
          <ul className="mt-1.5 space-y-1">
            {missing.slice(0, 4).map((item) => (
              <li key={item} className="text-[11.5px] leading-relaxed text-[var(--d3-text-3)]">
                · {tidy(item)}
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </article>
  );
}

function MiniLabel({ children }: { children: ReactNode }) {
  return (
    <p className="mt-2 mb-1 font-mono text-[9.5px] tracking-[0.1em] text-[var(--d3-text-3)] uppercase first:mt-0">
      {children}
    </p>
  );
}

export function AgentsBoard({ agents }: { agents: SixAgentOutcome | null }) {
  if (!agents) {
    return (
      <Card title="Six agents" icon={Sigma}>
        <p className="text-[12.5px] text-[var(--d3-text-3)]">
          The six-agent panel did not run for this read — the verdict comes from the engine alone.
        </p>
      </Card>
    );
  }
  const { technical: t, fundamental: f, sentiment: s, news: n, risk: r, final: fin } = agents;

  return (
    <Card
      title="Six agents"
      icon={Sigma}
      right={
        <Chip tone={agents.status === "completed" ? BULL : WARN} title="How many agents completed">
          {agents.status}
        </Chip>
      }
    >
      <div className="grid auto-rows-fr gap-2.5 sm:grid-cols-2">
        <AgentShell
          icon={Activity}
          name="Technical"
          direction={t.agent.direction}
          confidence={t.agent.confidence}
          status={t.agent.status}
          summary={t.agent.summary}
          missing={t.agent.missing}
          details={
            <>
              <div className="grid grid-cols-3 gap-1.5">
                <KV compact label="Trend" value={tidy(t.trend)} />
                <KV compact label="Momentum" value={tidy(t.momentum)} />
                <KV compact label="Volatility" value={tidy(t.volatility)} />
              </div>
              <div>
                <MiniLabel>Structure</MiniLabel>
                <Bullets items={t.structure} max={3} />
              </div>
              <div>
                <MiniLabel>Key levels</MiniLabel>
                <Bullets items={t.levels} max={3} />
              </div>
              <div>
                <MiniLabel>Indicators</MiniLabel>
                <Bullets items={t.indicators} max={4} />
              </div>
              {t.strategies.length > 0 ? (
                <div>
                  <MiniLabel>Strategies</MiniLabel>
                  <div className="flex flex-wrap gap-1">
                    {t.strategies.slice(0, 6).map((strategy) => (
                      <Chip key={strategy.id} tone={directionTone(strategy.status === "NO_SETUP" ? "NO" : strategy.direction)}>
                        {tidy(strategy.name)} · {tidy(strategy.status)}
                      </Chip>
                    ))}
                  </div>
                </div>
              ) : null}
            </>
          }
        />

        <AgentShell
          icon={Building2}
          name="Fundamental"
          direction={f.bias}
          confidence={f.agent.confidence}
          status={f.agent.status}
          summary={f.agent.summary}
          missing={f.agent.missing}
          details={
            <>
              <div className="grid grid-cols-2 gap-1.5">
                <KV label="Macro regime" value={tidy(f.macro_regime)} />
                <KV label="Evidence" value={`${f.evidence.length} · upcoming ${f.upcoming.length}`} />
              </div>
              <div>
                <MiniLabel>Drivers</MiniLabel>
                <Bullets items={f.drivers} empty="No macro drivers on the tape." max={3} />
              </div>
              <div>
                <MiniLabel>Risks</MiniLabel>
                <Bullets items={f.risks} empty="No flagged macro risk." max={3} />
              </div>
            </>
          }
        />

        <AgentShell
          icon={Scale}
          name="Sentiment"
          direction={s.bias}
          confidence={s.agent.confidence}
          status={s.agent.status}
          summary={s.agent.summary}
          missing={s.agent.missing}
          details={
            <>
              <div className="grid grid-cols-3 gap-1.5">
                <KV compact label="Overall" value={tidy(s.overall)} />
                <KV compact label="Institutional" value={tidy(s.institutional)} />
                <KV compact label="Retail" value={tidy(s.retail)} />
              </div>
              <div>
                <MiniLabel>Positioning</MiniLabel>
                <Bullets items={s.positioning} empty="No derivatives positioning feed on this desk." max={3} />
              </div>
              <div>
                <MiniLabel>Evidence</MiniLabel>
                <Bullets items={s.evidence} empty="No sentiment reading available." max={3} />
              </div>
            </>
          }
        />

        <AgentShell
          icon={Newspaper}
          name="News"
          direction={n.bias}
          confidence={n.agent.confidence}
          status={n.agent.status}
          summary={n.agent.summary}
          missing={n.agent.missing}
          details={
            <>
              {n.summary ? <p className="text-[12px] leading-relaxed text-[var(--d3-text-2)]">{tidy(n.summary)}</p> : null}
              {n.events.length > 0 ? (
                <div>
                  <MiniLabel>Upcoming releases</MiniLabel>
                  <ul className="space-y-1">
                    {n.events.slice(0, 4).map((event) => (
                      <li key={`${event.title}-${event.in_minutes}`} className="flex items-baseline justify-between gap-2 text-[11.5px]">
                        <span className="min-w-0 truncate text-[var(--d3-text-2)]" title={event.title}>
                          {event.title}
                        </span>
                        <span className="shrink-0 font-mono text-[10px] text-[var(--d3-text-3)]">
                          {event.in_minutes <= 0 ? "now" : `${event.in_minutes}m`}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </>
          }
        />

        <AgentShell
          icon={ShieldCheck}
          name="Risk"
          direction={r.status}
          confidence={r.agent.confidence}
          status={r.agent.status}
          summary={r.agent.summary}
          missing={r.agent.missing}
          details={
            <>
              {r.entry !== null ? (
                <div className="grid grid-cols-4 gap-1.5">
                  <KV compact label="Entry" value={fmtPrice(r.entry, 2)} />
                  <KV compact label="Stop" value={fmtPrice(r.stop ?? 0, 2)} tone={BEAR} />
                  <KV compact label="TP 1" value={fmtPrice(r.tp1 ?? 0, 2)} tone={BULL} />
                  <KV compact label="TP 2" value={fmtPrice(r.tp2 ?? 0, 2)} tone={BULL} />
                  {r.tp3 != null ? <KV compact label="TP 3" value={fmtPrice(r.tp3, 2)} tone={BULL} /> : null}
                  {r.tp4 != null ? <KV compact label="TP 4" value={fmtPrice(r.tp4, 2)} tone={BULL} /> : null}
                  {r.tp5 != null ? <KV compact label="TP 5" value={fmtPrice(r.tp5, 2)} tone={BULL} /> : null}
                </div>
              ) : null}
              <div className="space-y-1 text-[11.5px] leading-relaxed text-[var(--d3-text-2)]">
                {r.entry_check ? <p>· {tidy(r.entry_check)}</p> : null}
                {r.stop_check ? <p>· {tidy(r.stop_check)}</p> : null}
                {r.spread_check ? <p>· {tidy(r.spread_check)}</p> : null}
                {r.volatility_check ? <p>· volatility: {tidy(r.volatility_check)}</p> : null}
                {r.event_risk ? <p>· event risk: {tidy(r.event_risk)}</p> : null}
              </div>
              {r.rejection_reasons.length > 0 ? (
                <div>
                  <MiniLabel>Rejection reasons</MiniLabel>
                  <Bullets items={r.rejection_reasons} max={3} />
                </div>
              ) : null}
            </>
          }
        />

        <AgentShell
          icon={Gauge}
          name="Final decision"
          direction={fin.decision}
          confidence={fin.confidence}
          status={fin.agent.status}
          summary={fin.agent.summary || fin.no_setup_reason || ""}
          missing={fin.missing_agents}
          details={
            <>
              <div className="grid grid-cols-2 gap-1.5">
                <KV label="Setup type" value={tidy(fin.setup_type)} />
                <KV label="Direction" value={tidy(fin.direction)} />
              </div>
              {fin.supporting_strategies.length > 0 ? (
                <div>
                  <MiniLabel>Supporting strategies</MiniLabel>
                  <div className="flex flex-wrap gap-1">
                    {fin.supporting_strategies.slice(0, 6).map((name) => (
                      <Chip key={name} tone={BULL}>
                        {tidy(name)}
                      </Chip>
                    ))}
                  </div>
                </div>
              ) : null}
              {fin.conflicting_strategies.length > 0 ? (
                <div>
                  <MiniLabel>Conflicting strategies</MiniLabel>
                  <div className="flex flex-wrap gap-1">
                    {fin.conflicting_strategies.slice(0, 6).map((name) => (
                      <Chip key={name} tone={BEAR}>
                        {tidy(name)}
                      </Chip>
                    ))}
                  </div>
                </div>
              ) : null}
              {fin.invalidation.length > 0 ? (
                <div>
                  <MiniLabel>Invalidation</MiniLabel>
                  <Bullets items={fin.invalidation} max={3} />
                </div>
              ) : null}
            </>
          }
        />
      </div>
    </Card>
  );
}

/* ── higher timeframe ───────────────────────────────────────────────── */

export function HtfCard({ htf }: { htf: ChartResult["htf"] }) {
  if (!htf) return null;
  const agreement = htf.agreement ?? "unknown";
  const tone = agreement === "confirms" ? BULL : agreement === "conflicts" ? BEAR : INK;
  const pct = typeof htf.confidence === "number" ? Math.round(htf.confidence * 100) : null;
  return (
    <Card
      title="Higher timeframe check"
      icon={Layers}
      right={
        <div className="flex items-center gap-1.5">
          {htf.timeframe ? <Chip tone={INFO}>{htf.timeframe}</Chip> : null}
          <Chip tone={tone}>
            {agreement === "confirms" ? "confirms" : agreement === "conflicts" ? "conflicts" : htf.available ? "neutral" : "unavailable"}
          </Chip>
        </div>
      }
    >
      {!htf.available ? (
        <p className="text-[12.5px] leading-relaxed text-[var(--d3-text-3)]">
          {htf.reason ?? "The higher timeframe could not be read for this chart."}
        </p>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-2">
            <KV label="Bias" value={tidy(htf.bias)} tone={directionTone(htf.bias)} />
            <KV label="Decision" value={tidy(htf.decision)} tone={directionTone(htf.decision)} />
            <KV label="Trend" value={tidy(htf.trend)} />
            <KV label="Momentum" value={tidy(htf.momentum)} />
          </div>
          {pct !== null ? (
            <div className="mt-2 flex items-center gap-2">
              <span className="font-mono text-[10px] tracking-[0.08em] text-[var(--d3-text-3)] uppercase">confidence</span>
              <span className="h-1 flex-1 overflow-hidden rounded-full bg-[var(--d3-line)]">
                <span className="block h-full rounded-full" style={{ width: `${pct}%`, background: tone }} />
              </span>
              <span className="font-mono text-[10.5px] tabular-nums text-[var(--d3-text-2)]">{pct}%</span>
            </div>
          ) : null}
          {htf.summary ? (
            <p className="mt-2.5 text-[12.5px] leading-relaxed text-[var(--d3-text-2)]">{tidy(htf.summary)}</p>
          ) : null}
          {htf.key_level ? (
            <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 font-mono text-[11px] text-[var(--d3-text-3)]">
              <span>
                support <span className="text-[var(--d3-text-2)]">{fmtPrice(htf.key_level.support, 2)}</span>
              </span>
              <span>
                resistance <span className="text-[var(--d3-text-2)]">{fmtPrice(htf.key_level.resistance, 2)}</span>
              </span>
            </div>
          ) : null}
        </>
      )}
    </Card>
  );
}

/* ── structure, levels & strategies ─────────────────────────────────── */

export function StructureCard({ sections }: { sections: ChartResult["sections"] }) {
  if (!sections) return null;
  const blocks: Array<{ key: string; label: string; items: string[] }> = [
    { key: "structure", label: "Market structure", items: sections.structure ?? [] },
    { key: "snr", label: "Key levels", items: sections.snr ?? [] },
    { key: "ict", label: "Liquidity & ICT", items: [...(sections.ict ?? []), ...(sections.liquidity ?? [])] },
    { key: "smc", label: "Smart money", items: sections.smc ?? [] },
    { key: "pa", label: "Price action", items: sections.price_action ?? [] },
    { key: "ind", label: "Indicators", items: sections.technical?.indicators ?? [] },
  ].filter((block) => block.items.length > 0);
  if (!blocks.length) return null;
  const detected = sections.strategies_detected ?? [];

  return (
    <Card title="Structure & levels" icon={Waves}>
      <div className="grid gap-x-5 gap-y-4 sm:grid-cols-2">
        {blocks.map((block) => (
          <div key={block.key}>
            <MiniLabel>{block.label}</MiniLabel>
            <Bullets items={block.items} max={2} />
          </div>
        ))}
      </div>
      {detected.length > 0 ? (
        <div className="mt-3.5 border-t border-[var(--d3-line)] pt-3">
          <MiniLabel>Strategies detected on this series</MiniLabel>
          <div className="flex flex-wrap gap-1">
            {detected.map((name) => (
              <Chip key={name} tone={GOLD}>
                {tidy(name)}
              </Chip>
            ))}
          </div>
        </div>
      ) : null}
    </Card>
  );
}

/* ── the case against ───────────────────────────────────────────────── */

export function CounterCard({ counter }: { counter: ChartResult["counter"] }) {
  if (!counter) return null;
  const groups: Array<{ label: string; tone: string; items: string[] }> = [
    { label: "Against the read", tone: BEAR, items: counter.against ?? [] },
    { label: "Not visible to this read", tone: INK, items: counter.invisible ?? [] },
    { label: "Would void it", tone: WARN, items: counter.would_veto ?? [] },
  ].filter((group) => group.items.length > 0);
  if (!groups.length) return null;
  return (
    <Card
      title="Case against"
      icon={CircleAlert}
      right={counter.direction ? <Chip tone={directionTone(counter.direction)}>{tidy(counter.direction)}</Chip> : undefined}
    >
      <div className="space-y-2.5">
        {groups.map((group) => (
          <div key={group.label}>
            <p className="font-mono text-[10px] tracking-[0.1em] uppercase" style={{ color: group.tone }}>
              {group.label}
            </p>
            <ul className="mt-1 space-y-1">
              {group.items.slice(0, 3).map((item) => (
                <li key={item} className="text-[12px] leading-relaxed text-[var(--d3-text-2)]">
                  · {tidy(item)}
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </Card>
  );
}

/* ── what the screenshot showed ─────────────────────────────────────── */

export function VisionCard({
  image,
  visionCross,
  symbol,
  timeframe,
}: {
  image: ChartResult["image"];
  visionCross: ChartResult["vision_cross"];
  symbol: string;
  timeframe: string;
}) {
  const reading = image.read ? image.reading : null;
  const used = Boolean(reading) && image.quality?.usable_levels !== false;
  const checks = visionCross?.checks ?? image.cross_check?.checks ?? [];
  return (
    <Card
      title="Screenshot read"
      icon={Eye}
      right={
        image.read ? (
          <Chip tone={used ? BULL : WARN}>
            {image.provider ?? "vision"} {used ? "used" : "checked"}
          </Chip>
        ) : (
          <Chip tone={INFO}>live bars</Chip>
        )
      }
    >
      {!image.read || !reading ? (
        <div
          className="rounded-[var(--d3-r)] border px-3 py-2.5 text-[12.5px] leading-relaxed text-[var(--d3-text-2)]"
          style={{ borderColor: tint(INFO, 28), background: tint(INFO, 6) }}
        >
          The picture could not be transcribed, so the read ran on live {symbol} {timeframe} bars instead.{" "}
          {image.reason ? <span className="text-[var(--d3-text-3)]">({tidy(image.reason)})</span> : null}
        </div>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-2">
            <KV label="Trend" value={tidy(reading.trend)} />
            <KV label="Bias" value={tidy(reading.bias)} tone={directionTone(reading.bias)} />
            <KV label="Support" value={reading.support ? fmtPrice(reading.support, 2) : "—"} />
            <KV label="Resistance" value={reading.resistance ? fmtPrice(reading.resistance, 2) : "—"} />
          </div>
          {reading.notes ? (
            <p className="mt-2.5 text-[12.5px] leading-relaxed text-[var(--d3-text-2)]">{tidy(reading.notes)}</p>
          ) : null}
          {reading.patterns.length > 0 || reading.indicators.length > 0 ? (
            <div className="mt-2 flex flex-wrap gap-1">
              {[...reading.patterns, ...reading.indicators].slice(0, 6).map((item) => (
                <Chip key={item} tone={VIOLET}>
                  {tidy(item)}
                </Chip>
              ))}
            </div>
          ) : null}
          {!used ? (
            <p className="mt-2.5 rounded-[var(--d3-r)] border px-3 py-2 text-[12px] leading-relaxed text-[var(--d3-text-2)]"
               style={{ borderColor: tint(WARN, 26), background: tint(WARN, 6) }}>
              The screenshot&apos;s levels were not trusted ({image.levels_ignored ?? image.quality?.checks?.find((check) => check.status !== "pass")?.detail ?? "low quality read"}) — measured bars
              priced the plan.
            </p>
          ) : null}
        </>
      )}

      {checks.length > 0 ? (
        <div className="mt-3 border-t border-[var(--d3-line)] pt-2.5">
          <MiniLabel>Vision vs measured structure</MiniLabel>
          <ul className="space-y-1">
            {checks.slice(0, 4).map((check) => {
              const ok = check.status === "pass" || check.status === "ok" || check.status === "confirmed";
              return (
                <li key={check.level} className="flex items-center justify-between gap-2 text-[11.5px]">
                  <span className="flex min-w-0 items-center gap-1.5 text-[var(--d3-text-2)]">
                    {ok ? (
                      <CircleCheck className="h-3 w-3 shrink-0" style={{ color: BULL }} />
                    ) : check.status === "unmeasurable" ? (
                      <CircleSlash className="h-3 w-3 shrink-0 text-[var(--d3-text-3)]" />
                    ) : (
                      <X className="h-3 w-3 shrink-0" style={{ color: BEAR }} />
                    )}
                    <span className="truncate capitalize">{tidy(check.level)}</span>
                  </span>
                  <span className="shrink-0 font-mono text-[10.5px] text-[var(--d3-text-3)]" title={check.note}>
                    {check.quoted !== null && check.quoted !== undefined
                      ? `${fmtPrice(check.quoted, 2)} vs ${check.measured !== null && check.measured !== undefined ? fmtPrice(check.measured, 2) : "—"}`
                      : tidy(check.status)}
                  </span>
                </li>
              );
            })}
          </ul>
        </div>
      ) : null}
    </Card>
  );
}

/* ── four candidates ────────────────────────────────────────────────── */

export function CandidatesCard({ candidates }: { candidates: ChartResult["candidates"] }) {
  if (!candidates) return null;
  const chosen = candidates.signal_type;
  return (
    <Card
      title="Four candidates"
      icon={FileSearch}
      right={
        <Chip tone={candidates.status === "SIGNAL" ? BULL : WARN}>
          {candidates.status === "SIGNAL" ? tidy(chosen ?? "signal") : "waiting"}
        </Chip>
      }
    >
      <div className="deck-scroll overflow-x-auto rounded-[var(--d3-r)] border border-[var(--d3-line)]">
        <table className="w-full min-w-[840px] border-collapse text-left">
          <thead className="bg-[var(--d3-surface-2)]">
            <tr className="border-b border-[var(--d3-line)]">
              {["Order", "Entry", "Stop", "TP 1", "TP 2", "TP 3", "TP 4", "TP 5", "R:R", "Distance", "Verdict"].map((head) => (
                <th
                  key={head}
                  className="px-3 py-2 font-mono text-[9.5px] tracking-[0.14em] text-[var(--d3-text-3)] uppercase"
                >
                  {head}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {candidates.candidates.map((row) => {
              const isChosen = chosen !== undefined && row.kind === chosen;
              const isBuy = row.side === "BUY";
              return (
                <tr
                  key={row.kind}
                  className={cn(
                    "border-b border-[var(--d3-line)] align-middle last:border-0",
                    isChosen ? "" : "opacity-80",
                  )}
                  style={isChosen ? { background: tint(BULL, 8) } : undefined}
                >
                  <td className="px-3 py-2">
                    <span className="flex items-center gap-1.5 whitespace-nowrap">
                      <span
                        aria-hidden
                        className="h-3 w-[3px] rounded-full"
                        style={{ background: isBuy ? BULL : BEAR, opacity: isChosen ? 1 : 0.55 }}
                      />
                      <span className="font-mono text-[11.5px] tracking-[0.04em] text-[var(--d3-text)]">{tidy(row.kind)}</span>
                      {isChosen ? <Chip tone={BULL}>chosen</Chip> : null}
                    </span>
                  </td>
                  {[row.entry, row.stop, row.tp1, row.tp2, row.tp3, row.tp4, row.tp5].map((value, index) => (
                    <td key={index} className="px-3 py-2 font-mono text-[11.5px] tabular-nums text-[var(--d3-text-2)]">
                      {value === null ? "—" : fmtPrice(value, 2)}
                    </td>
                  ))}
                  <td className="px-3 py-2 font-mono text-[11.5px] tabular-nums text-[var(--d3-text-2)]">
                    {row.rr !== null ? `${row.rr}R` : "—"}
                  </td>
                  <td className="px-3 py-2 font-mono text-[11.5px] tabular-nums text-[var(--d3-text-2)]">
                    {row.distance_atr !== null ? `${row.distance_atr} ATR` : "—"}
                  </td>
                  <td className="px-3 py-2">
                    {row.eligible ? (
                      <span className="font-mono text-[11px] tabular-nums" style={{ color: isChosen ? BULL : "var(--d3-text-2)" }}>
                        score {row.score.toFixed(1)}
                      </span>
                    ) : (
                      <span
                        className="inline-flex max-w-[210px] items-center gap-1 font-mono text-[10.5px] text-[var(--d3-text-3)]"
                        title={row.blockers.join(" · ")}
                      >
                        <TriangleAlert className="h-3 w-3 shrink-0" style={{ color: WARN }} />
                        <span className="truncate">{tidy(row.blockers[0] ?? "not available")}</span>
                      </span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="mt-2 font-mono text-[11px] leading-relaxed text-[var(--d3-text-3)]">{tidy(candidates.note)}</p>
    </Card>
  );
}

/* ── market snapshot + run ──────────────────────────────────────────── */

export function MarketCard({
  snapshot,
  dataQuality,
  stages,
  checked,
  usage,
  evidenceSummary,
}: {
  snapshot: ChartResult["snapshot"];
  dataQuality: ChartResult["data_quality"];
  stages: ChartResult["stages"];
  checked: string;
  usage: ChartResult["usage"];
  evidenceSummary?: ChartResult["evidence_summary"];
}) {
  const asOf = snapshot?.as_of
    ? new Date(snapshot.as_of).toLocaleString("en-GB", {
        timeZone: "Asia/Bangkok",
        day: "2-digit",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      })
    : null;
  return (
    <Card
      title="Market snapshot & run"
      icon={ScanEye}
      right={
        dataQuality ? (
          <Chip tone={dataQuality.usable ? BULL : BEAR}>{dataQuality.usable ? "data usable" : "data blocked"}</Chip>
        ) : undefined
      }
    >
      {snapshot ? (
        <div className="grid grid-cols-2 gap-2">
          <KV label="Provider" value={tidy(snapshot.provider)} />
          <KV label="Status" value={tidy(snapshot.data_status)} tone={snapshot.data_status === "LIVE" ? BULL : WARN} />
          <KV label="Bars" value={String(snapshot.bars)} />
          <KV label="As of · GMT+7" value={asOf ?? "—"} />
        </div>
      ) : null}

      {dataQuality ? (
        <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[10.5px] text-[var(--d3-text-3)]">
          {typeof dataQuality.age_minutes === "number" ? <span>age {dataQuality.age_minutes}m</span> : null}
          <span>{dataQuality.closed_bars_only ? "closed bars only" : "forming bars included"}</span>
          {dataQuality.fingerprint ? <span>fingerprint {dataQuality.fingerprint}</span> : null}
          {dataQuality.stale ? <span style={{ color: WARN }}>stale</span> : null}
          {dataQuality.market_closed ? <span style={{ color: WARN }}>market closed</span> : null}
        </div>
      ) : null}

      {dataQuality?.reason ? (
        <p className="mt-2 rounded-[var(--d3-r)] border px-3 py-2 text-[12px] leading-relaxed text-[var(--d3-text-2)]"
           style={{ borderColor: tint(BEAR, 26), background: tint(BEAR, 6) }}>
          {tidy(dataQuality.reason)}
        </p>
      ) : null}

      {evidenceSummary ? (
        <div className="mt-3 border-t border-[var(--d3-line)] pt-2.5">
          <MiniLabel>Evidence recorded</MiniLabel>
          <div className="flex flex-wrap gap-1.5">
            {Object.entries(evidenceSummary.by_kind).map(([kind, count]) => (
              <Chip
                key={kind}
                tone={kind === "confirmed" ? BULL : kind === "observed" ? INFO : kind === "inferred" ? GOLD : WARN}
                title={`${count} ${kind} claim${count === 1 ? "" : "s"}`}
              >
                {kind} {count}
              </Chip>
            ))}
            <span className="ml-auto font-mono text-[10px] text-[var(--d3-text-3)]">{evidenceSummary.total} total</span>
          </div>
        </div>
      ) : null}

      {stages.length > 0 ? (
        <div className="mt-3 border-t border-[var(--d3-line)] pt-2.5">
          <MiniLabel>Run stages</MiniLabel>
          <ol className="space-y-1">
            {stages.map((stage, index) => (
              <li key={stage.name} className="flex items-center gap-2 text-[12px]">
                <span className="grid h-4 w-4 shrink-0 place-items-center rounded-full" style={{ background: tint(BULL, 14), color: BULL }}>
                  <Check className="h-2.5 w-2.5" />
                </span>
                <span className="text-[var(--d3-text-2)]">{stage.name}</span>
                <span className="ml-auto font-mono text-[10px] tracking-[0.06em] uppercase" style={{ color: stage.status === "done" ? BULL : WARN }}>
                  {index + 1}. {tidy(stage.status)}
                </span>
              </li>
            ))}
          </ol>
        </div>
      ) : null}

      <p className="mt-3 font-mono text-[10.5px] text-[var(--d3-text-3)]">
        {checked}
        {usage ? ` · analyzer reads left ${usage.analyzer.left}` : ""}
      </p>
    </Card>
  );
}
