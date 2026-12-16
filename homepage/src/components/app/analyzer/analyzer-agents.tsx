"use client";

import type { ReactNode } from "react";
import { Activity, Scale, Wallet } from "lucide-react";

import { Badge, Panel, SectionTitle } from "@/components/app/ui";
import { tidy } from "@/components/app/analyzer/analyzer-verdict";
import type { SixAgentOutcome } from "@/lib/analysis-types";
import { cn } from "@/lib/utils";

/* ----------------------------------------------------------------------------
 * Dedicated Technical / Fundamental / Sentiment analysis sections for the
 * chart analyzer. The backend already produces every field these read; the
 * page previously only showed a compressed one-line agent list, so these
 * three agents looked "missing". Nothing here invents a value: an agent that
 * could not answer shows its reason and its own "missing" list.
 * ------------------------------------------------------------------------- */

type Bias = "BULLISH" | "BEARISH" | "NEUTRAL";

function biasTone(bias: Bias): "bull" | "bear" | "neutral" {
  return bias === "BULLISH" ? "bull" : bias === "BEARISH" ? "bear" : "neutral";
}

function Bullets({ items, empty, max = 8 }: { items: string[]; empty: string; max?: number }) {
  const shown = (items ?? []).filter(Boolean).slice(0, max);
  if (!shown.length) {
    return <p className="text-[13px] leading-relaxed text-[#71717a]">{empty}</p>;
  }
  return (
    <ul className="space-y-1.5">
      {shown.map((item) => (
        <li key={item} className="flex gap-2 text-[13px] leading-relaxed text-[#b3bbaf]">
          <span className="mt-[7px] h-1 w-1 shrink-0 rounded-full bg-[#5C6055]" />
          <span>{tidy(item)}</span>
        </li>
      ))}
    </ul>
  );
}

function KeyValue({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="rounded-lg bg-[#fafafa]/[0.03] px-2.5 py-2">
      <p className="d3-label text-[12px]">{label}</p>
      <p className="mt-1 font-mono text-[13px] text-[#fafafa]">{value || "—"}</p>
    </div>
  );
}

function Notes({ title, items }: { title: string; items: string[] }) {
  const shown = (items ?? []).filter(Boolean);
  if (!shown.length) return null;
  return (
    <details className="mt-2 rounded-lg border border-[#eec163]/15 bg-[#eec163]/[0.04] px-2.5 py-1.5">
      <summary className="cursor-pointer font-mono text-[11px] tracking-[0.08em] text-[#eec163] uppercase">
        {title} · {shown.length}
      </summary>
      <ul className="mt-1 space-y-1">
        {shown.map((item) => (
          <li key={item} className="text-[12px] leading-relaxed text-[#8d8a6f]">
            · {tidy(item)}
          </li>
        ))}
      </ul>
    </details>
  );
}

function SectionHead({ icon, label, agent }: { icon: ReactNode; label: string; agent: SixAgentOutcome["technical"]["agent"] }) {
  const ok = agent.status === "ok";
  return (
    <SectionTitle
      right={
        <div className="flex items-center gap-1.5">
          <Badge tone={ok ? (biasTone(agent.direction as Bias) as never) : "bear"}>
            {ok ? (agent.direction === "NEUTRAL" ? "neutral" : agent.direction.toLowerCase()) : agent.status}
          </Badge>
          {agent.confidence > 0 ? (
            <span className="font-mono text-[12px] text-[#71717a]">{Math.round(agent.confidence * 100)}%</span>
          ) : null}
        </div>
      }
    >
      <span className="inline-flex items-center gap-2">
        <span className="text-[#71717a]">{icon}</span>
        {label}
      </span>
    </SectionTitle>
  );
}

export function TechnicalAnalysis({ technical }: { technical: SixAgentOutcome["technical"] }) {
  const t = technical;
  return (
    <Panel>
      <SectionHead icon={<Activity className="h-3.5 w-3.5" />} label="Technical analysis" agent={t.agent} />
      {t.agent.status !== "ok" ? (
        <p className="mb-2 text-[13px] leading-relaxed text-[#f6465d]">
          {t.agent.error ?? "The technical agent could not run on this series."}
        </p>
      ) : null}

      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <KeyValue label="Bias" value={tidy(t.bias)} />
        <KeyValue label="HTF / LTF" value={`${tidy(t.higher_timeframe_bias)} / ${tidy(t.lower_timeframe_bias)}`} />
        <KeyValue label="Trend" value={tidy(t.trend)} />
        <KeyValue label="Momentum" value={tidy(t.momentum)} />
      </div>

      <div className="mt-2 grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div>
          <p className="d3-label mb-1.5 text-[12px]">Structure</p>
          <Bullets items={t.structure} empty="No structural read on this series." max={4} />
        </div>
        <div>
          <p className="d3-label mb-1.5 text-[12px]">Key levels</p>
          <Bullets items={t.levels} empty="No level cluster on this series." max={5} />
        </div>
        <div>
          <p className="d3-label mb-1.5 text-[12px]">Indicators</p>
          <Bullets items={t.indicators} empty="No indicator read." max={6} />
        </div>
        <div>
          <p className="d3-label mb-1.5 text-[12px]">Price action</p>
          <Bullets items={t.price_action} empty="No price-action pattern." max={4} />
        </div>
        {t.ict.length || t.smc.length ? (
          <div>
            <p className="d3-label mb-1.5 text-[12px]">ICT / SMC</p>
            <Bullets items={[...t.ict, ...t.smc]} empty="" max={5} />
          </div>
        ) : null}
        {t.liquidity.length ? (
          <div>
            <p className="d3-label mb-1.5 text-[12px]">Liquidity</p>
            <Bullets items={t.liquidity} empty="" max={3} />
          </div>
        ) : null}
      </div>

      {t.conflicts.length ? (
        <p className="mt-2 rounded-md border border-[#eec163]/20 bg-[#eec163]/[0.05] px-2.5 py-1.5 text-[12px] leading-relaxed text-[#d8bd86]">
          {tidy(t.conflicts[0])}
        </p>
      ) : null}

      <Notes title="What the technical agent could not see" items={t.agent.missing} />
    </Panel>
  );
}

export function FundamentalAnalysis({ fundamental }: { fundamental: SixAgentOutcome["fundamental"] }) {
  const f = fundamental;
  return (
    <Panel>
      <SectionHead icon={<Wallet className="h-3.5 w-3.5" />} label="Fundamental analysis" agent={f.agent} />
      {f.agent.status !== "ok" ? (
        <p className="mb-2 text-[13px] leading-relaxed text-[#f6465d]">
          {f.agent.error ?? "The fundamental agent could not run."}
        </p>
      ) : null}

      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <KeyValue label="Bias" value={tidy(f.bias)} />
        <KeyValue label="Macro regime" value={tidy(f.macro_regime)} />
        <KeyValue label="Evidence" value={`${f.evidence.length} record${f.evidence.length === 1 ? "" : "s"}`} />
        <KeyValue label="Upcoming" value={`${f.upcoming.length} event${f.upcoming.length === 1 ? "" : "s"}`} />
      </div>

      <div className="mt-2 grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div>
          <p className="d3-label mb-1.5 text-[12px]">Drivers</p>
          <Bullets items={f.drivers} empty="No macro drivers on the tape." max={4} />
        </div>
        <div>
          <p className="d3-label mb-1.5 text-[12px]">Released data</p>
          <Bullets items={f.evidence} empty="No released high-impact event for this asset." max={6} />
        </div>
        {f.expectations.length ? (
          <div>
            <p className="d3-label mb-1.5 text-[12px]">Expectations</p>
            <Bullets items={f.expectations} empty="" max={4} />
          </div>
        ) : null}
        {f.risks.length ? (
          <div>
            <p className="d3-label mb-1.5 text-[12px]">Risks</p>
            <Bullets items={f.risks} empty="" max={4} />
          </div>
        ) : null}
      </div>

      <Notes title="What the fundamental agent could not see" items={f.agent.missing} />
    </Panel>
  );
}

export function SentimentAnalysis({ sentiment }: { sentiment: SixAgentOutcome["sentiment"] }) {
  const s = sentiment;
  return (
    <Panel>
      <SectionHead icon={<Scale className="h-3.5 w-3.5" />} label="Sentiment analysis" agent={s.agent} />
      {s.agent.status !== "ok" ? (
        <p className="mb-2 text-[13px] leading-relaxed text-[#f6465d]">
          {s.agent.error ?? "The sentiment agent could not run."}
        </p>
      ) : null}

      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <KeyValue label="Bias" value={tidy(s.bias)} />
        <KeyValue label="Overall" value={tidy(s.overall)} />
        <KeyValue label="Institutional" value={tidy(s.institutional)} />
        <KeyValue label="Retail" value={tidy(s.retail)} />
      </div>

      <div className="mt-2 grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div>
          <p className="d3-label mb-1.5 text-[12px]">Positioning</p>
          <Bullets items={s.positioning} empty="No derivatives positioning feed on this desk." max={4} />
        </div>
        <div>
          <p className="d3-label mb-1.5 text-[12px]">Evidence</p>
          <Bullets items={s.evidence} empty="No sentiment reading available." max={6} />
        </div>
        {s.crowded.length ? (
          <div>
            <p className="d3-label mb-1.5 text-[12px]">Crowded</p>
            <Bullets items={s.crowded} empty="" max={3} />
          </div>
        ) : null}
        {s.flows.length ? (
          <div>
            <p className="d3-label mb-1.5 text-[12px]">Flows</p>
            <Bullets items={s.flows} empty="" max={3} />
          </div>
        ) : null}
      </div>

      <Notes title="What the sentiment agent could not see" items={s.agent.missing} />
    </Panel>
  );
}

/** All three analyst sections, in the order the desk runs them. */
export function AnalystSections({ data }: { data: SixAgentOutcome }) {
  return (
    <div className={cn("space-y-3")}>
      <TechnicalAnalysis technical={data.technical} />
      <FundamentalAnalysis fundamental={data.fundamental} />
      <SentimentAnalysis sentiment={data.sentiment} />
    </div>
  );
}
