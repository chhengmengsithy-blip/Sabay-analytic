"use client";

/**
 * The admin pulse: three hero cards and four KPI tiles above the trader book.
 *
 * Everything here is drawn from `/admin/overview` — no placeholder curves. The
 * two 14-day strips are real daily buckets (new traders, desk usage), so a
 * quiet week reads as a quiet week instead of a friendly-looking fake.
 */

import type { ComponentType } from "react";
import {
  Activity,
  CalendarClock,
  CircleDollarSign,
  ShieldCheck,
  Sparkles,
  TrendingDown,
  TrendingUp,
  UserPlus,
  Users,
  Wallet,
} from "lucide-react";

import { Panel } from "@/components/app/ui";
import { Meter } from "@/components/app/ui";
import { cn } from "@/lib/utils";

import { daysLeft, longDay, planMeta, PLANS, shortDay, type AdminOverview } from "./meta";

/* ── atoms ──────────────────────────────────────────────────────────── */

function CardHead({
  icon: Icon,
  label,
  tone = "var(--accent)",
  right,
}: {
  icon: ComponentType<{ className?: string; style?: React.CSSProperties }>;
  label: string;
  tone?: string;
  right?: React.ReactNode;
}) {
  return (
    <div className="flex items-center justify-between gap-3">
      <p className="d3-label text-[11px] tracking-[0.18em]">{label}</p>
      <div className="flex items-center gap-2">
        {right}
        <span
          className="grid h-7 w-7 shrink-0 place-items-center rounded-[var(--d3-r-sm)] border border-[var(--d3-line)]"
          style={{ background: `color-mix(in srgb, ${tone} 12%, transparent)`, color: tone }}
        >
          <Icon className="h-3.5 w-3.5" />
        </span>
      </div>
    </div>
  );
}

function DeltaChip({ delta }: { delta: number }) {
  if (delta === 0) {
    return (
      <span className="inline-flex items-center rounded-full border border-[var(--d3-line-2)] px-1.5 py-[2px] font-mono text-[10.5px] text-[var(--d3-text-3)]">
        flat vs prior week
      </span>
    );
  }
  const up = delta > 0;
  const Icon = up ? TrendingUp : TrendingDown;
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full border px-1.5 py-[2px] font-mono text-[10.5px] tabular-nums",
        up
          ? "border-[var(--bull)]/35 bg-[var(--bull-soft)] text-[var(--bull)]"
          : "border-[var(--bear)]/35 bg-[var(--bear-soft)] text-[var(--bear)]",
      )}
    >
      <Icon className="h-3 w-3" />
      {up ? "+" : ""}
      {delta} vs prior week
    </span>
  );
}

/**
 * Fourteen bars, one per day, scaled to the busiest day. Older days sit at 28%
 * strength so the recent week reads forward; a zero day is a hairline, never a
 * missing column (the axis stays honest about quiet days).
 */
export function MiniBars({
  points,
  tone = "var(--accent)",
  height = 54,
  highlightFrom,
}: {
  points: Array<{ label: string; value: number; sub?: string }>;
  tone?: string;
  height?: number;
  highlightFrom?: number;
}) {
  const max = Math.max(1, ...points.map((point) => point.value));
  return (
    <div>
      <div className="flex items-end gap-[3px]" style={{ height }}>
        {points.map((point, index) => {
          const pct = point.value === 0 ? 0 : Math.max(8, Math.round((point.value / max) * 100));
          const dim = highlightFrom !== undefined && index < highlightFrom;
          return (
            <div
              key={`${point.label}-${index}`}
              title={point.sub ? `${point.sub} · ${point.value}` : `${point.label} · ${point.value}`}
              className="group flex h-full flex-1 items-end"
            >
              <div
                className="w-full rounded-[2px] transition-[filter] duration-200 group-hover:brightness-125"
                style={{
                  height: pct === 0 ? 2 : `${pct}%`,
                  background:
                    pct === 0
                      ? "var(--d3-line-2)"
                      : dim
                        ? `color-mix(in srgb, ${tone} 30%, transparent)`
                        : `linear-gradient(180deg, ${tone}, color-mix(in srgb, ${tone} 52%, transparent))`,
                }}
              />
            </div>
          );
        })}
      </div>
      <div className="mt-1.5 flex items-center justify-between font-mono text-[10px] tracking-[0.08em] text-[var(--d3-text-3)] uppercase">
        <span>{shortDay(points[0]?.label ?? "")}</span>
        <span>today</span>
      </div>
    </div>
  );
}

/** Stacked plan-mix bar with a counted legend. */
export function PlanMix({ byPlan, total }: { byPlan: Record<string, number>; total: number }) {
  const denominator = Math.max(1, total);
  return (
    <div>
      <div className="flex h-2 w-full overflow-hidden rounded-full bg-[var(--d3-surface-2)] ring-1 ring-[var(--d3-line)]">
        {PLANS.map((id) => {
          const count = byPlan[id] ?? 0;
          if (!count) return null;
          return (
            <span
              key={id}
              title={`${planMeta(id).label} · ${count}`}
              className="h-full first:rounded-l-full last:rounded-r-full"
              style={{ width: `${(count / denominator) * 100}%`, background: planMeta(id).color }}
            />
          );
        })}
      </div>
      <ul className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1.5">
        {PLANS.map((id) => {
          const count = byPlan[id] ?? 0;
          const pct = total ? Math.round((count / total) * 100) : 0;
          return (
            <li key={id} className="flex items-center gap-1.5 text-[12.5px]">
              <span aria-hidden className="h-1.5 w-1.5 shrink-0 rounded-full" style={{ background: planMeta(id).color }} />
              <span className="text-[var(--d3-text-2)]">{planMeta(id).label}</span>
              <span className="ml-auto font-mono text-[12px] tabular-nums text-[var(--d3-text)]">
                {count}
                <span className="text-[var(--d3-text-3)]"> · {pct}%</span>
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function KpiTile({
  icon: Icon,
  label,
  value,
  hint,
  tone = "var(--accent)",
  children,
}: {
  icon: ComponentType<{ className?: string; style?: React.CSSProperties }>;
  label: string;
  value: React.ReactNode;
  hint: string;
  tone?: string;
  children?: React.ReactNode;
}) {
  return (
    <div className="d3-card-quiet group relative flex min-h-[7.75rem] flex-col overflow-hidden p-4">
      <span
        aria-hidden
        className="pointer-events-none absolute inset-x-4 top-0 h-px opacity-0 transition-opacity duration-300 group-hover:opacity-100"
        style={{ background: `linear-gradient(90deg, transparent, ${tone}, transparent)` }}
      />
      <div className="flex items-center justify-between gap-2">
        <p className="d3-label text-[11px] tracking-[0.16em]">{label}</p>
        <Icon className="h-3.5 w-3.5" style={{ color: tone } as React.CSSProperties} />
      </div>
      <p className="d3-num mt-2 text-[1.6rem] leading-none" style={{ color: tone }}>
        {value}
      </p>
      <p className="mt-auto pt-2 text-[12.5px] leading-snug text-[var(--d3-text-3)]">{hint}</p>
      {children}
    </div>
  );
}

/* ── band ───────────────────────────────────────────────────────────── */

export function PulseBand({ data }: { data: AdminOverview }) {
  const signups = data.signups_14d ?? [];
  const activity = data.activity_14d ?? [];
  const thisWeek = signups.slice(7).reduce((sum, point) => sum + point.count, 0);
  const priorWeek = signups.slice(0, 7).reduce((sum, point) => sum + point.count, 0);
  const paidTraders = (data.by_plan.pro ?? 0) + (data.by_plan.premium ?? 0);
  const activePct = data.users ? Math.round((data.active_today / data.users) * 100) : 0;
  const paidPct = data.users ? Math.round((paidTraders / data.users) * 100) : 0;
  const peak = activity.reduce(
    (best, day) => (day.signals > best.signals ? day : best),
    { day: "", signals: 0, analyzer: 0, credits: 0, active: 0 },
  );
  const signupPoints = signups.map((point, index) => ({
    label: point.day,
    value: point.count,
    sub: `${longDay(point.day)}${index === signups.length - 1 ? " · today" : ""}`,
  }));
  const activityPoints = activity.map((day, index) => ({
    label: day.day,
    value: day.signals,
    sub: `${longDay(day.day)}${index === activity.length - 1 ? " · today" : ""} · ${day.active} active`,
  }));
  const revenueByPlan = Object.entries(data.revenue_by_plan ?? {}).filter(([, amount]) => amount > 0);
  const revenueMax = Math.max(1, ...revenueByPlan.map(([, amount]) => amount));
  const averageOrder = data.paid_subscriptions ? data.revenue_total / data.paid_subscriptions : 0;
  const analyzerToday = activity[activity.length - 1]?.analyzer ?? 0;
  const nextExpiry = (data.expiring ?? [])[0];
  const nextDays = nextExpiry ? daysLeft(nextExpiry.plan_expires_at) : null;

  return (
    <div className="space-y-3">
      <div className="grid gap-3 lg:grid-cols-12">
        {/* ── traders + plan mix ── */}
        <Panel className="flex flex-col lg:col-span-4">
          <CardHead icon={Users} label="Traders" />
          <div className="mt-3 flex items-end gap-2.5">
            <p className="d3-num text-[2.1rem] leading-none">{data.users}</p>
            <span className="mb-1 inline-flex items-center gap-1 rounded-full border border-[var(--bull)]/35 bg-[var(--bull-soft)] px-1.5 py-[2px] font-mono text-[10.5px] text-[var(--bull)]">
              <TrendingUp className="h-3 w-3" /> +{data.new_traders_7d} · 7d
            </span>
          </div>
          <div className="mt-4">
            <div className="mb-1.5 flex items-center justify-between text-[12.5px]">
              <span className="text-[var(--d3-text-3)]">Active today</span>
              <span className="font-mono tabular-nums text-[var(--d3-text)]">
                {data.active_today}
                <span className="text-[var(--d3-text-3)]"> · {activePct}%</span>
              </span>
            </div>
            <Meter value={data.active_today} max={data.users} tone="jade" />
          </div>
          <div className="mt-auto border-t border-[var(--d3-line)] pt-4">
            <p className="d3-label mb-2.5 text-[10.5px]">Plan mix</p>
            <PlanMix byPlan={data.by_plan} total={data.users} />
          </div>
        </Panel>

        {/* ── signups strip ── */}
        <Panel className="flex flex-col lg:col-span-4">
          <CardHead icon={UserPlus} label="New traders · 14 days" tone="var(--bull)" />
          <div className="mt-3 flex flex-wrap items-end gap-2.5">
            <p className="d3-num text-[2.1rem] leading-none text-[var(--bull)]">{data.new_traders_7d}</p>
            <span className="mb-1 text-[12.5px] text-[var(--d3-text-3)]">this week</span>
            <span className="mb-1 ml-auto">
              <DeltaChip delta={thisWeek - priorWeek} />
            </span>
          </div>
          <div className="mt-5">
            <MiniBars points={signupPoints} tone="var(--bull)" highlightFrom={7} />
          </div>
          <p className="mt-auto flex flex-wrap items-center gap-x-4 gap-y-1 pt-3 text-[12px] text-[var(--d3-text-3)]">
            <span>
              prior 7 days <span className="font-mono tabular-nums text-[var(--d3-text-2)]">{priorWeek}</span>
            </span>
            <span>
              joined all time <span className="font-mono tabular-nums text-[var(--d3-text-2)]">{data.users}</span>
            </span>
          </p>
        </Panel>

        {/* ── usage strip ── */}
        <Panel className="flex flex-col lg:col-span-4">
          <CardHead icon={Activity} label="Desk activity · 14 days" tone="var(--info)" />
          <div className="mt-3 grid grid-cols-3 items-end gap-3">
            <div>
              <p className="d3-num text-[2.1rem] leading-none text-[var(--info)]">{data.signals_today}</p>
              <p className="mt-1 text-[12px] text-[var(--d3-text-3)]">signals today</p>
            </div>
            <div className="border-l border-[var(--d3-line)] pl-3">
              <p className="d3-num text-[1.4rem] leading-none text-[var(--d3-text-2)]">{data.cards_24h}</p>
              <p className="mt-1 text-[12px] text-[var(--d3-text-3)]">cards · 24h</p>
            </div>
            <div className="border-l border-[var(--d3-line)] pl-3">
              <p className="d3-num text-[1.4rem] leading-none text-[var(--d3-text-2)]">{analyzerToday}</p>
              <p className="mt-1 text-[12px] text-[var(--d3-text-3)]">analyzer today</p>
            </div>
          </div>
          <div className="mt-5">
            <MiniBars points={activityPoints} tone="var(--info)" highlightFrom={7} />
          </div>
          <p className="mt-auto flex flex-wrap items-center gap-x-4 gap-y-1 pt-3 text-[12px] text-[var(--d3-text-3)]">
            <span>
              peak <span className="font-mono tabular-nums text-[var(--d3-text-2)]">{peak.signals}</span> signals
              {peak.day ? ` · ${shortDay(peak.day)}` : ""}
            </span>
            <span>
              active today <span className="font-mono tabular-nums text-[var(--d3-text-2)]">{activity[activity.length - 1]?.active ?? 0}</span>
            </span>
          </p>
        </Panel>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
        <KpiTile
          icon={Wallet}
          label="Paid traders"
          value={paidTraders}
          hint={`${paidPct}% of the desk · ${data.by_plan.plus ?? 0} plus · ${data.by_plan.pro ?? 0} pro · ${data.by_plan.premium ?? 0} premium`}
          tone={paidTraders > 0 ? "var(--accent)" : "var(--d3-text-2)"}
        />
        <KpiTile
          icon={CircleDollarSign}
          label="Revenue"
          value={`$${data.revenue_total.toLocaleString("en-US", { maximumFractionDigits: 0 })}`}
          hint={
            data.paid_subscriptions
              ? `${data.paid_subscriptions} paid orders · avg $${averageOrder.toFixed(0)}`
              : "no paid orders recorded yet"
          }
          tone={data.revenue_total > 0 ? "var(--bull)" : "var(--d3-text-2)"}
        >
          {revenueByPlan.length > 0 ? (
            <div className="mt-2.5 space-y-1">
              {revenueByPlan.map(([plan, amount]) => (
                <div key={plan} className="flex items-center gap-2">
                  <span className="w-12 shrink-0 font-mono text-[10px] tracking-[0.08em] text-[var(--d3-text-3)] uppercase">
                    {plan}
                  </span>
                  <span className="h-1 flex-1 overflow-hidden rounded-full bg-[var(--d3-line)]">
                    <span
                      className="block h-full rounded-full"
                      style={{ width: `${(amount / revenueMax) * 100}%`, background: planMeta(plan).color }}
                    />
                  </span>
                  <span className="w-14 shrink-0 text-right font-mono text-[11px] tabular-nums text-[var(--d3-text-2)]">
                    ${amount.toLocaleString("en-US", { maximumFractionDigits: 0 })}
                  </span>
                </div>
              ))}
            </div>
          ) : null}
        </KpiTile>
        <KpiTile
          icon={CalendarClock}
          label="Expiring ≤ 7d"
          value={data.expiring_soon_7d}
          hint={
            nextExpiry
              ? `next: ${nextExpiry.name} · ${nextDays === null ? "—" : nextDays <= 0 ? "today" : `${nextDays}d left`}`
              : "nothing ends in the next seven days"
          }
          tone={data.expiring_soon_7d > 0 ? "var(--warn)" : "var(--d3-text-3)"}
        />
        <KpiTile
          icon={Sparkles}
          label="AI credit requests"
          value={data.pending_credit_requests ?? 0}
          hint={
            data.pending_credit_requests > 0
              ? `${data.credit_requests_today} asked today · ${data.credits_granted_today} credits granted`
              : `none waiting · ${data.credits_granted_today} credits granted today`
          }
          tone={data.pending_credit_requests > 0 ? "var(--accent)" : "var(--d3-text-2)"}
        />
        <KpiTile
          icon={ShieldCheck}
          label="Staff"
          value={data.staff}
          hint="accounts with console access"
          tone="var(--violet)"
        />
      </div>
    </div>
  );
}
