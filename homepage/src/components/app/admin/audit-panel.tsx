"use client";

/**
 * Security log with categories, coloured events and readable details.
 *
 * The raw action names (`admin_user_patch`, `login_2fa`, …) stay visible because
 * they are what the audit table actually stores; the category strip above the
 * table is a reading aid, not a rewrite. Account ids resolve to e-mails through
 * the trader directory when the account is in it.
 */

import { useMemo, useState, type ComponentType } from "react";
import {
  Activity,
  CreditCard,
  KeyRound,
  LogIn,
  MailCheck,
  ShieldCheck,
  Trash2,
  UserCog,
  UserPlus,
} from "lucide-react";

import { Panel, SectionTitle } from "@/components/app/ui";
import { deskApi } from "@/lib/desk-api";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

import { gmt7Stamp, relativeTime, type AdminAuditEvent } from "./meta";

type Category = "access" | "security" | "billing" | "staff" | "other";

const CATEGORY_META: Record<Category, { label: string; color: string }> = {
  access: { label: "Access", color: "var(--info)" },
  security: { label: "Security", color: "var(--accent)" },
  billing: { label: "Billing", color: "var(--bull)" },
  staff: { label: "Staff", color: "var(--violet)" },
  other: { label: "Other", color: "var(--d3-text-3)" },
};

const TABS: Array<Category | "all"> = ["all", "access", "security", "billing", "staff"];

function classify(action: string): Category {
  const key = action.toLowerCase();
  if (key.startsWith("login") || key === "register") return "access";
  if (/password|two_factor|2fa|verif|email|account_deleted|delete/.test(key)) return "security";
  if (/subscri|paid|trial/.test(key)) return "billing";
  if (key.startsWith("admin")) return "staff";
  return "other";
}

function actionIcon(action: string): ComponentType<{ className?: string }> {
  const key = action.toLowerCase();
  if (key.startsWith("login")) return LogIn;
  if (key === "register") return UserPlus;
  if (/password/.test(key)) return KeyRound;
  if (/two_factor|2fa/.test(key)) return ShieldCheck;
  if (/verif|email/.test(key)) return MailCheck;
  if (/subscri|paid|trial/.test(key)) return CreditCard;
  if (key.startsWith("admin")) return UserCog;
  if (/delete/.test(key)) return Trash2;
  return Activity;
}

function formatDetail(detail: string | null): string {
  if (!detail) return "—";
  try {
    const parsed: unknown = JSON.parse(detail);
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
      return Object.entries(parsed as Record<string, unknown>)
        .map(([key, value]) => `${key}: ${typeof value === "string" ? value : JSON.stringify(value)}`)
        .join(" · ");
    }
    return String(parsed);
  } catch {
    return detail;
  }
}

export function AuditPanel({
  events,
  onOpenTrader,
}: {
  events: AdminAuditEvent[];
  onOpenTrader?: (userId: string) => void;
}) {
  const [tab, setTab] = useState<Category | "all">("all");
  const directory = useApi(() => deskApi.adminUsers({ limit: 200 }), []);
  const emails = useMemo(() => {
    const map = new Map<string, string>();
    for (const user of directory.data?.users ?? []) map.set(user.id, user.email);
    return map;
  }, [directory.data]);

  const counts = useMemo(() => {
    const out: Record<string, number> = { all: events.length };
    for (const event of events) {
      const category = classify(event.action);
      out[category] = (out[category] ?? 0) + 1;
    }
    return out;
  }, [events]);

  const rows = useMemo(
    () => (tab === "all" ? events : events.filter((event) => classify(event.action) === tab)),
    [events, tab],
  );

  return (
    <Panel className="flex flex-col space-y-4">
      <SectionTitle
        right={
          <span className="inline-flex items-center gap-1.5 font-mono text-[10.5px] tracking-[0.08em] text-[var(--d3-text-3)] uppercase">
            <ShieldCheck className="h-3.5 w-3.5 text-[var(--accent)]" />
            {events.length} events
          </span>
        }
      >
        Security events
      </SectionTitle>
      <p className="-mt-1 text-[13px] leading-relaxed text-[var(--d3-text-2)]">
        Logins, failed attempts, e-mail verification, password and 2FA changes, and staff plan edits — newest first,
        Cambodia time (GMT+7).
      </p>

      <div className="flex flex-wrap items-center gap-1.5">
        {TABS.map((option) => {
          const count = counts[option] ?? 0;
          const active = tab === option;
          const color = option === "all" ? "var(--accent)" : CATEGORY_META[option].color;
          return (
            <button
              key={option}
              type="button"
              onClick={() => setTab(option)}
              className={cn(
                "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 font-mono text-[11px] tracking-[0.05em] transition-colors",
                active
                  ? "text-[var(--d3-text)]"
                  : "border-[var(--d3-line)] text-[var(--d3-text-3)] hover:border-[var(--d3-line-2)] hover:text-[var(--d3-text-2)]",
              )}
              style={
                active
                  ? { borderColor: `color-mix(in srgb, ${color} 45%, transparent)`, background: `color-mix(in srgb, ${color} 12%, transparent)` }
                  : undefined
              }
            >
              {option !== "all" ? <span aria-hidden className="h-1.5 w-1.5 rounded-full" style={{ background: color }} /> : null}
              {option === "all" ? "All" : CATEGORY_META[option].label}
              <span className={cn("tabular-nums", active ? "text-[var(--d3-text-2)]" : "text-[var(--d3-text-3)]")}>{count}</span>
            </button>
          );
        })}
      </div>

      <div className="deck-scroll max-h-[380px] overflow-auto rounded-[var(--d3-r)] border border-[var(--d3-line)]">
        <table className="w-full min-w-[620px] border-collapse text-left">
          <thead className="sticky top-0 z-10 bg-[var(--d3-surface-2)]">
            <tr className="border-b border-[var(--d3-line)]">
              {["When (GMT+7)", "Event", "Account", "Detail"].map((head) => (
                <th
                  key={head}
                  className="px-3 py-2 font-mono text-[10px] tracking-[0.16em] text-[var(--d3-text-3)] uppercase"
                >
                  {head}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 ? (
              <tr>
                <td colSpan={4} className="px-3 py-6 text-center text-[13px] text-[var(--d3-text-3)]">
                  No events in this category yet.
                </td>
              </tr>
            ) : (
              rows.map((event) => {
                const category = classify(event.action);
                const tone = CATEGORY_META[category].color;
                const Icon = actionIcon(event.action);
                const email = event.user_id ? emails.get(event.user_id) : null;
                const account = event.user_id ? (email ?? event.user_id) : "system";
                return (
                  <tr
                    key={event.id}
                    className="border-b border-[var(--d3-line)] align-top transition-colors last:border-0 hover:bg-[var(--d3-surface-2)]"
                  >
                    <td className="px-3 py-2 whitespace-nowrap">
                      <span className="block font-mono text-[11.5px] tabular-nums text-[var(--d3-text-2)]" title={gmt7Stamp(event.created_at)}>
                        {gmt7Stamp(event.created_at)}
                      </span>
                      <span className="block font-mono text-[10.5px] text-[var(--d3-text-3)]">
                        {relativeTime(event.created_at)}
                      </span>
                    </td>
                    <td className="px-3 py-2">
                      <span className="inline-flex items-center gap-2">
                        <span
                          className="grid h-5 w-5 shrink-0 place-items-center rounded-[5px]"
                          style={{ color: tone, background: `color-mix(in srgb, ${tone} 12%, transparent)` }}
                        >
                          <Icon className="h-3 w-3" />
                        </span>
                        <span className="font-mono text-[12px] text-[var(--d3-text)]">{event.action}</span>
                      </span>
                    </td>
                    <td className="max-w-[190px] truncate px-3 py-2">
                      {event.user_id && onOpenTrader && email ? (
                        <button
                          type="button"
                          onClick={() => onOpenTrader(event.user_id as string)}
                          className="max-w-full truncate font-mono text-[11.5px] text-[var(--d3-text-2)] underline decoration-[var(--d3-line-2)] underline-offset-2 transition-colors hover:text-[var(--accent)]"
                          title={email}
                        >
                          {account}
                        </button>
                      ) : (
                        <span className="font-mono text-[11.5px] text-[var(--d3-text-3)]" title={event.user_id ?? "system"}>
                          {account}
                        </span>
                      )}
                    </td>
                    <td
                      className="max-w-[260px] truncate px-3 py-2 font-mono text-[11px] text-[var(--d3-text-3)]"
                      title={formatDetail(event.detail)}
                    >
                      {formatDetail(event.detail)}
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
      <p className="font-mono text-[10.5px] tracking-[0.04em] text-[var(--d3-text-3)]">
        Showing {rows.length} of {events.length} events · newest first — scroll the list for older ones.
      </p>
    </Panel>
  );
}
