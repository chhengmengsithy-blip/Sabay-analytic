"use client";

/**
 * The trader file: the row in the table only has room for four numbers, so
 * opening a trader shows the whole account — security posture, the last seven
 * days of usage, what they paid, and the most recent events on the account.
 *
 * Read-only on load; every action still goes through the same PATCH as the
 * table (the parent owns the mutation and reloads both views).
 */

import { useEffect, useState } from "react";
import {
  AlertTriangle,
  BadgeCheck,
  CalendarClock,
  Check,
  CreditCard,
  Gift,
  Globe,
  KeyRound,
  Loader2,
  LogIn,
  ShieldCheck,
  ShieldOff,
  Sparkles,
  Trash2,
  UserCog,
  X,
} from "lucide-react";

import { Avatar } from "@/components/app/avatar";
import { Meter } from "@/components/app/ui";
import { deskApi } from "@/lib/desk-api";
import { cn } from "@/lib/utils";

import { daysLeft, gmt7Stamp, initialsOf, joinedLabel, planMeta, relativeTime, shortDay } from "./meta";

type Detail = Awaited<ReturnType<typeof deskApi.adminUser>>;
export type AdminPatchBody = Parameters<typeof deskApi.adminSetUser>[1];

function Chip({
  children,
  tone = "var(--d3-text-3)",
  solid = false,
}: {
  children: React.ReactNode;
  tone?: string;
  solid?: boolean;
}) {
  return (
    <span
      className="inline-flex items-center gap-1 rounded-full border px-2 py-[2px] font-mono text-[10.5px] tracking-[0.04em] whitespace-nowrap"
      style={{
        color: solid ? "var(--ink-solid-on)" : tone,
        borderColor: solid ? "transparent" : `color-mix(in srgb, ${tone} 40%, transparent)`,
        background: solid ? tone : `color-mix(in srgb, ${tone} 10%, transparent)`,
      }}
    >
      {children}
    </span>
  );
}

function expiryText(ms: number | null, expired: boolean): string {
  if (expired) return "expired";
  if (ms === null) return "no expiry";
  const days = daysLeft(ms);
  if (days === null) return "no expiry";
  if (days <= 0) return "ends today";
  if (days <= 7) return `${days}d left · ${joinedLabel(ms)}`;
  return joinedLabel(ms);
}

const ACTION_TONE: Array<{ match: RegExp; tone: string }> = [
  { match: /^login/, tone: "var(--bull)" },
  { match: /^register$/, tone: "var(--info)" },
  { match: /password|two_factor|2fa/, tone: "var(--accent)" },
  { match: /verif|email/, tone: "var(--info)" },
  { match: /subscri|trial|paid/, tone: "var(--bull)" },
  { match: /admin/, tone: "var(--violet)" },
  { match: /deleted|delete/, tone: "var(--bear)" },
];

function actionTone(action: string): string {
  return ACTION_TONE.find((rule) => rule.match.test(action))?.tone ?? "var(--d3-text-3)";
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

export function TraderDrawer({
  userId,
  refreshKey,
  onClose,
  onPatch,
  onDeleted,
}: {
  userId: string | null;
  refreshKey: number;
  onClose: () => void;
  onPatch: (userId: string, body: AdminPatchBody, message: string, email: string) => Promise<void>;
  onDeleted: (userId: string, email: string) => void;
}) {
  const [detail, setDetail] = useState<Detail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleteText, setDeleteText] = useState("");
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  useEffect(() => {
    if (!userId) {
      setDetail(null);
      return;
    }
    let alive = true;
    setConfirmDelete(false);
    setDeleteText("");
    setDeleteError(null);
    setLoading(true);
    setError(null);
    deskApi
      .adminUser(userId)
      .then((next) => {
        if (alive) setDetail(next);
      })
      .catch((cause: unknown) => {
        if (alive) setError(cause instanceof Error ? cause.message : "Could not load this trader.");
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [userId, refreshKey]);

  useEffect(() => {
    if (!userId) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [userId, onClose]);

  if (!userId) return null;

  const user = detail?.user;
  const meta = user ? planMeta(user.plan) : planMeta("free");
  const stats = detail?.stats;
  const usage = detail?.usage_7d ?? [];
  const usageMax = Math.max(1, ...usage.map((day) => Math.max(day.signals, day.analyzer, day.credits)));
  const totals = usage.reduce(
    (sum, day) => ({ signals: sum.signals + day.signals, analyzer: sum.analyzer + day.analyzer, credits: sum.credits + day.credits }),
    { signals: 0, analyzer: 0, credits: 0 },
  );
  const paid = user ? user.plan !== "free" : false;
  const expired = Boolean(user?.plan_expired);

  async function act(body: AdminPatchBody, message: string, key: string) {
    if (!user) return;
    setBusy(key);
    try {
      await onPatch(user.id, body, message, user.email);
    } finally {
      setBusy(null);
    }
  }

  async function removeAccount() {
    if (!user || deleteText.trim().toLowerCase() !== user.email.toLowerCase()) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      await deskApi.adminDeleteUser(user.id);
      onDeleted(user.id, user.email);
    } catch (cause) {
      setDeleteError(cause instanceof Error ? cause.message : "Could not delete this account.");
      setDeleting(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <button
        type="button"
        aria-label="Close trader details"
        onClick={onClose}
        className="absolute inset-0 cursor-default bg-black/55 backdrop-blur-[2px]"
      />
      <aside
        role="dialog"
        aria-modal="true"
        aria-label={user ? `${user.name} details` : "Trader details"}
        className="relative flex h-full w-full max-w-[480px] flex-col border-l border-[var(--d3-line-2)] bg-[var(--d3-surface)] shadow-[var(--shadow-pop)]"
      >
        <div className="flex items-start justify-between gap-3 border-b border-[var(--d3-line)] px-5 py-4">
          <div className="flex min-w-0 items-center gap-3">
            {user ? (
              <Avatar
                preset={user.avatar}
                initials={initialsOf(user.name, user.email)}
                size={44}
                className="ring-2 ring-[var(--d3-line-2)]"
              />
            ) : (
              <span className="grid h-11 w-11 place-items-center rounded-full bg-[var(--d3-surface-2)] font-mono text-[13px] text-[var(--d3-text-3)]">
                …
              </span>
            )}
            <div className="min-w-0">
              <p className="truncate text-[16px] font-semibold text-[var(--d3-text)]">{user?.name ?? "Loading…"}</p>
              <p className="truncate font-mono text-[12px] text-[var(--d3-text-3)]">{user?.email ?? ""}</p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="grid h-8 w-8 shrink-0 place-items-center rounded-lg border border-[var(--d3-line)] text-[var(--d3-text-3)] transition-colors hover:border-[var(--d3-line-2)] hover:text-[var(--d3-text)]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-5 overflow-y-auto px-5 py-4">
          {loading && !detail ? (
            <p className="flex items-center gap-2 text-[13px] text-[var(--d3-text-3)]">
              <Loader2 className="h-3.5 w-3.5 animate-spin" /> Loading the trader file…
            </p>
          ) : null}
          {error ? (
            <p className="rounded-md border border-[var(--bear)]/30 bg-[var(--bear-soft)] px-3 py-2 text-[13px] text-[var(--bear)]">
              {error}
            </p>
          ) : null}

          {user && detail ? (
            <>
              {/* posture */}
              <div className="flex flex-wrap items-center gap-1.5">
                <Chip tone={meta.color} solid>
                  {meta.label}
                </Chip>
                <Chip tone={user.is_admin ? "var(--violet)" : "var(--d3-text-3)"}>
                  {user.is_admin ? "staff" : "trader"}
                </Chip>
                <Chip tone={user.email_verified ? "var(--bull)" : "var(--warn)"}>
                  {user.email_verified ? "email verified" : "email unverified"}
                </Chip>
                <Chip tone={user.two_factor_enabled ? "var(--bull)" : "var(--d3-text-3)"}>
                  {user.two_factor_enabled ? "2FA on" : "2FA off"}
                </Chip>
                {user.password_weak ? <Chip tone="var(--bear)">weak password</Chip> : null}
              </div>

              {/* plan & expiry */}
              <section className="rounded-[var(--d3-r)] border border-[var(--d3-line)] bg-[var(--d3-surface-2)] p-4">
                <div className="flex items-center justify-between gap-2">
                  <p className="d3-label text-[10.5px]">Plan &amp; expiry</p>
                  <CalendarClock className="h-3.5 w-3.5" style={{ color: meta.color }} />
                </div>
                <div className="mt-2 flex items-baseline justify-between gap-2">
                  <p className="text-[15px] font-semibold" style={{ color: meta.color }}>
                    {meta.label}
                  </p>
                  <p className="font-mono text-[11.5px] tabular-nums text-[var(--d3-text-3)]">
                    {paid ? expiryText(user.plan_expires_at, expired) : "free plan has no expiry"}
                  </p>
                </div>
                {paid ? (
                  <div className="mt-3 flex flex-wrap items-center gap-1.5">
                    {[
                      { days: 7, label: "+7 days" },
                      { days: 30, label: "+30 days" },
                      { days: 90, label: "+90 days" },
                    ].map((option) => (
                      <button
                        key={option.days}
                        type="button"
                        disabled={busy !== null}
                        onClick={() =>
                          void act({ plan_expires_days: option.days }, `Expiry → ${option.days} days from today`, `d${option.days}`)
                        }
                        className="inline-flex items-center gap-1 rounded-lg border border-[var(--d3-line-2)] px-2.5 py-1.5 font-mono text-[11px] text-[var(--d3-text-2)] transition-colors hover:border-[var(--accent)]/50 hover:text-[var(--d3-text)] disabled:opacity-50"
                      >
                        {busy === `d${option.days}` ? <Loader2 className="h-3 w-3 animate-spin" /> : null}
                        {option.label}
                      </button>
                    ))}
                    {user.plan_expires_at !== null ? (
                      <button
                        type="button"
                        disabled={busy !== null}
                        onClick={() => void act({ plan_expires_at: null }, "Expiry cleared", "clear")}
                        className="inline-flex items-center gap-1 rounded-lg border border-[var(--d3-line)] px-2.5 py-1.5 font-mono text-[11px] text-[var(--d3-text-3)] transition-colors hover:border-[var(--d3-line-2)] hover:text-[var(--d3-text)] disabled:opacity-50"
                      >
                        {busy === "clear" ? <Loader2 className="h-3 w-3 animate-spin" /> : <X className="h-3 w-3" />}
                        clear expiry
                      </button>
                    ) : null}
                  </div>
                ) : (
                  <p className="mt-2 text-[12px] text-[var(--d3-text-3)]">
                    Set a paid plan in the table first — expiries only attach to granted plans.
                  </p>
                )}
                <div className="mt-3 flex flex-wrap items-center gap-1.5">
                  {!user.email_verified ? (
                    <button
                      type="button"
                      disabled={busy !== null}
                      onClick={() => void act({ email_verified: true }, "Email verified", "verify")}
                      className="inline-flex items-center gap-1 rounded-lg border border-[var(--warn)]/40 px-2.5 py-1.5 font-mono text-[11px] text-[var(--warn)] transition-colors hover:border-[var(--warn)]/70 disabled:opacity-50"
                    >
                      {busy === "verify" ? <Loader2 className="h-3 w-3 animate-spin" /> : <BadgeCheck className="h-3 w-3" />}
                      verify email
                    </button>
                  ) : null}
                  <button
                    type="button"
                    disabled={busy !== null}
                    onClick={() =>
                      void act(
                        { is_admin: !user.is_admin },
                        user.is_admin ? "Role → trader" : "Role → staff",
                        "role",
                      )
                    }
                    className={cn(
                      "inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 font-mono text-[11px] transition-colors disabled:opacity-50",
                      user.is_admin
                        ? "border-[var(--violet)]/40 text-[var(--violet)] hover:border-[var(--violet)]/70"
                        : "border-[var(--d3-line-2)] text-[var(--d3-text-2)] hover:border-[var(--violet)]/50",
                    )}
                  >
                    {busy === "role" ? (
                      <Loader2 className="h-3 w-3 animate-spin" />
                    ) : user.is_admin ? (
                      <ShieldOff className="h-3 w-3" />
                    ) : (
                      <UserCog className="h-3 w-3" />
                    )}
                    {user.is_admin ? "revoke staff" : "grant staff"}
                  </button>
                </div>
              </section>

              {/* network identity */}
              <section className="rounded-[var(--d3-r)] border border-[var(--d3-line)] bg-[var(--d3-surface-2)] p-4">
                <div className="flex items-center justify-between gap-2">
                  <p className="d3-label flex items-center gap-1.5 text-[10.5px]">
                    <Globe className="h-3 w-3" /> Sign-in network
                  </p>
                  <span className="font-mono text-[10px] text-[var(--d3-text-3)]">
                    {user.last_seen_at ? relativeTime(user.last_seen_at) : "no sign-in recorded"}
                  </span>
                </div>
                <div className="mt-3 grid grid-cols-2 gap-2">
                  <div className="rounded-lg border border-[var(--d3-line)] bg-[var(--d3-surface)] px-3 py-2">
                    <p className="font-mono text-[9.5px] tracking-[0.1em] text-[var(--d3-text-3)] uppercase">Last IP</p>
                    <p className="mt-0.5 truncate font-mono text-[12.5px] tabular-nums text-[var(--d3-text)]">
                      {user.last_ip ?? "—"}
                    </p>
                    {user.last_seen_at ? (
                      <p className="mt-0.5 font-mono text-[10px] text-[var(--d3-text-3)]">
                        {gmt7Stamp(user.last_seen_at)}
                      </p>
                    ) : null}
                  </div>
                  <div className="rounded-lg border border-[var(--d3-line)] bg-[var(--d3-surface)] px-3 py-2">
                    <p className="font-mono text-[9.5px] tracking-[0.1em] text-[var(--d3-text-3)] uppercase">Signup IP</p>
                    <p className="mt-0.5 truncate font-mono text-[12.5px] tabular-nums text-[var(--d3-text)]">
                      {user.signup_ip ?? "—"}
                    </p>
                    <p className="mt-0.5 font-mono text-[10px] text-[var(--d3-text-3)]">recorded at registration</p>
                  </div>
                </div>
              </section>

              {/* stats */}
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                {[
                  { label: "Active · 30d", value: `${stats?.active_days_30d ?? 0}d` },
                  { label: "Signals · 30d", value: stats?.signals_30d ?? 0 },
                  { label: "Cards · total", value: stats?.cards_total ?? 0 },
                  { label: "Joined on", value: joinedLabel(user.created_at) },
                ].map((item) => (
                  <div key={item.label} className="d3-card-quiet px-3 py-2.5">
                    <p className="d3-label text-[10px] tracking-[0.12em]">{item.label}</p>
                    <p className="mt-1 font-mono text-[14px] tabular-nums text-[var(--d3-text)]">{item.value}</p>
                  </div>
                ))}
              </div>

              {/* usage last 7 days */}
              <section>
                <div className="mb-2 flex items-center justify-between gap-2">
                  <p className="d3-label text-[10.5px]">Usage · last 7 days</p>
                  <p className="font-mono text-[10.5px] text-[var(--d3-text-3)]">
                    last active {stats?.last_active_day ? shortDay(stats.last_active_day) : "—"}
                  </p>
                </div>
                <div className="rounded-[var(--d3-r)] border border-[var(--d3-line)] bg-[var(--d3-surface-2)] p-3.5">
                  {usage.every((day) => !day.signals && !day.analyzer && !day.credits) ? (
                    <div className="grid h-[46px] place-items-center rounded-[var(--d3-r-sm)] border border-dashed border-[var(--d3-line-2)]">
                      <p className="text-[11.5px] text-[var(--d3-text-3)]">No usage recorded in the last 7 days.</p>
                    </div>
                  ) : (
                    <div className="flex items-end gap-1.5" style={{ height: 46 }}>
                      {usage.map((day) => {
                        const value = Math.max(day.signals, day.analyzer, day.credits);
                        const pct = value === 0 ? 0 : Math.max(8, Math.round((value / usageMax) * 100));
                        return (
                          <div
                            key={day.day}
                            className="flex h-full flex-1 items-end"
                            title={`${shortDay(day.day)} · ${day.signals} signals · ${day.analyzer} analyzer · ${day.credits} credits`}
                          >
                            <div
                              className="w-full rounded-[2px]"
                              style={{
                                height: pct === 0 ? 2 : `${pct}%`,
                                background:
                                  pct === 0
                                    ? "var(--d3-line-2)"
                                    : "linear-gradient(180deg, var(--accent), color-mix(in srgb, var(--accent) 50%, transparent))",
                              }}
                            />
                          </div>
                        );
                      })}
                    </div>
                  )}
                  <div className="mt-1.5 flex justify-between font-mono text-[10px] text-[var(--d3-text-3)]">
                    {usage.map((day) => (
                      <span key={day.day} className="flex-1 text-center">
                        {shortDay(day.day).split(" ")[0]}
                      </span>
                    ))}
                  </div>
                  <div className="mt-3 grid grid-cols-3 gap-2 border-t border-[var(--d3-line)] pt-3">
                    {[
                      { label: "signals", value: totals.signals, max: user.usage.signals_limit },
                      { label: "analyzer", value: totals.analyzer, max: user.usage.analyzer_limit },
                      { label: "chat credits", value: totals.credits, max: user.usage.chat_limit },
                    ].map((item) => (
                      <div key={item.label}>
                        <p className="font-mono text-[13px] tabular-nums text-[var(--d3-text)]">
                          {item.value}
                          <span className="text-[var(--d3-text-3)]">
                            /{item.max >= 999 ? "∞" : `${item.max}·day`}
                          </span>
                        </p>
                        <p className="mt-0.5 text-[11px] text-[var(--d3-text-3)]">{item.label}</p>
                      </div>
                    ))}
                  </div>
                </div>
              </section>

              {/* today's allowance */}
              <section>
                <p className="d3-label mb-2 text-[10.5px]">Today&apos;s allowance</p>
                <div className="space-y-2.5 rounded-[var(--d3-r)] border border-[var(--d3-line)] bg-[var(--d3-surface-2)] p-3.5">
                  <div>
                    <div className="mb-1 flex justify-between text-[12px]">
                      <span className="text-[var(--d3-text-3)]">Signals</span>
                      <span className="font-mono tabular-nums text-[var(--d3-text-2)]">
                        {user.usage.signals} / {user.usage.signals_limit >= 9999 ? "∞" : user.usage.signals_limit}
                      </span>
                    </div>
                    <Meter value={user.usage.signals} max={user.usage.signals_limit} tone="jade" />
                  </div>
                  <div>
                    <div className="mb-1 flex justify-between text-[12px]">
                      <span className="text-[var(--d3-text-3)]">Analyzer</span>
                      <span className="font-mono tabular-nums text-[var(--d3-text-2)]">
                        {user.usage.analyzer_limit === 0
                          ? "not in this plan"
                          : `${user.usage.analyzer} / ${user.usage.analyzer_limit >= 999 ? "∞" : user.usage.analyzer_limit}`}
                      </span>
                    </div>
                    {user.usage.analyzer_limit > 0 ? (
                      <Meter value={user.usage.analyzer} max={Math.max(1, user.usage.analyzer_limit)} tone="gold" />
                    ) : null}
                  </div>
                </div>
              </section>

              {/* AI credit requests */}
              <section>
                <p className="d3-label mb-2 flex items-center gap-1.5 text-[10.5px]">
                  <Sparkles className="h-3 w-3" /> AI credit requests
                </p>
                {detail.credit_requests.length === 0 ? (
                  <p className="rounded-[var(--d3-r)] border border-dashed border-[var(--d3-line-2)] px-3 py-3 text-[12.5px] text-[var(--d3-text-3)]">
                    No AI credit requests from this account.
                  </p>
                ) : (
                  <ul className="space-y-1.5">
                    {detail.credit_requests.map((req) => {
                      const tone =
                        req.status === "approved"
                          ? "var(--bull)"
                          : req.status === "denied"
                            ? "var(--bear)"
                            : "var(--accent)";
                      return (
                        <li
                          key={req.id}
                          className="rounded-[var(--d3-r)] border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-3 py-2.5 text-[12.5px]"
                        >
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-mono text-[12px] font-semibold text-[var(--d3-text)]">
                              +{req.granted_amount ?? req.amount}
                            </span>
                            <span
                              className="rounded-full border px-1.5 py-[1px] font-mono text-[9.5px] tracking-[0.06em] uppercase"
                              style={{ color: tone, borderColor: `color-mix(in srgb, ${tone} 40%, transparent)` }}
                            >
                              {req.status}
                            </span>
                            <span className="ml-auto font-mono text-[10px] text-[var(--d3-text-3)]">
                              {relativeTime(req.created_at)}
                            </span>
                          </div>
                          <p className="mt-1.5 text-[12px] leading-snug text-[var(--d3-text-2)]">{req.reason}</p>
                          {req.admin_note ? (
                            <p className="mt-1 font-mono text-[10.5px] text-[var(--d3-text-3)]">note: {req.admin_note}</p>
                          ) : null}
                        </li>
                      );
                    })}
                  </ul>
                )}
              </section>

              {/* subscriptions */}
              <section>
                <p className="d3-label mb-2 flex items-center gap-1.5 text-[10.5px]">
                  <CreditCard className="h-3 w-3" /> Paid orders
                </p>
                {detail.subscriptions.length === 0 ? (
                  <p className="rounded-[var(--d3-r)] border border-dashed border-[var(--d3-line-2)] px-3 py-3 text-[12.5px] text-[var(--d3-text-3)]">
                    No paid orders on this account.
                  </p>
                ) : (
                  <ul className="space-y-1.5">
                    {detail.subscriptions.map((sub) => (
                      <li
                        key={sub.id}
                        className="flex items-center justify-between gap-2 rounded-[var(--d3-r)] border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-3 py-2 text-[12.5px]"
                      >
                        <span className="flex items-center gap-2">
                          <span
                            aria-hidden
                            className="h-1.5 w-1.5 rounded-full"
                            style={{ background: planMeta(sub.plan).color }}
                          />
                          <span className="text-[var(--d3-text)] capitalize">{sub.plan}</span>
                          <span className="font-mono text-[10.5px] text-[var(--d3-text-3)]">
                            {sub.cycle} · {sub.state}
                          </span>
                        </span>
                        <span className="font-mono tabular-nums text-[var(--d3-text-2)]">
                          ${sub.amount}
                          <span className="ml-2 text-[10.5px] text-[var(--d3-text-3)]">{joinedLabel(sub.created_at)}</span>
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              {/* referral */}
              {detail.referral ? (
                <section className="flex items-center justify-between gap-3 rounded-[var(--d3-r)] border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-3.5 py-3">
                  <div>
                    <p className="d3-label flex items-center gap-1.5 text-[10px]">
                      <Gift className="h-3 w-3" /> Referral code
                    </p>
                    <p className="mt-1 font-mono text-[13px] text-[var(--d3-text)]">{detail.referral.code}</p>
                  </div>
                  <div className="text-right">
                    <p className="font-mono text-[15px] tabular-nums text-[var(--d3-text)]">{detail.referral.signups}</p>
                    <p className="text-[11px] text-[var(--d3-text-3)]">
                      {detail.referral.rewarded_at ? "reward paid" : "signups"}
                    </p>
                  </div>
                </section>
              ) : null}

              {/* recent events */}
              <section>
                <p className="d3-label mb-2 flex items-center gap-1.5 text-[10.5px]">
                  <KeyRound className="h-3 w-3" /> Recent events
                </p>
                {detail.events.length === 0 ? (
                  <p className="rounded-[var(--d3-r)] border border-dashed border-[var(--d3-line-2)] px-3 py-3 text-[12.5px] text-[var(--d3-text-3)]">
                    No security events recorded for this account yet.
                  </p>
                ) : (
                  <ul className="space-y-1">
                    {detail.events.map((event) => (
                      <li key={event.id} className="flex items-start gap-2.5 py-1.5">
                        <span
                          className="mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-[5px]"
                          style={{
                            color: actionTone(event.action),
                            background: `color-mix(in srgb, ${actionTone(event.action)} 12%, transparent)`,
                          }}
                        >
                          {event.action.startsWith("login") ? (
                            <LogIn className="h-3 w-3" />
                          ) : (
                            <Check className="h-3 w-3" />
                          )}
                        </span>
                        <div className="min-w-0 flex-1">
                          <p className="font-mono text-[12px] text-[var(--d3-text)]">{event.action}</p>
                          <p className="truncate font-mono text-[10.5px] text-[var(--d3-text-3)]" title={formatDetail(event.detail)}>
                            {formatDetail(event.detail)}
                          </p>
                        </div>
                        <span
                          className="shrink-0 font-mono text-[10.5px] text-[var(--d3-text-3)]"
                          title={gmt7Stamp(event.created_at)}
                        >
                          {relativeTime(event.created_at)}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
              {/* danger zone */}
              <section className="rounded-[var(--d3-r)] border border-[var(--bear)]/25 bg-[var(--bear-soft)] p-3.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <p className="flex items-center gap-1.5 text-[12.5px] font-medium text-[var(--bear)]">
                      <AlertTriangle className="h-3.5 w-3.5" /> Danger zone
                    </p>
                    <p className="mt-0.5 text-[11.5px] leading-snug text-[var(--d3-text-3)]">
                      Disabling the account revokes every session immediately; the trader can no longer sign in.
                    </p>
                  </div>
                  {!confirmDelete ? (
                    <button
                      type="button"
                      onClick={() => setConfirmDelete(true)}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--bear)]/45 px-2.5 py-1.5 font-mono text-[10.5px] tracking-[0.06em] text-[var(--bear)] uppercase transition-colors hover:bg-[var(--bear-soft)]"
                    >
                      <Trash2 className="h-3 w-3" /> delete account
                    </button>
                  ) : null}
                </div>
                {confirmDelete ? (
                  <div className="mt-3 space-y-2 border-t border-[var(--bear)]/20 pt-3">
                    <p className="text-[12px] leading-relaxed text-[var(--d3-text-2)]">
                      Type <span className="font-mono text-[var(--d3-text)]">{user.email}</span> to confirm. This is logged
                      in the security trail and cannot be undone from the console.
                    </p>
                    <div className="flex flex-wrap items-center gap-2">
                      <input
                        value={deleteText}
                        onChange={(event) => setDeleteText(event.target.value)}
                        placeholder={user.email}
                        aria-label="Type the trader email to confirm deletion"
                        className="h-8 min-w-[180px] flex-1 rounded-md border border-[var(--bear)]/35 bg-[var(--d3-surface)] px-2.5 font-mono text-[12px] text-[var(--d3-text)] outline-none placeholder:text-[var(--d3-text-3)] focus:border-[var(--bear)]/70"
                      />
                      <button
                        type="button"
                        disabled={deleting || deleteText.trim().toLowerCase() !== user.email.toLowerCase()}
                        onClick={() => void removeAccount()}
                        className="inline-flex h-8 items-center gap-1.5 rounded-md border border-[var(--bear)]/55 bg-[var(--bear)]/15 px-3 font-mono text-[10.5px] font-medium tracking-[0.06em] text-[var(--bear)] uppercase transition-colors hover:bg-[var(--bear)]/25 disabled:cursor-not-allowed disabled:opacity-40"
                      >
                        {deleting ? <Loader2 className="h-3 w-3 animate-spin" /> : <Trash2 className="h-3 w-3" />}
                        disable account
                      </button>
                      <button
                        type="button"
                        disabled={deleting}
                        onClick={() => {
                          setConfirmDelete(false);
                          setDeleteText("");
                          setDeleteError(null);
                        }}
                        className="h-8 rounded-md border border-[var(--d3-line-2)] px-3 font-mono text-[10.5px] text-[var(--d3-text-2)] uppercase transition-colors hover:text-[var(--d3-text)]"
                      >
                        cancel
                      </button>
                    </div>
                    {deleteError ? <p className="text-[12px] text-[var(--bear)]">{deleteError}</p> : null}
                  </div>
                ) : null}
              </section>
            </>
          ) : null}
        </div>

        {user ? (
          <div className="flex items-center justify-between gap-2 border-t border-[var(--d3-line)] px-5 py-3 font-mono text-[10.5px] text-[var(--d3-text-3)]">
            <span className="truncate">{user.id}</span>
            <span className="shrink-0">
              <ShieldCheck className="mr-1 inline h-3 w-3" />
              staff view · changes are logged
            </span>
          </div>
        ) : null}
      </aside>
    </div>
  );
}
