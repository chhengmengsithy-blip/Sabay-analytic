/**
 * Shared bits for the admin console: plan tones, date/label formatting, and the
 * overview payload type. One place so the cards, the trader drawer and the
 * plan catalogue can never drift apart on colour or wording.
 */

import { deskApi } from "@/lib/desk-api";

export const PLANS = ["free", "plus", "pro", "premium"] as const;
export type PlanId = (typeof PLANS)[number];

export const PLAN_META: Record<PlanId, { label: string; color: string; soft: string }> = {
  free: { label: "Free", color: "var(--d3-text-2)", soft: "color-mix(in srgb, var(--d3-text-2) 14%, transparent)" },
  plus: { label: "Plus", color: "var(--info)", soft: "var(--info-soft)" },
  pro: { label: "Pro", color: "var(--accent)", soft: "var(--accent-soft)" },
  premium: { label: "Premium", color: "var(--violet)", soft: "var(--violet-soft)" },
};

export function planMeta(plan: string | null | undefined) {
  return PLAN_META[(plan ?? "free") as PlanId] ?? PLAN_META.free;
}

export type AdminOverview = Awaited<ReturnType<typeof deskApi.adminOverview>>;
export type AdminTraderRow = Awaited<ReturnType<typeof deskApi.adminUsers>>["users"][number];
export type AdminAuditEvent = Awaited<ReturnType<typeof deskApi.adminAudit>>["events"][number];

export function initialsOf(name: string, email: string): string {
  const source = (name || email || "?").trim();
  const parts = source.split(/\s+/).filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return source.slice(0, 2).toUpperCase();
}

/** "2026-12-18" → "18 Dec" (short, for chart axes and chips). */
export function shortDay(day: string): string {
  const date = new Date(`${day}T00:00:00Z`);
  if (Number.isNaN(date.getTime())) return day;
  return date.toLocaleDateString("en-GB", { timeZone: "UTC", day: "2-digit", month: "short" });
}

/** "2026-12-18" → "Fri 18 Dec" */
export function longDay(day: string): string {
  const date = new Date(`${day}T00:00:00Z`);
  if (Number.isNaN(date.getTime())) return day;
  return date.toLocaleDateString("en-GB", { timeZone: "UTC", weekday: "short", day: "2-digit", month: "short" });
}

export function joinedLabel(ms: number): string {
  return new Date(ms).toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "2-digit" });
}

/** Absolute GMT+7 stamp for tooltips and the security log. */
export function gmt7Stamp(ms: number): string {
  return new Date(ms).toLocaleString("en-GB", {
    timeZone: "Asia/Bangkok",
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

export function relativeTime(ms: number): string {
  const diff = Date.now() - ms;
  const minutes = Math.round(diff / 60_000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.round(hours / 24);
  if (days < 30) return `${days}d ago`;
  return joinedLabel(ms);
}

export function daysLeft(ms: number | null): number | null {
  if (ms === null) return null;
  return Math.ceil((ms - Date.now()) / 86_400_000);
}
