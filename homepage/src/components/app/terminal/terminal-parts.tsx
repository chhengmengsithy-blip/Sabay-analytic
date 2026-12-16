"use client";

/**
 * SABAY ANALYTICS — terminal furniture.
 *
 * Dense, dark, thin-lined: the pieces of a professional trading terminal that
 * are not the chart or the reasoning panel — nav rail, watchlist, economic
 * strip, bottom status bar.
 */

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  BellRing,
  Brain,
  Crosshair,
  FlaskConical,
  Grid2X2,
  LayoutDashboard,
  MessageSquare,
  Newspaper,
  Radar,
  ScanLine,
  Settings,
} from "lucide-react";
import { cn } from "@/lib/utils";
import type { LiveQuote } from "@/lib/market";
import { fmtChange, fmtPrice } from "@/lib/market";
import type { EconEvent } from "@/lib/analysis-types";

/* ── far-left rail ─────────────────────────────────────────────────────── */

const RAIL = [
  { href: "/dashboard", label: "Overview", icon: LayoutDashboard },
  { href: "/workspace", label: "Workspace", icon: Crosshair },
  { href: "/chart-analyzer", label: "Analyzer", icon: ScanLine },
  { href: "/signals", label: "Signals", icon: Radar },
  { href: "/news", label: "News", icon: Newspaper },
];

const RAIL_2 = [
  { href: "/alerts", label: "Alerts", icon: BellRing },
  { href: "/backtest", label: "Backtest", icon: FlaskConical },
  { href: "/settings", label: "Settings", icon: Settings },
];

export function SabayRail() {
  const pathname = usePathname();
  return (
    <nav className="flex w-[62px] shrink-0 flex-col items-center gap-1 border-r border-white/[0.06] bg-[#101013] py-3">
      <Link
        href="/dashboard"
        aria-label="SABAY Analytics"
        className="mb-2 grid h-9 w-9 place-items-center rounded-[10px] bg-gradient-to-br from-[#e3af35] to-[#c2820a] text-[14px] font-extrabold tracking-tight text-[#09090b]"
      >
        S
      </Link>
      {RAIL.map((item) => {
        const on = pathname === item.href;
        const Icon = item.icon;
        return (
          <Link
            key={item.href}
            href={item.href}
            title={item.label}
            aria-label={item.label}
            className={cn(
              "relative grid h-9 w-9 place-items-center rounded-lg transition-colors",
              on ? "bg-white/[0.08] text-[#f2f6fb]" : "text-[#6f7f92] hover:bg-white/[0.04] hover:text-[#c2cfdd]",
            )}
          >
            {on ? <span className="absolute -left-[10px] h-4 w-[2px] rounded-full bg-[#e3af35]" /> : null}
            <Icon className="h-[16px] w-[16px]" />
          </Link>
        );
      })}
      <div className="my-1.5 h-px w-6 bg-white/[0.08]" />
      {RAIL_2.map((item) => {
        const on = pathname === item.href;
        const Icon = item.icon;
        return (
          <Link
            key={item.href}
            href={item.href}
            title={item.label}
            aria-label={item.label}
            className={cn(
              "grid h-9 w-9 place-items-center rounded-lg transition-colors",
              on ? "bg-white/[0.08] text-[#f2f6fb]" : "text-[#a1a1aa] hover:bg-white/[0.04] hover:text-[#c2cfdd]",
            )}
          >
            <Icon className="h-[16px] w-[16px]" />
          </Link>
        );
      })}
      <div className="mt-auto flex flex-col items-center gap-2">
        <span className="grid h-7 w-7 place-items-center rounded-full border border-[#e3af35]/30 bg-[#e3af35]/10 font-mono text-[11px] text-[#ffe066]">
          RT
        </span>
      </div>
    </nav>
  );
}

/* ── watchlist ─────────────────────────────────────────────────────────── */

export function Watchlist({
  ordered,
  quotes,
  selected,
  onSelect,
  live,
}: {
  ordered: { id: string; label: string; digits: number; session: string }[];
  quotes: Record<string, LiveQuote>;
  selected: string;
  onSelect: (id: string) => void;
  live: boolean;
}) {
  return (
    <aside className="hidden w-[236px] shrink-0 flex-col border-r border-white/[0.06] bg-[#080B12] xl:flex">
      <div className="flex items-center justify-between border-b border-white/[0.06] px-3 py-2.5">
        <span className="font-mono text-[11px] tracking-[0.18em] text-[#78889c] uppercase">Watchlist</span>
        <span className="flex items-center gap-1 font-mono text-[12px] tracking-[0.1em] uppercase">
          <span className={cn("h-1 w-1 rounded-full", live ? "bg-[#0ecb81]" : "bg-[#ff9f43]")} />
          <span className={live ? "text-[#0ecb81]" : "text-[#ff9f43]"}>{live ? "live" : "offline"}</span>
        </span>
      </div>

      <div className="flex-1 overflow-y-auto">
        {ordered.map((s) => {
          const q = quotes[s.id];
          const on = s.id === selected;
          const up = (q?.change_pct ?? 0) >= 0;
          return (
            <button
              key={s.id}
              type="button"
              onClick={() => onSelect(s.id)}
              className={cn(
                "flex w-full items-center justify-between gap-2 border-b border-white/[0.035] px-3 py-2 text-left transition-colors",
                on ? "bg-white/[0.055]" : "hover:bg-white/[0.03]",
              )}
            >
              <span className="min-w-0">
                <span className="flex items-center gap-1.5">
                  {on ? <span className="h-3 w-[2px] rounded-full bg-[#e3af35]" /> : <span className="h-3 w-[2px]" />}
                  <span className={cn("font-mono text-[12px] tracking-[0.02em]", on ? "text-[#f2f6fb]" : "text-[#c2cfdd]")}>
                    {s.id}
                  </span>
                </span>
                <span className="ml-[14px] block font-mono text-[11px] tracking-[0.1em] text-[#a1a1aa] uppercase">
                  {s.label} · {s.session}
                </span>
              </span>
              <span className="shrink-0 text-right">
                <span className="block font-mono text-[12px] tabular-nums text-[#e6edf6]">
                  {q ? fmtPrice(q.price, s.digits) : "—"}
                </span>
                <span className={cn("block font-mono text-[11px] tabular-nums", up ? "text-[#0ecb81]" : "text-[#f6465d]")}>
                  {q ? `${up ? "▲" : "▼"} ${Math.abs(q.change_pct).toFixed(2)}%` : "· offline"}
                </span>
              </span>
            </button>
          );
        })}
      </div>

      <div className="border-t border-white/[0.06] px-3 py-2.5">
        <p className="font-mono text-[11px] leading-relaxed tracking-[0.06em] text-[#8b9aac]">
          Prices from the live feed. A dash means the feed has not answered — never a made-up number.
        </p>
      </div>
    </aside>
  );
}

/* ── economic strip ────────────────────────────────────────────────────── */

function until(ts: number, now: number) {
  const diff = ts - now;
  if (diff < 0) return "out";
  const mins = Math.round(diff / 60000);
  if (mins < 60) return `${mins}m`;
  const hrs = Math.round(mins / 60);
  if (hrs < 48) return `${hrs}h`;
  return `${Math.round(hrs / 24)}d`;
}

export function EconStrip({
  upcoming,
  now,
  available,
}: {
  upcoming: EconEvent[];
  now: number;
  available: boolean;
}) {
  return (
    <div className="flex items-center gap-2 overflow-x-auto border-b border-white/[0.06] bg-[#0A0E15] px-3 py-1.5">
      <span className="shrink-0 font-mono text-[11px] tracking-[0.16em] text-[#78889c] uppercase">High impact</span>
      {!available ? (
        <span className="font-mono text-[11px] text-[#ff9f43]">calendar unavailable — markers hidden, not guessed</span>
      ) : upcoming.length === 0 ? (
        <span className="font-mono text-[11px] text-[#a1a1aa]">no high-impact release in the next window</span>
      ) : (
        upcoming.slice(0, 5).map((e) => (
          <span
            key={e.id}
            className="flex shrink-0 items-center gap-1.5 rounded-md border border-[#f6465d]/25 bg-[#f6465d]/[0.07] px-1.5 py-[3px]"
            title={`${e.title} · ${e.country} · forecast ${e.forecast || "—"} · previous ${e.previous || "—"}`}
          >
            <span className="h-1 w-1 rounded-full bg-[#f6465d]" />
            <span className="font-mono text-[11px] tracking-[0.06em] text-[#ff9aa2]">{e.country}</span>
            <span className="font-mono text-[11px] text-[#e6edf6]">{e.short}</span>
            <span className="font-mono text-[11px] text-[#8b9aac]">{until(e.ts, now)}</span>
          </span>
        ))
      )}
    </div>
  );
}

/* ── bottom status bar ─────────────────────────────────────────────────── */

export function StatusBar({
  provider,
  symbol,
  timeframe,
  bars,
  live,
  updatedAt,
  decision,
}: {
  provider: string;
  symbol: string;
  timeframe: string;
  bars: number;
  live: boolean;
  updatedAt: number;
  decision: string;
}) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-white/[0.06] bg-[#101013] px-3 py-1.5 font-mono text-[11px] tracking-[0.08em] text-[#6f7f92] uppercase">
      <span className="flex items-center gap-1.5">
        <span className={cn("h-1 w-1 rounded-full", live ? "bg-[#0ecb81]" : "bg-[#ff9f43]")} />
        {live ? "feed live" : "feed offline"}
      </span>
      <span>{symbol}</span>
      <span>{timeframe}</span>
      <span>{bars} bars</span>
      <span className="hidden sm:inline">{provider || "no provider"}</span>
      <span className="hidden md:inline">analysis {decision.toLowerCase()}</span>
      <span className="ml-auto">
        {updatedAt ? new Date(updatedAt).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "—"} · engine v1.0 · analysis, not advice
      </span>
    </div>
  );
}

/* ── small chrome bits ─────────────────────────────────────────────────── */

export function TopBar({
  quotes,
  order,
  onSelect,
  selected,
  live,
  onAnalyze,
  busy,
}: {
  quotes: Record<string, LiveQuote>;
  order: string[];
  onSelect: (id: string) => void;
  selected: string;
  live: boolean;
  onAnalyze: () => void;
  busy: boolean;
}) {
  return (
    <div className="flex items-center gap-2 border-b border-white/[0.06] bg-[#080B12] px-3 py-2">
      <span className="flex items-center gap-1.5">
        <span className="font-display text-[14px] font-extrabold tracking-[-0.02em] text-white">SABAY</span>
        <span className="font-mono text-[11px] tracking-[0.22em] text-[#6f7f92] uppercase">Analytics</span>
      </span>
      <span className="mx-1 h-4 w-px bg-white/[0.08]" />
      <div className="flex min-w-0 items-center gap-1 overflow-x-auto">
        {order.slice(0, 5).map((id) => {
          const q = quotes[id];
          const on = id === selected;
          const up = (q?.change_pct ?? 0) >= 0;
          return (
            <button
              key={id}
              type="button"
              onClick={() => onSelect(id)}
              className={cn(
                "flex shrink-0 items-center gap-1.5 rounded-md border px-1.5 py-[3px] font-mono text-[11px] transition-colors",
                on
                  ? "border-[#e3af35]/40 bg-[#e3af35]/10 text-[#f2f6fb]"
                  : "border-transparent text-[#8b9aac] hover:bg-white/[0.04]",
              )}
            >
              {id}
              <span className={up ? "text-[#0ecb81]" : "text-[#f6465d]"}>
                {q ? `${up ? "▲" : "▼"}${Math.abs(q.change_pct).toFixed(2)}` : "—"}
              </span>
            </button>
          );
        })}
      </div>
      <div className="ml-auto flex items-center gap-2">
        <span className="hidden items-center gap-1.5 font-mono text-[12px] tracking-[0.12em] uppercase sm:flex">
          <span className={cn("h-1 w-1 rounded-full", live ? "bg-[#0ecb81]" : "bg-[#ff9f43]")} />
          <span className={live ? "text-[#0ecb81]" : "text-[#ff9f43]"}>{live ? "live feed" : "local tape"}</span>
        </span>
        <button
          type="button"
          onClick={onAnalyze}
          disabled={busy}
          className="flex items-center gap-1.5 rounded-md bg-gradient-to-b from-[#f6e6c8] to-[#c2820a] px-2.5 py-1 text-[12px] font-semibold text-[#1a1d23] disabled:opacity-60"
        >
          <Brain className="h-3 w-3" />
          {busy ? "Analyzing" : "Analyze"}
        </button>
        <span className="grid h-6 w-6 place-items-center rounded-full border border-white/10 bg-white/[0.04] font-mono text-[11px] text-[#c2cfdd]">
          RT
        </span>
      </div>
    </div>
  );
}

export function EconBadge({ label, value, tone }: { label: string; value: string; tone?: "up" | "down" | "flat" }) {
  return (
    <div className="rounded-md border border-white/[0.07] bg-[#0C1018] px-2 py-1.5">
      <p className="font-mono text-[11px] tracking-[0.14em] text-[#a1a1aa] uppercase">{label}</p>
      <p
        className={cn(
          "mt-0.5 font-mono text-[12px] tabular-nums",
          tone === "up" ? "text-[#0ecb81]" : tone === "down" ? "text-[#f6465d]" : "text-[#e6edf6]",
        )}
      >
        {value}
      </p>
    </div>
  );
}

export { Grid2X2 };
