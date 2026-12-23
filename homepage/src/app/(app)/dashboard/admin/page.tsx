"use client";

/**
 * Desk admin: who is on what, until when, and the levers to fix it.
 *
 * Staff-only — the API refuses anyone without User.is_admin, so nothing here is
 * a security boundary; it is the controls.
 *
 * The console reads top to bottom as one sheet:
 *
 *   1. the pulse band — traders + plan mix, a 14-day signup strip, a 14-day
 *      desk-activity strip, and four KPI tiles (paid, revenue, expiring, staff);
 *   2. the trader book — search, plan counts, the inline plan/expiry/role
 *      controls, and a drawer that opens the whole trader file on click;
 *   3. expiring soon beside the security log (categorised, account names
 *      resolved to e-mails);
 *   4. the plan catalogue from the same limits the server enforces.
 *
 * Every colour is a theme token so the light theme works with no bridge rules.
 */

import { useState } from "react";
import {
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  CircleCheck,
  Loader2,
  Search,
  ShieldCheck,
  Users,
  X,
} from "lucide-react";

import { Async, errorMessage } from "@/components/app/async";
import { Avatar } from "@/components/app/avatar";
import { Panel, SectionTitle } from "@/components/app/ui";
import { AuditPanel } from "@/components/app/admin/audit-panel";
import { CreditRequestsPanel } from "@/components/app/admin/credit-requests";
import { AdminHero } from "@/components/app/admin/hero";
import { gmt7Stamp, longDay, planMeta, PLANS, daysLeft, initialsOf, joinedLabel, relativeTime } from "@/components/app/admin/meta";
import { PlanGrid } from "@/components/app/admin/plan-grid";
import { PulseBand } from "@/components/app/admin/pulse";
import { TraderDrawer, type AdminPatchBody } from "@/components/app/admin/trader-drawer";
import { deskApi } from "@/lib/desk-api";
import { useApi } from "@/lib/use-api";
import { usePlan } from "@/lib/use-plan";
import { cn } from "@/lib/utils";

const PAGE_SIZE = 20;

/** The expiry chip: one small button until it is clicked, then the editor. */
function expiryLabel(ms: number | null, expired: boolean): { text: string; tone: string } {
  if (expired) return { text: "expired", tone: "var(--bear)" };
  if (ms === null) return { text: "no expiry", tone: "var(--accent)" };
  const days = daysLeft(ms);
  if (days === null) return { text: "no expiry", tone: "var(--accent)" };
  if (days <= 0) return { text: "ends today", tone: "var(--warn)" };
  if (days <= 7) return { text: `${days}d left`, tone: "var(--warn)" };
  return { text: joinedLabel(ms), tone: "var(--d3-text-2)" };
}

/** Micro meter inside a table cell: label, bar, used/limit. */
function UsageLine({
  label,
  value,
  max,
  color,
}: {
  label: string;
  value: number;
  max: number;
  color: string;
}) {
  const unlimited = max >= 9999;
  const pct = unlimited || max <= 0 ? 0 : Math.min(100, (value / max) * 100);
  return (
    <div className="flex items-center gap-1.5">
      <span className="w-[30px] shrink-0 font-mono text-[10px] tracking-[0.06em] text-[var(--d3-text-2)]">{label}</span>
      <span className="h-1 w-12 shrink-0 overflow-hidden rounded-full bg-[var(--d3-line)]">
        <span className="block h-full rounded-full" style={{ width: `${pct}%`, background: color }} />
      </span>
      <span className="shrink-0 font-mono text-[10.5px] tabular-nums text-[var(--d3-text-2)]">
        {value}
        <span className="text-[var(--d3-text-3)]">/{unlimited ? "∞" : max}</span>
      </span>
    </div>
  );
}

export default function AdminPage() {
  const me = usePlan();
  const overview = useApi(() => deskApi.adminOverview(), []);
  const [query, setQuery] = useState("");
  const [planFilter, setPlanFilter] = useState("");
  const [page, setPage] = useState(0);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const [drawerTick, setDrawerTick] = useState(0);

  const users = useApi(
    () =>
      deskApi.adminUsers({
        q: query || undefined,
        plan: planFilter || undefined,
        limit: PAGE_SIZE,
        offset: page * PAGE_SIZE,
      }),
    [query, planFilter, page],
  );
  const audit = useApi(() => deskApi.adminAudit(120), []);

  if (!me.loading && !me.isAdmin) {
    return (
      <div className="d3-card relative mx-auto mt-8 max-w-[560px] overflow-hidden p-8 text-center">
        <span
          aria-hidden
          className="pointer-events-none absolute inset-x-0 top-0 h-28"
          style={{ background: "radial-gradient(90% 100% at 50% 0%, var(--bear-soft), transparent 75%)" }}
        />
        <span className="relative mx-auto grid h-12 w-12 place-items-center rounded-full border border-[var(--bear)]/35 bg-[var(--bear-soft)] text-[var(--bear)]">
          <ShieldCheck className="h-5 w-5" />
        </span>
        <h1 className="relative mt-4 font-display text-[24px] font-extrabold text-[var(--d3-text)]">Staff only</h1>
        <p className="relative mx-auto mt-2 max-w-[42ch] text-[14px] leading-relaxed text-[var(--d3-text-2)]">
          This console changes plans and permissions. Your account is not marked as desk staff.
        </p>
      </div>
    );
  }

  function refreshAll() {
    overview.reload();
    users.reload();
    audit.reload();
    setDrawerTick((value) => value + 1);
  }

  async function patch(userId: string, body: AdminPatchBody, message: string, email: string) {
    setError(null);
    setNote(null);
    try {
      await deskApi.adminSetUser(userId, body);
      setNote(`${message} · ${email}`);
      users.reload();
      overview.reload();
      setDrawerTick((value) => value + 1);
    } catch (cause) {
      setError(errorMessage(cause));
      throw cause;
    }
  }

  function startEdit(userId: string, current: number | null) {
    setEditing(userId);
    setDraft(current ? new Date(current).toISOString().slice(0, 10) : "");
  }

  function closeEdit() {
    setEditing(null);
    setDraft("");
  }

  async function downloadCsv() {
    setError(null);
    setNote(null);
    try {
      const response = await fetch("/api/desk/admin/users/export", { credentials: "same-origin" });
      if (!response.ok) throw new Error(`Export failed (${response.status})`);
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = "sabay-traders.csv";
      anchor.click();
      URL.revokeObjectURL(url);
      setNote("Trader book downloaded.");
    } catch (cause) {
      setError(errorMessage(cause));
    }
  }

  return (
    <div className="space-y-5">
      {/* ── control room header + live desk pulse ────────────────────── */}
      <AdminHero
        data={overview.data}
        loading={overview.loading || users.loading}
        onRefresh={refreshAll}
        onExport={() => void downloadCsv()}
      />

      <Async query={overview}>{(data) => <PulseBand data={data} />}</Async>

      {/* ── AI credit requests ───────────────────────────────────────── */}
      <CreditRequestsPanel
        refreshKey={drawerTick}
        onChanged={refreshAll}
        onOpenTrader={(id) => setSelected(id)}
      />

      {/* ── the book of traders ──────────────────────────────────────── */}
      <Panel className="flex flex-col gap-4">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <SectionTitle
              right={
                <span className="hidden items-center gap-1.5 font-mono text-[10.5px] tracking-[0.08em] text-[var(--d3-text-3)] uppercase sm:inline-flex">
                  <Users className="h-3.5 w-3.5 text-[var(--accent)]" />
                  {users.data ? `${users.data.total} accounts` : "…"}
                </span>
              }
            >
              Traders
            </SectionTitle>
            <p className="-mt-2 text-[13px] text-[var(--d3-text-3)]">
              Click a row to open the trader file — usage, security posture, paid orders and recent events.
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <label className="flex min-w-[240px] flex-1 items-center gap-2 rounded-lg border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-3 py-2 transition-colors focus-within:border-[var(--accent)]/55">
            <Search className="h-3.5 w-3.5 shrink-0 text-[var(--d3-text-3)]" />
            <input
              value={query}
              onChange={(event) => {
                setPage(0);
                setQuery(event.target.value);
              }}
              placeholder="Search e-mail or name…"
              className="w-full bg-transparent text-[13.5px] text-[var(--d3-text)] outline-none placeholder:text-[var(--d3-text-3)]"
            />
            {query ? (
              <button
                type="button"
                aria-label="Clear search"
                onClick={() => {
                  setPage(0);
                  setQuery("");
                }}
                className="grid h-5 w-5 shrink-0 place-items-center rounded-full text-[var(--d3-text-3)] hover:text-[var(--d3-text)]"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            ) : null}
          </label>

          <div className="flex flex-wrap items-center gap-1">
            {(["", ...PLANS] as const).map((option) => {
              const meta = planMeta(option || "free");
              const active = planFilter === option;
              const count = option ? (overview.data?.by_plan[option] ?? 0) : (overview.data?.users ?? 0);
              return (
                <button
                  key={option || "all"}
                  type="button"
                  onClick={() => {
                    setPage(0);
                    setPlanFilter(option);
                  }}
                  className={cn(
                    "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 font-mono text-[11px] tracking-[0.06em] uppercase transition-colors",
                    active
                      ? "text-[var(--d3-text)]"
                      : "border-[var(--d3-line)] text-[var(--d3-text-3)] hover:border-[var(--d3-line-2)] hover:text-[var(--d3-text-2)]",
                  )}
                  style={
                    active
                      ? {
                          borderColor: `color-mix(in srgb, ${option ? meta.color : "var(--accent)"} 45%, transparent)`,
                          background: `color-mix(in srgb, ${option ? meta.color : "var(--accent)"} 12%, transparent)`,
                        }
                      : undefined
                  }
                >
                  {option ? <span aria-hidden className="h-1.5 w-1.5 rounded-full" style={{ background: meta.color }} /> : null}
                  {option || "all"}
                  {overview.data ? <span className="tabular-nums opacity-70">{count}</span> : null}
                </button>
              );
            })}
          </div>
        </div>

        {note ? (
          <p className="flex items-center gap-1.5 rounded-[var(--d3-r)] border border-[var(--bull)]/30 bg-[var(--bull-soft)] px-3 py-2 text-[13px] text-[var(--bull)]">
            <Check className="h-3.5 w-3.5 shrink-0" /> {note}
          </p>
        ) : null}
        {error ? (
          <p className="rounded-[var(--d3-r)] border border-[var(--bear)]/30 bg-[var(--bear-soft)] px-3 py-2 text-[13px] text-[var(--bear)]">
            {error}
          </p>
        ) : null}

        <Async query={users}>
          {(data) => {
            const pages = Math.max(1, Math.ceil(data.total / PAGE_SIZE));
            return (
              <div className="overflow-hidden rounded-[var(--d3-r)] border border-[var(--d3-line)]">
                <div className="deck-scroll max-h-[600px] overflow-auto">
                  <table className="w-full min-w-[1120px] border-collapse text-left">
                    <thead className="sticky top-0 z-10 bg-[var(--d3-surface-2)]">
                      <tr className="border-b border-[var(--d3-line)]">
                        {["Trader", "Plan", "Expires", "IP address", "Today", "Role", "Joined", ""].map((head, index) => (
                          <th
                            key={head || "open"}
                            className={cn(
                              "px-3 py-2.5 font-mono text-[10px] tracking-[0.16em] text-[var(--d3-text-3)] uppercase",
                              index >= 6 && "text-right",
                            )}
                          >
                            {head}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {data.users.length === 0 ? (
                        <tr>
                          <td colSpan={8} className="px-4 py-10 text-center">
                            <p className="text-[13.5px] text-[var(--d3-text-2)]">No traders match this filter.</p>
                            <button
                              type="button"
                              onClick={() => {
                                setQuery("");
                                setPlanFilter("");
                                setPage(0);
                              }}
                              className="mt-2 rounded-lg border border-[var(--d3-line-2)] px-3 py-1.5 text-[12.5px] text-[var(--d3-text-2)] transition-colors hover:border-[var(--accent)]/50"
                            >
                              Clear filters
                            </button>
                          </td>
                        </tr>
                      ) : (
                        data.users.map((row) => {
                          const meta = planMeta(row.plan);
                          const expiry = expiryLabel(row.plan_expires_at, row.plan_expired);
                          const paidPlan = row.plan !== "free";
                          const isEditing = editing === row.id;
                          const isSelected = selected === row.id;
                          return (
                            <tr
                              key={row.id}
                              onClick={(event) => {
                                const target = event.target as HTMLElement;
                                if (target.closest("button,select,input,a,option,label")) return;
                                setSelected(row.id);
                              }}
                              className={cn(
                                "cursor-pointer border-b border-[var(--d3-line)] align-middle transition-colors last:border-0",
                                isEditing
                                  ? "bg-[var(--accent-soft)]"
                                  : isSelected
                                    ? "bg-[var(--d3-surface-2)]"
                                    : "hover:bg-[var(--d3-surface-2)]",
                              )}
                            >
                              {/* trader */}
                              <td className="px-3 py-3">
                                <div className="flex items-start gap-2.5">
                                  <Avatar
                                    preset={row.avatar}
                                    initials={initialsOf(row.name, row.email)}
                                    size={32}
                                    className="mt-0.5 ring-1 ring-[var(--d3-line-2)]"
                                  />
                                  <div className="min-w-0">
                                    <p className="max-w-[210px] truncate text-[13.5px] leading-tight font-medium text-[var(--d3-text)]">
                                      {row.name}
                                    </p>
                                    <p className="max-w-[210px] truncate font-mono text-[11.5px] leading-tight text-[var(--d3-text-3)]">
                                      {row.email}
                                    </p>
                                    <div className="mt-1 flex flex-wrap items-center gap-1">
                                      {!row.email_verified ? (
                                        <button
                                          type="button"
                                          title="Confirm this trader's e-mail out of band (F-09)"
                                          onClick={() =>
                                            void patch(row.id, { email_verified: true }, "Email verified", row.email)
                                          }
                                          className="inline-flex items-center gap-1 rounded-full border border-[var(--warn)]/40 px-1.5 py-[1px] font-mono text-[10px] tracking-[0.06em] text-[var(--warn)] uppercase transition-colors hover:border-[var(--warn)]/70"
                                        >
                                          unverified · verify
                                        </button>
                                      ) : null}
                                      {row.two_factor_enabled ? (
                                        <span
                                          title="Two-factor sign-in enabled"
                                          className="rounded-full border border-[var(--bull)]/35 bg-[var(--bull-soft)] px-1.5 py-[1px] font-mono text-[10px] tracking-[0.06em] text-[var(--bull)] uppercase"
                                        >
                                          2FA
                                        </span>
                                      ) : null}
                                      {row.password_weak ? (
                                        <span
                                          title="Stored password fails the current registration policy"
                                          className="rounded-full border border-[var(--bear)]/40 bg-[var(--bear-soft)] px-1.5 py-[1px] font-mono text-[10px] tracking-[0.06em] text-[var(--bear)] uppercase"
                                        >
                                          weak pw
                                        </span>
                                      ) : null}
                                    </div>
                                  </div>
                                </div>
                              </td>

                              {/* plan */}
                              <td className="px-3 py-3">
                                <span className="relative inline-flex items-center">
                                  <select
                                    aria-label={`Plan for ${row.email}`}
                                    value={PLANS.includes(row.plan as (typeof PLANS)[number]) ? row.plan : "free"}
                                    onChange={(event) =>
                                      void patch(row.id, { plan: event.target.value }, `Plan → ${event.target.value}`, row.email)
                                    }
                                    className="cursor-pointer appearance-none rounded-full border py-1 pr-6 pl-2.5 font-mono text-[11.5px] tracking-[0.06em] uppercase outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]/40"
                                    style={{
                                      color: meta.color,
                                      borderColor: `color-mix(in srgb, ${meta.color} 42%, transparent)`,
                                      background: `color-mix(in srgb, ${meta.color} 12%, transparent)`,
                                    }}
                                  >
                                    {PLANS.map((option) => (
                                      <option key={option} value={option} className="bg-[var(--d3-surface)] text-[var(--d3-text)]">
                                        {option}
                                      </option>
                                    ))}
                                  </select>
                                  <ChevronDown className="pointer-events-none absolute right-2 h-3 w-3" style={{ color: meta.color }} />
                                </span>
                              </td>

                              {/* expires */}
                              <td className="px-3 py-3">
                                {!paidPlan ? (
                                  <span className="font-mono text-[12px] text-[var(--d3-text-3)]">—</span>
                                ) : isEditing ? (
                                  <div className="flex items-center gap-1.5">
                                    <input
                                      type="date"
                                      autoFocus
                                      value={draft}
                                      aria-label="Expiry date"
                                      onChange={(event) => setDraft(event.target.value)}
                                      onKeyDown={(event) => {
                                        if (event.key === "Escape") closeEdit();
                                      }}
                                      className="rounded-md border border-[var(--accent)]/45 bg-[var(--d3-surface-2)] px-1.5 py-1 font-mono text-[11px] text-[var(--d3-text-2)] outline-none"
                                    />
                                    <button
                                      type="button"
                                      title="Save this expiry"
                                      aria-label="Save expiry"
                                      onClick={() => {
                                        if (draft) {
                                          void patch(
                                            row.id,
                                            { plan_expires_at: new Date(`${draft}T23:59:59`).getTime() },
                                            "Expiry set",
                                            row.email,
                                          ).catch(() => undefined);
                                        }
                                        closeEdit();
                                      }}
                                      className="grid h-6 w-6 place-items-center rounded-md border border-[var(--bull)]/35 text-[var(--bull)] transition-colors hover:bg-[var(--bull-soft)]"
                                    >
                                      <Check className="h-3 w-3" />
                                    </button>
                                    {row.plan_expires_at ? (
                                      <button
                                        type="button"
                                        title="Remove the expiry — the plan never ends"
                                        aria-label="Clear expiry"
                                        onClick={() => {
                                          void patch(row.id, { plan_expires_at: null }, "Expiry cleared", row.email).catch(
                                            () => undefined,
                                          );
                                          closeEdit();
                                        }}
                                        className="grid h-6 w-6 place-items-center rounded-md border border-[var(--d3-line-2)] text-[var(--d3-text-3)] transition-colors hover:text-[var(--d3-text)]"
                                      >
                                        <X className="h-3 w-3" />
                                      </button>
                                    ) : null}
                                    <button
                                      type="button"
                                      title="Cancel"
                                      aria-label="Cancel editing"
                                      onClick={closeEdit}
                                      className="grid h-6 w-6 place-items-center rounded-md text-[var(--d3-text-3)] transition-colors hover:text-[var(--d3-text)]"
                                    >
                                      <X className="h-3 w-3 rotate-45" />
                                    </button>
                                  </div>
                                ) : (
                                  <button
                                    type="button"
                                    onClick={() => startEdit(row.id, row.plan_expires_at)}
                                    title={
                                      row.plan_expires_at
                                        ? `${longDay(new Date(row.plan_expires_at).toISOString().slice(0, 10))} — click to change`
                                        : "No expiry — click to set one"
                                    }
                                    className="inline-flex items-center gap-1.5 rounded-full border px-2 py-[3px] font-mono text-[10.5px] tabular-nums transition-colors hover:brightness-125"
                                    style={{
                                      color: expiry.tone,
                                      borderColor: `color-mix(in srgb, ${expiry.tone} 38%, transparent)`,
                                      background: `color-mix(in srgb, ${expiry.tone} 9%, transparent)`,
                                    }}
                                  >
                                    {expiry.text}
                                  </button>
                                )}
                              </td>

                              {/* IP address */}
                              <td className="px-3 py-3">
                                {row.last_ip || row.signup_ip ? (
                                  <div
                                    className="space-y-0.5"
                                    title={`Signup IP: ${row.signup_ip ?? "unknown"}${row.last_seen_at ? ` · last seen ${gmt7Stamp(row.last_seen_at)}` : ""}`}
                                  >
                                    <span className="block font-mono text-[11.5px] tabular-nums text-[var(--d3-text-2)]">
                                      {row.last_ip ?? row.signup_ip}
                                    </span>
                                    <span className="block font-mono text-[10px] text-[var(--d3-text-3)]">
                                      {row.last_seen_at ? relativeTime(row.last_seen_at) : row.signup_ip ? "signup" : ""}
                                    </span>
                                  </div>
                                ) : (
                                  <span className="font-mono text-[11.5px] text-[var(--d3-text-3)]">—</span>
                                )}
                              </td>

                              {/* today */}
                              <td className="px-3 py-3">
                                <div
                                  className="w-fit space-y-1"
                                  title={`${row.usage.signals}/${row.usage.signals_limit} signals · ${row.usage.analyzer}/${row.usage.analyzer_limit} analyzer · ${row.usage.chat}/${row.usage.chat_limit} AI credits${row.usage.chat_bonus ? ` (+${row.usage.chat_bonus} granted today)` : ""}`}
                                >
                                  <UsageLine label="SIG" value={row.usage.signals} max={row.usage.signals_limit} color="var(--bull)" />
                                  <UsageLine label="ANA" value={row.usage.analyzer} max={row.usage.analyzer_limit} color="var(--accent)" />
                                  <UsageLine label="CRD" value={row.usage.chat} max={row.usage.chat_limit} color="var(--info)" />
                                </div>
                              </td>

                              {/* role */}
                              <td className="px-3 py-3">
                                <button
                                  type="button"
                                  onClick={() =>
                                    void patch(
                                      row.id,
                                      { is_admin: !row.is_admin },
                                      row.is_admin ? "Role → trader" : "Role → staff",
                                      row.email,
                                    )
                                  }
                                  title={row.is_admin ? "Click to revoke staff access" : "Click to grant staff access"}
                                  className={cn(
                                    "rounded-full border px-2.5 py-[3px] font-mono text-[10.5px] tracking-[0.1em] uppercase transition-colors",
                                    row.is_admin
                                      ? "border-[var(--violet)]/40 bg-[var(--violet-soft)] text-[var(--violet)]"
                                      : "border-[var(--d3-line)] text-[var(--d3-text-3)] hover:border-[var(--d3-line-2)] hover:text-[var(--d3-text)]",
                                  )}
                                >
                                  {row.is_admin ? "staff" : "trader"}
                                </button>
                              </td>

                              {/* joined */}
                              <td className="px-3 py-3 text-right">
                                <span className="block font-mono text-[11.5px] tabular-nums text-[var(--d3-text-2)]">
                                  {joinedLabel(row.created_at)}
                                </span>
                                <span className="block font-mono text-[10.5px] text-[var(--d3-text-3)]">
                                  {relativeTime(row.created_at)}
                                </span>
                              </td>

                              {/* open drawer */}
                              <td className="px-2 py-3 text-right">
                                <button
                                  type="button"
                                  aria-label={`Open ${row.name}`}
                                  onClick={() => setSelected(row.id)}
                                  className="grid h-7 w-7 place-items-center rounded-lg text-[var(--d3-text-3)] transition-colors hover:bg-[var(--surface-0)] hover:text-[var(--accent)]"
                                >
                                  <ChevronRight className="h-4 w-4" />
                                </button>
                              </td>
                            </tr>
                          );
                        })
                      )}
                    </tbody>
                  </table>
                </div>

                <div className="flex items-center justify-between gap-2 border-t border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-4 py-2.5 font-mono text-[11.5px] text-[var(--d3-text-3)]">
                  <span>
                    {data.total} traders
                    <span className="mx-1.5 text-[var(--d3-line-3)]">/</span>
                    page {page + 1} of {pages}
                  </span>
                  <div className="flex gap-1.5">
                    <button
                      type="button"
                      onClick={() => setPage((value) => Math.max(0, value - 1))}
                      disabled={page === 0}
                      className="inline-flex items-center gap-1 rounded-md border border-[var(--d3-line-2)] px-2 py-1 transition-colors hover:border-[var(--accent)]/50 disabled:opacity-40"
                    >
                      <ChevronLeft className="h-3 w-3" /> Prev
                    </button>
                    <button
                      type="button"
                      onClick={() => setPage((value) => value + 1)}
                      disabled={(page + 1) * PAGE_SIZE >= data.total}
                      className="inline-flex items-center gap-1 rounded-md border border-[var(--d3-line-2)] px-2 py-1 transition-colors hover:border-[var(--accent)]/50 disabled:opacity-40"
                    >
                      Next <ChevronRight className="h-3 w-3" />
                    </button>
                  </div>
                </div>
              </div>
            );
          }}
        </Async>
      </Panel>

      {/* ── expiring + security log ──────────────────────────────────── */}
      <div className="grid gap-5 xl:grid-cols-12">
        <div className="xl:col-span-8">
          <Async query={audit}>
            {(data) => <AuditPanel events={data.events} onOpenTrader={(id) => setSelected(id)} />}
          </Async>
        </div>

        <div className="xl:col-span-4 [&>div]:h-full">
          <Async query={overview}>
            {(data) => (
              <Panel className="flex h-full flex-col gap-4">
                <SectionTitle
                  right={
                    <span
                      className={cn(
                        "inline-flex items-center gap-1 rounded-full border px-2 py-[2px] font-mono text-[10.5px] tabular-nums",
                        data.expiring.length > 0
                          ? "border-[var(--warn)]/40 bg-[var(--warn-soft)] text-[var(--warn)]"
                          : "border-[var(--d3-line)] text-[var(--d3-text-3)]",
                      )}
                    >
                      {data.expiring.length} ending
                    </span>
                  }
                >
                  Expiring soon
                </SectionTitle>

                {data.expiring.length === 0 ? (
                  <div className="flex flex-1 flex-col items-center justify-center gap-2 rounded-[var(--d3-r)] border border-dashed border-[var(--d3-line-2)] px-4 py-8 text-center">
                    <CircleCheck className="h-5 w-5 text-[var(--bull)]" />
                    <p className="text-[13px] text-[var(--d3-text-2)]">Nothing ends in the next seven days.</p>
                    <p className="max-w-[30ch] text-[12px] leading-snug text-[var(--d3-text-3)]">
                      Granted plans expiring within a week show up here, in the order they end.
                    </p>
                  </div>
                ) : (
                  <ul className="space-y-2">
                    {data.expiring.map((row) => {
                      const meta = planMeta(row.plan);
                      const days = daysLeft(row.plan_expires_at);
                      return (
                        <li
                          key={row.id}
                          className="flex items-center gap-2.5 rounded-[var(--d3-r)] border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-3 py-2.5"
                        >
                          <button
                            type="button"
                            onClick={() => setSelected(row.id)}
                            className="flex min-w-0 flex-1 items-center gap-2.5 text-left"
                            title="Open the trader file"
                          >
                            <Avatar
                              preset={null}
                              initials={initialsOf(row.name, row.email)}
                              size={28}
                              className="ring-1 ring-[var(--d3-line-2)]"
                            />
                            <span className="min-w-0">
                              <span className="block truncate text-[13px] font-medium text-[var(--d3-text)]">{row.name}</span>
                              <span className="block truncate font-mono text-[10.5px] text-[var(--d3-text-3)]">{row.email}</span>
                            </span>
                          </button>
                          <span
                            className="shrink-0 rounded-full border px-1.5 py-[1px] font-mono text-[9.5px] tracking-[0.06em] uppercase"
                            style={{
                              color: meta.color,
                              borderColor: `color-mix(in srgb, ${meta.color} 40%, transparent)`,
                            }}
                          >
                            {meta.label}
                          </span>
                          <span
                            className="w-[52px] shrink-0 text-right font-mono text-[10.5px] tabular-nums text-[var(--warn)]"
                            title={longDay(new Date(row.plan_expires_at).toISOString().slice(0, 10))}
                          >
                            {days === null ? "—" : days <= 0 ? "today" : `${days}d left`}
                          </span>
                          <button
                            type="button"
                            title="Set the expiry to seven days from today"
                            onClick={() =>
                              void patch(row.id, { plan_expires_days: 7 }, "Expiry → 7 days from today", row.email).catch(
                                () => undefined,
                              )
                            }
                            className="shrink-0 rounded-md border border-[var(--d3-line-2)] px-2 py-1 font-mono text-[10.5px] text-[var(--d3-text-2)] transition-colors hover:border-[var(--accent)]/55 hover:text-[var(--accent)]"
                          >
                            +7d
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                )}

                <p className="mt-auto text-[12px] leading-relaxed text-[var(--d3-text-3)]">
                  &ldquo;Expiring&rdquo; means a staff-granted plan ending within seven days. The quota layer stops
                  honouring it on the date itself; the hourly sweep only performs the visible downgrade.
                </p>
              </Panel>
            )}
          </Async>
        </div>
      </div>

      {/* ── the catalogue, from the same numbers the desk enforces ───── */}
      <div className="space-y-3">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div>
            <h2 className="d3-h2">Plan catalogue</h2>
            <p className="mt-1 text-[13px] text-[var(--d3-text-3)]">
              Prices, daily allowances and adoption — the same limits the server enforces.
            </p>
          </div>
        </div>
        <Async query={overview}>{(data) => <PlanGrid data={data} />}</Async>
      </div>

      <p className="text-[12.5px] leading-relaxed text-[var(--d3-text-3)]">
        &ldquo;Active today&rdquo; = an account that spent a signal, credit or analyzer read today (GMT+7). The expiry
        column is for <span className="text-[var(--d3-text-2)]">staff-granted</span> plans — paid orders carry their own
        billing dates. Every change made here is written to the security log with the staff account that made it.
      </p>

      <TraderDrawer
        userId={selected}
        refreshKey={drawerTick}
        onClose={() => setSelected(null)}
        onPatch={async (userId, body, message, email) => {
          try {
            await patch(userId, body, message, email);
          } catch {
            /* the page-level error line already shows it */
          }
        }}
        onDeleted={(userId, email) => {
          setSelected(null);
          setNote(`Account disabled · ${email}`);
          void userId;
          refreshAll();
        }}
      />
    </div>
  );
}
