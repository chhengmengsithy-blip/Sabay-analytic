"use client";

/**
 * AI credit requests: traders ask for extra credits today, staff approve or deny.
 * Approval adds a same-day bonus to the trader's AI credit ceiling only, so the
 * request queue never changes a plan or grants a permanent allowance.
 */

import { useCallback, useEffect, useState } from "react";
import { Check, Clock, Globe, Loader2, Sparkles, X } from "lucide-react";

import { Avatar } from "@/components/app/avatar";
import { Panel, SectionTitle } from "@/components/app/ui";
import { deskApi, type AdminCreditRequest } from "@/lib/desk-api";
import { cn } from "@/lib/utils";

import { gmt7Stamp, initialsOf, planMeta, relativeTime } from "./meta";

function UsagePill({ label, used, limit, tone }: { label: string; used: number; limit: number; tone: string }) {
  const pct = limit > 0 ? Math.min(100, Math.round((used / limit) * 100)) : 0;
  return (
    <span
      className="inline-flex items-center gap-1.5 rounded-md border border-[var(--d3-line)] bg-[var(--d3-surface)] px-2 py-1 font-mono text-[10.5px] tabular-nums"
      title={`${label}: ${used}/${limit >= 999 ? "∞" : limit}`}
    >
      <span className="tracking-[0.08em] text-[var(--d3-text-3)] uppercase">{label}</span>
      <span className="h-1 w-8 overflow-hidden rounded-full bg-[var(--d3-line)]">
        <span className="block h-full rounded-full" style={{ width: `${pct}%`, background: tone }} />
      </span>
      <span className="text-[var(--d3-text-2)]">
        {used}
        <span className="text-[var(--d3-text-3)]">/{limit >= 999 ? "∞" : limit}</span>
      </span>
    </span>
  );
}

function StatusChip({ status }: { status: AdminCreditRequest["status"] }) {
  const tone =
    status === "approved"
      ? "var(--bull)"
      : status === "denied"
        ? "var(--bear)"
        : "var(--accent)";
  return (
    <span
      className="inline-flex items-center gap-1 rounded-full border px-2 py-[2px] font-mono text-[10px] tracking-[0.08em] uppercase"
      style={{
        color: tone,
        borderColor: `color-mix(in srgb, ${tone} 42%, transparent)`,
        background: `color-mix(in srgb, ${tone} 10%, transparent)`,
      }}
    >
      {status === "pending" ? <Clock className="h-2.5 w-2.5" /> : status === "approved" ? <Check className="h-2.5 w-2.5" /> : <X className="h-2.5 w-2.5" />}
      {status}
    </span>
  );
}

function RequestCard({
  row,
  onDecided,
  onOpenTrader,
}: {
  row: AdminCreditRequest;
  onDecided: () => void;
  onOpenTrader?: (id: string) => void;
}) {
  const [amount, setAmount] = useState(String(row.amount));
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState<"approved" | "denied" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const meta = planMeta(row.user.plan);
  const pending = row.status === "pending";

  async function decide(status: "approved" | "denied") {
    setBusy(status);
    setError(null);
    try {
      const parsed = Number(amount);
      const body =
        status === "approved"
          ? {
              status,
              amount: Number.isFinite(parsed) && parsed > 0 ? Math.round(parsed) : row.amount,
              note: note.trim() || undefined,
            }
          : { status, note: note.trim() || undefined };
      await deskApi.adminDecideCreditRequest(row.id, body);
      onDecided();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not update this request.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <article
      className={cn(
        "rounded-[var(--d3-r)] border bg-[var(--d3-surface-2)] p-3.5 transition-colors",
        pending ? "border-[var(--accent)]/25" : "border-[var(--d3-line)]",
      )}
    >
      <div className="flex flex-wrap items-start gap-3">
        <Avatar
          preset={row.user.avatar ?? null}
          initials={initialsOf(row.user.name, row.user.email)}
          size={34}
          className="mt-0.5 ring-1 ring-[var(--d3-line-2)]"
        />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            {onOpenTrader ? (
              <button
                type="button"
                onClick={() => onOpenTrader(row.user.id)}
                className="truncate text-[13.5px] font-medium text-[var(--d3-text)] hover:text-[var(--accent)]"
                title="Open the trader file"
              >
                {row.user.name}
              </button>
            ) : (
              <span className="truncate text-[13.5px] font-medium text-[var(--d3-text)]">{row.user.name}</span>
            )}
            <span
              className="rounded-full border px-1.5 py-[1px] font-mono text-[9.5px] tracking-[0.06em] uppercase"
              style={{ color: meta.color, borderColor: `color-mix(in srgb, ${meta.color} 40%, transparent)` }}
            >
              {meta.label}
            </span>
            {row.user.last_ip ? (
              <span
                className="inline-flex items-center gap-1 rounded-full border border-[var(--d3-line)] px-1.5 py-[1px] font-mono text-[10px] text-[var(--d3-text-3)]"
                title={`Last sign-in IP${row.user.last_seen_at ? ` · ${gmt7Stamp(row.user.last_seen_at)}` : ""}`}
              >
                <Globe className="h-2.5 w-2.5" /> {row.user.last_ip}
              </span>
            ) : null}
          </div>
          <p className="truncate font-mono text-[11px] text-[var(--d3-text-3)]">{row.user.email}</p>
        </div>
        <div className="flex shrink-0 flex-col items-end gap-1">
          <span className="inline-flex items-center gap-1 font-display text-[18px] leading-none font-bold tabular-nums text-[var(--accent)]">
            <Sparkles className="h-3.5 w-3.5" />+{row.amount}
          </span>
          <span className="font-mono text-[10px] tracking-[0.08em] text-[var(--d3-text-3)] uppercase">
            AI credits · {relativeTime(row.created_at)}
          </span>
        </div>
      </div>

      <blockquote className="mt-2.5 rounded-lg border-l-2 border-[var(--accent)]/45 bg-[var(--d3-surface)] px-3 py-2 text-[12.5px] leading-relaxed text-[var(--d3-text-2)]">
        {row.reason}
      </blockquote>

      <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
        <UsagePill label="SIG" used={row.usage.signals} limit={row.usage.signals_limit} tone="var(--bull)" />
        <UsagePill label="ANA" used={row.usage.analyzer} limit={row.usage.analyzer_limit} tone="var(--accent)" />
        <UsagePill label="CRD" used={row.usage.credits} limit={row.usage.credits_limit} tone="var(--info)" />
        {row.usage.credits_bonus > 0 ? (
          <span className="rounded-md border border-[var(--bull)]/35 bg-[var(--bull-soft)] px-2 py-1 font-mono text-[10px] text-[var(--bull)]">
            +{row.usage.credits_bonus} today
          </span>
        ) : null}
      </div>

      {pending ? (
        <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-[var(--d3-line)] pt-3">
          <label className="flex items-center gap-1.5 font-mono text-[10.5px] text-[var(--d3-text-3)]">
            grant
            <input
              type="number"
              min={1}
              max={10000}
              value={amount}
              onChange={(event) => setAmount(event.target.value)}
              aria-label={`Credits to grant ${row.user.email}`}
              className="h-8 w-[76px] rounded-md border border-[var(--d3-line-2)] bg-[var(--d3-surface)] px-2 font-mono text-[12px] tabular-nums text-[var(--d3-text)] outline-none focus:border-[var(--accent)]/55"
            />
          </label>
          <input
            value={note}
            onChange={(event) => setNote(event.target.value)}
            placeholder="Note to trader (optional)"
            aria-label={`Decision note for ${row.user.email}`}
            className="h-8 min-w-[160px] flex-1 rounded-md border border-[var(--d3-line-2)] bg-[var(--d3-surface)] px-2.5 text-[12.5px] text-[var(--d3-text)] outline-none placeholder:text-[var(--d3-text-3)] focus:border-[var(--accent)]/55"
          />
          <button
            type="button"
            disabled={busy !== null}
            onClick={() => void decide("approved")}
            className="inline-flex h-8 items-center gap-1.5 rounded-md border border-[var(--bull)]/45 bg-[var(--bull-soft)] px-3 font-mono text-[11px] font-medium tracking-[0.06em] text-[var(--bull)] uppercase transition-colors hover:border-[var(--bull)]/80 disabled:opacity-50"
          >
            {busy === "approved" ? <Loader2 className="h-3 w-3 animate-spin" /> : <Check className="h-3 w-3" />}
            approve
          </button>
          <button
            type="button"
            disabled={busy !== null}
            onClick={() => void decide("denied")}
            className="inline-flex h-8 items-center gap-1.5 rounded-md border border-[var(--d3-line-2)] px-3 font-mono text-[11px] tracking-[0.06em] text-[var(--d3-text-2)] uppercase transition-colors hover:border-[var(--bear)]/50 hover:text-[var(--bear)] disabled:opacity-50"
          >
            {busy === "denied" ? <Loader2 className="h-3 w-3 animate-spin" /> : <X className="h-3 w-3" />}
            deny
          </button>
        </div>
      ) : (
        <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-[var(--d3-line)] pt-2.5 text-[12px] text-[var(--d3-text-2)]">
          <StatusChip status={row.status} />
          {row.status === "approved" && row.granted_amount ? (
            <span className="font-mono text-[11px] text-[var(--bull)]">+{row.granted_amount} credits granted</span>
          ) : null}
          {row.admin_note ? <span className="italic text-[var(--d3-text-3)]">“{row.admin_note}”</span> : null}
          {row.decided_at ? (
            <span className="ml-auto font-mono text-[10px] text-[var(--d3-text-3)]">{relativeTime(row.decided_at)}</span>
          ) : null}
        </div>
      )}
      {error ? <p className="mt-2 text-[12px] text-[var(--bear)]">{error}</p> : null}
    </article>
  );
}

export function CreditRequestsPanel({
  refreshKey,
  onChanged,
  onOpenTrader,
}: {
  refreshKey: number;
  onChanged: () => void;
  onOpenTrader?: (id: string) => void;
}) {
  const [rows, setRows] = useState<AdminCreditRequest[]>([]);
  const [pendingTotal, setPendingTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<"pending" | "history">("pending");

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await deskApi.adminCreditRequests("all");
      setRows(data.requests);
      setPendingTotal(data.pending_total);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not load AI credit requests.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load, refreshKey]);

  const pending = rows.filter((row) => row.status === "pending");
  const history = rows.filter((row) => row.status !== "pending");
  const visible = tab === "pending" ? pending : history;

  return (
    <Panel className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <SectionTitle
            right={
              <span
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-[3px] font-mono text-[10.5px] tabular-nums uppercase",
                  pendingTotal > 0
                    ? "border-[var(--accent)]/45 bg-[var(--accent-soft)] text-[var(--accent)]"
                    : "border-[var(--d3-line)] text-[var(--d3-text-3)]",
                )}
              >
                <Sparkles className="h-3 w-3" />
                {pendingTotal} waiting
              </span>
            }
          >
            AI credit requests
          </SectionTitle>
          <p className="-mt-2 max-w-[70ch] text-[13px] text-[var(--d3-text-3)]">
            Approved requests add credits to <span className="text-[var(--d3-text-2)]">today only</span> — the trader&apos;s daily
            allowance rises for the rest of the day (GMT+7) and no plan changes.
          </p>
        </div>

        <div className="flex items-center gap-1 rounded-lg border border-[var(--d3-line)] bg-[var(--d3-surface-2)] p-0.5">
          {(
            [
              { id: "pending" as const, label: "Queue", count: pending.length },
              { id: "history" as const, label: "History", count: history.length },
            ]
          ).map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setTab(item.id)}
              aria-pressed={tab === item.id}
              className={cn(
                "inline-flex items-center gap-1.5 rounded-md px-2.5 py-1.5 font-mono text-[11px] tracking-[0.06em] uppercase transition-colors",
                tab === item.id
                  ? "bg-[var(--d3-surface)] text-[var(--d3-text)] shadow-sm"
                  : "text-[var(--d3-text-3)] hover:text-[var(--d3-text-2)]",
              )}
            >
              {item.label}
              <span className="tabular-nums opacity-65">{item.count}</span>
            </button>
          ))}
        </div>
      </div>

      {error ? (
        <p className="rounded-[var(--d3-r)] border border-[var(--bear)]/30 bg-[var(--bear-soft)] px-3 py-2 text-[13px] text-[var(--bear)]">
          {error}
        </p>
      ) : null}

      {loading && rows.length === 0 ? (
        <p className="flex items-center gap-2 py-6 text-[13px] text-[var(--d3-text-3)]">
          <Loader2 className="h-3.5 w-3.5 animate-spin" /> Loading AI credit requests…
        </p>
      ) : visible.length === 0 ? (
        <div className="flex flex-col items-center gap-1.5 rounded-[var(--d3-r)] border border-dashed border-[var(--d3-line-2)] px-4 py-8 text-center">
          <Sparkles className="h-5 w-5 text-[var(--accent)]" />
          <p className="text-[13px] text-[var(--d3-text-2)]">
            {tab === "pending" ? "No traders are waiting for extra AI credits." : "No decided requests yet."}
          </p>
          <p className="max-w-[42ch] text-[12px] leading-snug text-[var(--d3-text-3)]">
            Traders request more credits from the Subscription page when today&apos;s allowance runs out.
          </p>
        </div>
      ) : (
        <div className="grid gap-2.5 xl:grid-cols-2">
          {visible.map((row) => (
            <RequestCard key={row.id} row={row} onDecided={onChanged} onOpenTrader={onOpenTrader} />
          ))}
        </div>
      )}
    </Panel>
  );
}
