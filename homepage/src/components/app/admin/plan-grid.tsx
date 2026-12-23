"use client";

/**
 * The plan catalogue, from the same numbers the desk enforces (`plan_catalog()`
 * + `PLAN_LIMITS`), with live adoption from `by_plan`. Each card shows what a
 * trader on that plan actually gets and how much of the desk sits on it.
 */

import { Check } from "lucide-react";

import { cn } from "@/lib/utils";

import { planMeta, type AdminOverview } from "./meta";

function cap(value: number | undefined, capAt: number): string {
  if (value === undefined || value === null) return "—";
  return value >= capAt ? "∞" : String(value);
}

export function PlanGrid({ data }: { data: AdminOverview }) {
  const limits = data.limits ?? {};
  return (
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      {data.plans.map((plan) => {
        const meta = planMeta(plan.id);
        const count = data.by_plan[plan.id] ?? 0;
        const share = data.users ? Math.round((count / data.users) * 100) : 0;
        const fallback = limits[plan.id];
        const signalsPerDay = plan.signals_per_day ?? fallback?.signals_per_day;
        const analyzerPerDay = plan.analyzer_per_day ?? fallback?.analyzer_per_day;
        const price = plan.price;
        const yearly = plan.yearly ?? (price > 0 ? price * 10 : null);
        return (
          <article
            key={plan.id}
            className="group relative flex flex-col overflow-hidden rounded-[var(--d3-r)] border border-[var(--d3-line)] bg-[var(--d3-surface)] p-5 transition-colors hover:border-[var(--d3-line-2)]"
            style={{ borderTopWidth: 2, borderTopColor: meta.color }}
          >
            <div
              aria-hidden
              className="pointer-events-none absolute inset-x-0 top-0 h-24 opacity-70 transition-opacity duration-300 group-hover:opacity-100"
              style={{
                background: `radial-gradient(120% 100% at 50% 0%, color-mix(in srgb, ${meta.color} 14%, transparent), transparent 72%)`,
              }}
            />

            <div className="relative flex items-start justify-between gap-3">
              <div>
                <p className="font-mono text-[12px] font-semibold tracking-[0.16em] uppercase" style={{ color: meta.color }}>
                  {plan.name}
                </p>
                <p className="mt-1 min-h-[2.5em] text-[12.5px] leading-snug text-[var(--d3-text-3)]">
                  {plan.label ?? plan.tagline ?? ""}
                </p>
              </div>
              <div className="shrink-0 text-right">
                <p className="d3-num text-[1.5rem] leading-none">${price}</p>
                <p className="mt-1 font-mono text-[10.5px] text-[var(--d3-text-3)]">
                  {price > 0 ? (yearly ? `per month · or $${yearly}/yr` : "per month") : "free forever"}
                </p>
              </div>
            </div>

            <dl className="relative mt-4 grid grid-cols-2 gap-2">
              {[
                { label: "signals/day", value: cap(signalsPerDay, 9999) },
                { label: "analyzer/day", value: cap(analyzerPerDay, 999) },
                { label: "alerts", value: plan.alerts === undefined ? "—" : cap(plan.alerts, 9999) },
                { label: "chat credits", value: cap(plan.chat_credits_per_day, 9999) },
              ].map((item) => (
                <div key={item.label} className="rounded-[var(--d3-r-sm)] border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-2.5 py-2">
                  <dt className="d3-label text-[10px] tracking-[0.08em] whitespace-nowrap">{item.label}</dt>
                  <dd className="mt-1 font-mono text-[13.5px] tabular-nums text-[var(--d3-text)]">{item.value}</dd>
                </div>
              ))}
            </dl>

            {plan.highlights && plan.highlights.length > 0 ? (
              <ul className="relative mt-4 space-y-1.5">
                {plan.highlights.map((line) => (
                  <li key={line} className="flex items-start gap-2 text-[12.5px] leading-snug text-[var(--d3-text-2)]">
                    <Check className="mt-[2px] h-3 w-3 shrink-0" style={{ color: meta.color }} />
                    <span>{line}</span>
                  </li>
                ))}
              </ul>
            ) : null}

            <div className="relative mt-auto border-t border-[var(--d3-line)] pt-4">
              <div className="flex items-baseline justify-between gap-2 text-[12.5px]">
                <span className="text-[var(--d3-text-3)]">traders on this plan</span>
                <span className="font-mono tabular-nums text-[var(--d3-text)]">
                  {count}
                  <span className="text-[var(--d3-text-3)]"> · {share}%</span>
                </span>
              </div>
              <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-[var(--d3-line)]">
                <div
                  className={cn("h-full rounded-full transition-[width] duration-500")}
                  style={{ width: `${share}%`, background: meta.color }}
                />
              </div>
            </div>
          </article>
        );
      })}
    </div>
  );
}
