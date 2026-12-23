"use client";

import { useCallback, useEffect, useState } from "react";
import { History } from "lucide-react";
import { cn } from "@/lib/utils";
import { fmtPrice } from "@/lib/market";

type Read = {
  id: string;
  symbol: string;
  timeframe: string;
  decision: string;
  priced: boolean;
  entry: number | null;
  stop: number | null;
  tp1: number | null;
  tp2: number | null;
  tp3?: number | null;
  tp4?: number | null;
  tp5?: number | null;
  confidence: number | null;
  reasons: string[];
  missing_agents: string[];
  data_status: string | null;
  source: string;
  created_at: number;
};

type Summary = {
  total: number;
  by_decision: Record<string, number>;
  priced: number;
  no_setup: number;
  share_no_setup: number | null;
};

const DECISION_TONE: Record<string, string> = {
  BUY: "text-[#0ecb81] border-[#0ecb81]/35",
  SELL: "border-[#f6465d]/35 text-[#f6465d]",
  BUY_LIMIT: "text-[#0ecb81] border-[#0ecb81]/25",
  SELL_LIMIT: "border-[#f6465d]/25 text-[#f6465d]",
  NO_SETUP: "border-[#f2f5f9]/15 text-[#8d99a6]",
};

const SOURCE_LABEL: Record<string, string> = {
  api: "terminal",
  chart_analyzer_image: "screenshot",
  chart_analyzer_live: "analyzer · live",
};

function when(ms: number): string {
  const minutes = Math.max(0, Math.round((Date.now() - ms) / 60_000));
  if (minutes < 1) return "now";
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.round(hours / 24)}d ago`;
}

/**
 * What the six agents have decided recently.
 *
 * Every analysis is stored, refusals included: "we said wait" is the part of the
 * record a trader checks after a move. Priced rows keep their levels; a refusal
 * never carries any, so the two can never be confused here.
 */
export function DecisionHistory({ symbol, digits = 2, refreshKey = 0 }: { symbol?: string; digits?: number; refreshKey?: number }) {
  const [reads, setReads] = useState<Read[]>([]);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const query = new URLSearchParams({ limit: "20" });
      if (symbol) query.set("symbol", symbol);
      const response = await fetch(`/api/desk/agents/history?${query.toString()}`, { cache: "no-store" });
      const body = await response.json();
      if (!body?.ok) throw new Error(body?.error?.message ?? "history unavailable");
      setReads((body.data.reads ?? []) as Read[]);
      setSummary((body.data.summary ?? null) as Summary | null);
      setError(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "history unavailable");
    } finally {
      setLoading(false);
    }
  }, [symbol]);

  useEffect(() => {
    void load();
  }, [load, refreshKey]);

  if (loading && !reads.length) {
    return <p className="px-3 py-2 font-mono text-[12px] text-[#8d99a6]">Loading decisions…</p>;
  }
  if (error) {
    return <p className="px-3 py-2 font-mono text-[12px] text-[#f6465d]">{error}</p>;
  }
  if (!reads.length) {
    return (
      <div className="px-3 py-2">
        <p className="font-mono text-[12px] text-[#8d99a6]">No decisions recorded yet.</p>
        <p className="mt-1 font-mono text-[11px] leading-relaxed text-[#5C6055]">
          Every six-agent run is stored here, refusals included, so the record answers &ldquo;what did the desk say before
          this move?&rdquo;.
        </p>
      </div>
    );
  }

  return (
    <div>
      <div className="flex flex-wrap items-center gap-1.5 border-b border-[#f2f5f9]/[0.10] px-3 py-1.5">
        <History className="h-3 w-3 text-[#8d99a6]" />
        <span className="font-mono text-[11px] tracking-[0.12em] text-[#8d99a6] uppercase">Decision history</span>
        {summary ? (
          <span className="ml-auto font-mono text-[11px] text-[#8d99a6]">
            {summary.total} read{summary.total === 1 ? "" : "s"} · {summary.priced} priced ·{" "}
            {summary.share_no_setup === null ? "—" : `${Math.round(summary.share_no_setup * 100)}% no setup`}
          </span>
        ) : null}
        <button
          type="button"
          onClick={() => void load()}
          className="inline-flex min-h-6 items-center rounded border border-[#f2f5f9]/[0.14] px-2 py-[1px] font-mono text-[11px] text-[#ffd75e] hover:bg-[#f2f5f9]/[0.05]"
        >
          Refresh
        </button>
      </div>

      <ul>
        {reads.map((row) => (
          <li key={row.id} className="border-b border-[#f2f5f9]/[0.06] px-3 py-1.5 last:border-b-0">
            <div className="flex flex-wrap items-center gap-1.5">
              <span
                className={cn(
                  "rounded border px-1 font-mono text-[12px] tracking-[0.08em] uppercase",
                  DECISION_TONE[row.decision] ?? "border-[#f2f5f9]/15 text-[#8d99a6]",
                )}
              >
                {row.decision.replace("_", " ")}
              </span>
              <span className="font-mono text-[12px] text-[#d5dbd1]">{row.symbol}</span>
              <span className="font-mono text-[11px] text-[#8d99a6]">{row.timeframe}</span>
              <span className="font-mono text-[11px] text-[#5C6055]">
                {SOURCE_LABEL[row.source] ?? row.source}
              </span>
              <span className="ml-auto font-mono text-[11px] text-[#5C6055]">{when(row.created_at)}</span>
            </div>
            {row.priced && row.entry !== null ? (
              <p className="mt-0.5 font-mono text-[11px] text-[#c2c9d2]">
                entry {fmtPrice(row.entry, digits)} · SL {row.stop === null ? "—" : fmtPrice(row.stop, digits)} · TP1{" "}
                {row.tp1 === null ? "—" : fmtPrice(row.tp1, digits)} · TP2{" "}
                {row.tp2 === null ? "—" : fmtPrice(row.tp2, digits)}
                {row.tp3 != null ? ` · TP3 ${fmtPrice(row.tp3, digits)}` : ""}
                {row.tp4 != null ? ` · TP4 ${fmtPrice(row.tp4, digits)}` : ""}
                {row.tp5 != null ? ` · TP5 ${fmtPrice(row.tp5, digits)}` : ""}
                {row.confidence !== null ? ` · ${Math.round(row.confidence * 100)}%` : ""}
              </p>
            ) : (
              <p className="mt-0.5 line-clamp-2 font-mono text-[11px] leading-snug text-[#8d99a6]">
                no prices published{row.reasons[0] ? ` · ${row.reasons[0]}` : ""}
              </p>
            )}
            {row.missing_agents.length ? (
              <p className="font-mono text-[11px] text-[#f5c542]">missing: {row.missing_agents.join(", ")}</p>
            ) : null}
          </li>
        ))}
      </ul>
    </div>
  );
}
