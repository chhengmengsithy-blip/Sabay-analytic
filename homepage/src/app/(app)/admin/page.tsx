"use client";

/**
 * Desk admin: the smallest console that answers "who is on what, and let me fix it".
 * Staff-only — the API refuses anyone without User.is_admin.
 */

import { useState } from "react";
import { Check, Search, ShieldCheck, Users } from "lucide-react";

import { Async, errorMessage } from "@/components/app/async";
import { PageHead, Panel, SectionTitle, Stat } from "@/components/app/ui";
import { deskApi } from "@/lib/desk-api";
import { useApi } from "@/lib/use-api";
import { usePlan } from "@/lib/use-plan";
import { cn } from "@/lib/utils";

const PLANS = ["free", "plus", "pro", "premium"] as const;

export default function AdminPage() {
  const me = usePlan();
  const overview = useApi(() => deskApi.adminOverview(), []);
  const [query, setQuery] = useState("");
  const [planFilter, setPlanFilter] = useState<string>("");
  const [page, setPage] = useState(0);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const limit = 20;

  const users = useApi(
    () => deskApi.adminUsers({ q: query || undefined, plan: planFilter || undefined, limit, offset: page * limit }),
    [query, planFilter, page],
  );

  if (!me.loading && !me.isAdmin) {
    return (
      <div className="rounded-2xl border border-[#fafafa]/[0.12] bg-[#17171b] p-8">
        <ShieldCheck className="h-6 w-6 text-[#f6465d]" />
        <h1 className="mt-3 font-display text-[24px] font-extrabold text-[#fafafa]">Staff only</h1>
        <p className="mt-1 text-[14px] text-[#a1a1aa]">
          This console changes plans and permissions. Your account is not marked as desk staff.
        </p>
      </div>
    );
  }

  async function setPlan(userId: string, plan: string) {
    setError(null);
    setNote(null);
    try {
      const result = await deskApi.adminSetUser(userId, { plan });
      setNote(`Plan changed to ${plan} for ${(result.user as { email?: string }).email ?? userId}.`);
      users.reload();
      overview.reload();
    } catch (cause) {
      setError(errorMessage(cause));
    }
  }

  async function toggleAdmin(userId: string, next: boolean) {
    setError(null);
    setNote(null);
    try {
      await deskApi.adminSetUser(userId, { is_admin: next });
      setNote(next ? "Admin access granted." : "Admin access removed.");
      users.reload();
    } catch (cause) {
      setError(errorMessage(cause));
    }
  }

  return (
    <div className="space-y-5">
      <PageHead eyebrow="Staff" title="Admin console" sub="Plans, entitlements and usage for every trader on the desk." />

      <Async query={overview}>
        {(data) => (
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            <Stat label="Traders" value={data.users} hint="Accounts that are not deleted" tone="gold" />
            <Stat
              label="On Pro + Premium"
              value={(data.by_plan.pro ?? 0) + (data.by_plan.premium ?? 0)}
              hint={`Free ${data.by_plan.free ?? 0} · Plus ${data.by_plan.plus ?? 0} · Pro ${data.by_plan.pro ?? 0} · Premium ${data.by_plan.premium ?? 0}`}
            />
            <Stat label="Signals today" value={data.signals_today} hint={`${data.cards_24h} cards published in the last 24h`} />
            <Stat
              label="Paid orders"
              value={data.paid_subscriptions}
              hint={`$${data.revenue_total.toLocaleString("en-US")} confirmed, all time`}
              tone="gold"
            />
          </div>
        )}
      </Async>

      <Panel className="space-y-3">
        <SectionTitle right={<Users className="h-3.5 w-3.5 text-[#eec163]" />}>Traders</SectionTitle>

        <div className="flex flex-wrap items-center gap-2">
          <label className="flex min-w-[220px] flex-1 items-center gap-2 rounded-lg border border-[#fafafa]/[0.12] bg-[#17171b] px-2.5 py-1.5">
            <Search className="h-3.5 w-3.5 text-[#a1a1aa]" />
            <input
              value={query}
              onChange={(event) => {
                setPage(0);
                setQuery(event.target.value);
              }}
              placeholder="Search email or name…"
              className="w-full bg-transparent text-[14px] text-[#fafafa] outline-none placeholder:text-[#a6ad9f]"
            />
          </label>

          <div className="flex items-center gap-1">
            {["", ...PLANS].map((option) => (
              <button
                key={option || "all"}
                type="button"
                onClick={() => {
                  setPage(0);
                  setPlanFilter(option);
                }}
                className={cn(
                  "rounded-full px-2.5 py-1 font-mono text-[12px] tracking-[0.06em] uppercase transition-colors",
                  planFilter === option
                    ? "bg-[var(--ink-solid)] text-[var(--ink-solid-on)]"
                    : "border border-[#fafafa]/[0.12] text-[#a1a1aa] hover:text-[#fafafa]",
                )}
              >
                {option || "all"}
              </button>
            ))}
          </div>
        </div>

        {note ? (
          <p className="flex items-center gap-1.5 rounded-md border border-[#0ecb81]/25 bg-[#0ecb81]/[0.06] px-3 py-2 text-[13px] text-[#2fbc92]">
            <Check className="h-3.5 w-3.5" /> {note}
          </p>
        ) : null}
        {error ? (
          <p className="rounded-md border border-[#f6465d]/25 bg-[#f6465d]/[0.05] px-3 py-2 text-[13px] text-[#f6465d]">{error}</p>
        ) : null}

        <Async query={users}>
          {(data) => (
            <div className="max-h-[520px] overflow-auto rounded-lg border border-[#fafafa]/[0.06]">
              <table className="w-full min-w-[760px] border-collapse text-left">
                <thead>
                  <tr className="border-b border-[#fafafa]/[0.09]">
                    {["Trader", "Plan", "Signals today", "Analyzer today", "Role", "Joined"].map((head) => (
                      <th
                        key={head}
                        className={cn(
                          "px-2 py-2 font-mono text-[11px] tracking-[0.14em] text-[#a1a1aa] uppercase",
                          head === "Joined" && "text-right",
                        )}
                      >
                        {head}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {data.users.map((row) => (
                    <tr key={row.id} className="border-b border-[#fafafa]/[0.06] last:border-0 align-middle">
                      <td className="px-2 py-2">
                        <span className="block text-[13px] font-medium text-[#fafafa]">{row.name}</span>
                        <span className="block font-mono text-[12px] text-[#a1a1aa]">{row.email}</span>
                      </td>
                      <td className="px-2 py-2">
                        <select
                          value={PLANS.includes(row.plan as (typeof PLANS)[number]) ? row.plan : "free"}
                          onChange={(event) => void setPlan(row.id, event.target.value)}
                          className="rounded-md border border-[#fafafa]/[0.12] bg-[#17171b] px-1.5 py-1 font-mono text-[12px] text-[#fafafa] outline-none"
                        >
                          {PLANS.map((option) => (
                            <option key={option} value={option}>
                              {option}
                            </option>
                          ))}
                        </select>
                      </td>
                      <td
                        className="px-2 py-2 font-mono text-[12px] text-[#c3cabf]"
                        title={`${row.usage.signals} of ${row.usage.signals_limit} terminal signals used today`}
                      >
                        {row.usage.signals}
                        <span className="text-[#a6ad9f]">
                          /{row.usage.signals_limit >= 9999 ? "∞" : row.usage.signals_limit}
                        </span>
                      </td>
                      <td
                        className="px-2 py-2 font-mono text-[12px] text-[#c3cabf]"
                        title={`${row.usage.analyzer} of ${row.usage.analyzer_limit} chart-analyzer reads used today`}
                      >
                        {row.usage.analyzer}
                        <span className="text-[#a6ad9f]">
                          /{row.usage.analyzer_limit >= 999 ? "∞" : row.usage.analyzer_limit}
                        </span>
                      </td>
                      <td className="px-2 py-2">
                        <button
                          type="button"
                          onClick={() => void toggleAdmin(row.id, !row.is_admin)}
                          className={cn(
                            "rounded-full px-2 py-[2px] font-mono text-[12px] tracking-[0.08em] uppercase",
                            row.is_admin ? "bg-[#e3af35]/15 text-[#eec163]" : "border border-[#fafafa]/[0.12] text-[#a1a1aa]",
                          )}
                        >
                          {row.is_admin ? "staff" : "trader"}
                        </button>
                      </td>
                      <td className="px-2 py-2 text-right font-mono text-[12px] text-[#a6ad9f]">
                        {new Date(row.created_at).toLocaleDateString()}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>

              <div className="mt-3 flex items-center justify-between font-mono text-[12px] text-[#a1a1aa]">
                <span>
                  {data.total} traders · page {Math.floor(data.offset / limit) + 1}
                </span>
                <div className="flex gap-1.5">
                  <button
                    type="button"
                    onClick={() => setPage((value) => Math.max(0, value - 1))}
                    disabled={page === 0}
                    className="rounded-md border border-[#fafafa]/[0.12] px-2 py-1 disabled:opacity-40"
                  >
                    Prev
                  </button>
                  <button
                    type="button"
                    onClick={() => setPage((value) => value + 1)}
                    disabled={(page + 1) * limit >= data.total}
                    className="rounded-md border border-[#fafafa]/[0.12] px-2 py-1 disabled:opacity-40"
                  >
                    Next
                  </button>
                </div>
              </div>
            </div>
          )}
        </Async>
      </Panel>
    </div>
  );
}
