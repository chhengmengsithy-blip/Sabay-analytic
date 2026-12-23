"use client";

/**
 * Admin control room header: the desk at a glance, with the actions that matter
 * (refresh, export) and the four numbers staff check first. All values come from
 * `/admin/overview` — a loading overview shows dashes, never invented numbers.
 */

import { Activity, Download, RefreshCw, ShieldCheck, Sparkles, UserCheck, Users } from "lucide-react";

import type { AdminOverview } from "./meta";
import { cn } from "@/lib/utils";

function StatPill({
  icon: Icon,
  label,
  value,
  hint,
  tone = "var(--accent)",
  glow = false,
}: {
  icon: typeof Users;
  label: string;
  value: string;
  hint?: string;
  tone?: string;
  glow?: boolean;
}) {
  return (
    <div
      className={cn(
        "flex min-w-0 items-center gap-2.5 rounded-xl border border-[var(--d3-line)] bg-[var(--d3-surface-2)]/80 px-3 py-2.5 backdrop-blur-sm",
        glow && "border-[var(--accent)]/40",
      )}
      style={glow ? { boxShadow: "0 0 0 1px color-mix(in srgb, var(--accent) 18%, transparent)" } : undefined}
      title={hint}
    >
      <span
        className="grid h-8 w-8 shrink-0 place-items-center rounded-lg"
        style={{ color: tone, background: `color-mix(in srgb, ${tone} 12%, transparent)` }}
      >
        <Icon className="h-4 w-4" />
      </span>
      <span className="min-w-0">
        <span className="block truncate font-mono text-[10px] tracking-[0.12em] text-[var(--d3-text-3)] uppercase">
          {label}
        </span>
        <span className="block font-display text-[18px] leading-tight font-bold tabular-nums text-[var(--d3-text)]">
          {value}
        </span>
      </span>
    </div>
  );
}

export function AdminHero({
  data,
  loading,
  onRefresh,
  onExport,
}: {
  data: AdminOverview | null;
  loading: boolean;
  onRefresh: () => void;
  onExport: () => void;
}) {
  const pending = data?.pending_credit_requests ?? 0;
  const fmt = (value: number | undefined) => (data ? String(value ?? 0) : "—");

  return (
    <section className="relative overflow-hidden rounded-[var(--d3-r-lg)] border border-[var(--d3-line-2)] bg-[var(--d3-surface)] shadow-[var(--shadow-card)]">
      {/* ambient brand wash + faint grid; purely decorative and theme-token based */}
      <span
        aria-hidden
        className="pointer-events-none absolute inset-0"
        style={{
          background:
            "radial-gradient(70% 120% at 8% 0%, color-mix(in srgb, var(--accent) 14%, transparent), transparent 62%), radial-gradient(50% 100% at 96% 10%, color-mix(in srgb, var(--violet) 12%, transparent), transparent 65%)",
        }}
      />
      <span
        aria-hidden
        className="pointer-events-none absolute inset-0 opacity-60"
        style={{
          backgroundImage:
            "linear-gradient(to right, var(--d3-line) 1px, transparent 1px), linear-gradient(to bottom, var(--d3-line) 1px, transparent 1px)",
          backgroundSize: "44px 44px",
          maskImage: "radial-gradient(ellipse 70% 80% at 50% 0%, #000 10%, transparent 75%)",
          WebkitMaskImage: "radial-gradient(ellipse 70% 80% at 50% 0%, #000 10%, transparent 75%)",
        }}
      />

      <div className="relative px-5 pt-5 pb-5 sm:px-7 sm:pt-6 sm:pb-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-[var(--accent)]/35 bg-[var(--accent-soft)] px-2.5 py-1 font-mono text-[10px] tracking-[0.16em] text-[var(--accent)] uppercase">
              <ShieldCheck className="h-3 w-3" /> Staff workspace
            </span>
            <h1 className="mt-3 font-display text-[26px] leading-[1.05] font-extrabold tracking-[-0.03em] text-[var(--d3-text)] sm:text-[31px]">
              Admin control room
            </h1>
            <p className="mt-2 max-w-[62ch] text-[13.5px] leading-relaxed text-[var(--d3-text-2)]">
              Traders, plan entitlements, AI credit requests, sign-in addresses and the audit trail — one live view of the desk.
            </p>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            <button
              type="button"
              onClick={onRefresh}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--d3-line-2)] bg-[var(--d3-surface-2)]/80 px-3 py-2 text-[13px] text-[var(--d3-text-2)] backdrop-blur-sm transition-colors hover:border-[var(--accent)]/50 hover:text-[var(--d3-text)]"
            >
              <RefreshCw className={cn("h-3.5 w-3.5", loading && "animate-spin")} />
              Refresh
            </button>
            <button
              type="button"
              onClick={onExport}
              className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--accent)]/45 bg-[var(--accent-soft)] px-3 py-2 text-[13px] font-medium text-[var(--accent)] backdrop-blur-sm transition-colors hover:border-[var(--accent)]/80"
            >
              <Download className="h-3.5 w-3.5" /> Export CSV
            </button>
          </div>
        </div>

        <div className="mt-5 grid gap-2.5 sm:grid-cols-2 xl:grid-cols-4">
          <StatPill
            icon={Users}
            label="Traders"
            value={fmt(data?.users)}
            hint={data ? `${data.new_traders_7d} joined in the last 7 days` : "loading"}
            tone="var(--accent)"
          />
          <StatPill
            icon={Activity}
            label="Active today"
            value={fmt(data?.active_today)}
            hint={data ? `${data.signals_today} signals read today` : "loading"}
            tone="var(--bull)"
          />
          <StatPill
            icon={Sparkles}
            label="AI credit requests"
            value={data ? `${pending} pending` : "—"}
            hint={data ? `${data.credit_requests_today} asked today · ${data.credits_granted_today} credits granted` : "loading"}
            tone={pending > 0 ? "var(--accent)" : "var(--d3-text-2)"}
            glow={pending > 0}
          />
          <StatPill
            icon={pending > 0 ? UserCheck : ShieldCheck}
            label="Staff accounts"
            value={fmt(data?.staff)}
            hint={data ? `${data.paid_subscriptions} paid orders · $${data.revenue_total.toLocaleString("en-US")} revenue` : "loading"}
            tone="var(--violet)"
          />
        </div>
      </div>
    </section>
  );
}
