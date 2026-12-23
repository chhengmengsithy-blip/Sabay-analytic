"use client";

/**
 * AI credit request box: when today's AI credits run out before midnight, a
 * trader asks staff for a same-day top-up. One request can be open at a time;
 * the queue and approval live in the staff admin console.
 */

import { useCallback, useEffect, useState } from "react";
import { Check, Clock, Loader2, RefreshCw, Sparkles, X } from "lucide-react";

import { Panel, SectionTitle } from "@/components/app/ui";
import { deskApi } from "@/lib/desk-api";
import { cn } from "@/lib/utils";

type CreditRequest = Awaited<ReturnType<typeof deskApi.accountCreditRequests>>["requests"][number];
type CreditState = Awaited<ReturnType<typeof deskApi.accountCreditRequests>>;

const PRESETS = [25, 50, 100, 250] as const;

function statusTone(status: CreditRequest["status"]): string {
  return status === "approved" ? "var(--bull)" : status === "denied" ? "var(--bear)" : "var(--accent)";
}

export function CreditRequestPanel({ onRequested }: { onRequested?: () => void }) {
  const [data, setData] = useState<CreditState | null>(null);
  const [loading, setLoading] = useState(true);
  const [amount, setAmount] = useState(50);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await deskApi.accountCreditRequests());
    } catch {
      setError("Could not load your AI credit requests.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function submit() {
    const trimmed = reason.trim();
    if (trimmed.length < 5) {
      setError("Tell staff briefly why you need more AI credits.");
      return;
    }
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      await deskApi.requestCredit(amount, trimmed);
      setReason("");
      setNote(`Request for +${amount} AI credits sent to staff.`);
      await load();
      onRequested?.();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not send the request.");
    } finally {
      setBusy(false);
    }
  }

  const credits = data?.usage.credits;
  const pending = data?.pending ?? null;

  return (
    <Panel className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <SectionTitle>AI credits — request more today</SectionTitle>
          <p className="-mt-2 max-w-[64ch] text-[13px] text-[var(--d3-text-3)]">
            Out of AI credits before midnight? Ask staff for a same-day top-up. Approved credits are added to
            today&apos;s allowance only (resets at midnight GMT+7).
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void load()}
            aria-label="Refresh credit request status"
            className="grid h-8 w-8 place-items-center rounded-lg border border-[var(--d3-line)] text-[var(--d3-text-3)] transition-colors hover:border-[var(--d3-line-2)] hover:text-[var(--d3-text)]"
          >
            <RefreshCw className={cn("h-3 w-3", loading && "animate-spin")} />
          </button>
          {credits ? (
            <div className="flex items-center gap-2 rounded-xl border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-3 py-2">
              <Sparkles className="h-3.5 w-3.5 text-[var(--accent)]" />
              <div className="leading-tight">
                <p className="font-mono text-[12px] tabular-nums text-[var(--d3-text)]">
                  {credits.used} / {credits.limit >= 999 ? "∞" : credits.limit} used
                </p>
                <p className="font-mono text-[10px] text-[var(--d3-text-3)]">
                  {credits.bonus ? `includes +${credits.bonus} granted today` : "plan allowance today"}
                </p>
              </div>
            </div>
          ) : null}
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

      {pending ? (
        <div className="flex flex-wrap items-center gap-3 rounded-[var(--d3-r)] border border-[var(--accent)]/35 bg-[var(--accent-soft)] px-3.5 py-3">
          <Clock className="h-4 w-4 shrink-0 text-[var(--accent)]" />
          <div className="min-w-0 flex-1">
            <p className="text-[13px] font-medium text-[var(--d3-text)]">
              Request pending · +{pending.amount} AI credits
            </p>
            <p className="mt-0.5 text-[12px] leading-snug text-[var(--d3-text-2)]">{pending.reason}</p>
          </div>
          <span className="rounded-full border border-[var(--accent)]/40 px-2 py-1 font-mono text-[10px] tracking-[0.08em] text-[var(--accent)] uppercase">
            waiting for staff
          </span>
        </div>
      ) : (
        <div className="space-y-3 rounded-[var(--d3-r)] border border-[var(--d3-line)] bg-[var(--d3-surface-2)] p-3.5">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="font-mono text-[10.5px] tracking-[0.08em] text-[var(--d3-text-3)] uppercase">
              credits needed
            </span>
            {PRESETS.map((value) => (
              <button
                key={value}
                type="button"
                onClick={() => setAmount(value)}
                aria-pressed={amount === value}
                className={cn(
                  "rounded-lg border px-2.5 py-1 font-mono text-[11.5px] tabular-nums transition-colors",
                  amount === value
                    ? "border-[var(--accent)]/60 bg-[var(--accent-soft)] text-[var(--accent)]"
                    : "border-[var(--d3-line-2)] text-[var(--d3-text-2)] hover:border-[var(--accent)]/40",
                )}
              >
                +{value}
              </button>
            ))}
            <label className="ml-auto flex items-center gap-1.5 font-mono text-[10.5px] text-[var(--d3-text-3)]">
              custom
              <input
                type="number"
                min={10}
                max={2000}
                step={5}
                value={amount}
                onChange={(event) => setAmount(Math.max(10, Math.min(2000, Number(event.target.value) || 10)))}
                className="h-7 w-[72px] rounded-md border border-[var(--d3-line-2)] bg-[var(--d3-surface)] px-2 text-right font-mono text-[12px] tabular-nums text-[var(--d3-text)] outline-none focus:border-[var(--accent)]/55"
              />
            </label>
          </div>
          <div className="flex flex-col gap-2 sm:flex-row">
            <input
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              maxLength={500}
              placeholder="Why do you need more credits today?"
              aria-label="Reason for AI credit request"
              className="h-9 flex-1 rounded-lg border border-[var(--d3-line-2)] bg-[var(--d3-surface)] px-3 text-[13px] text-[var(--d3-text)] outline-none placeholder:text-[var(--d3-text-3)] focus:border-[var(--accent)]/55"
            />
            <button
              type="button"
              disabled={busy}
              onClick={() => void submit()}
              className="inline-flex h-9 items-center justify-center gap-1.5 rounded-lg bg-gradient-to-b from-[#ffd75e] to-[#f0b90b] px-4 text-[13px] font-semibold text-[#1a1d23] transition-transform hover:-translate-y-px disabled:opacity-50"
            >
              {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
              Request +{amount}
            </button>
          </div>
        </div>
      )}

      {data && data.requests.length > 0 ? (
        <div className="space-y-1.5">
          <p className="font-mono text-[10px] tracking-[0.12em] text-[var(--d3-text-3)] uppercase">Your requests</p>
          <ul className="space-y-1.5">
            {data.requests.slice(0, 5).map((row) => {
              const tone = statusTone(row.status);
              return (
                <li
                  key={row.id}
                  className="flex flex-wrap items-center gap-2 rounded-lg border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-3 py-2 text-[12.5px]"
                >
                  <span
                    className="inline-flex items-center gap-1 rounded-full border px-1.5 py-[1px] font-mono text-[9.5px] tracking-[0.06em] uppercase"
                    style={{ color: tone, borderColor: `color-mix(in srgb, ${tone} 40%, transparent)` }}
                  >
                    {row.status === "pending" ? <Clock className="h-2.5 w-2.5" /> : row.status === "approved" ? <Check className="h-2.5 w-2.5" /> : <X className="h-2.5 w-2.5" />}
                    {row.status}
                  </span>
                  <span className="font-mono text-[12px] tabular-nums text-[var(--d3-text)]">
                    +{row.granted_amount ?? row.amount}
                  </span>
                  <span className="min-w-0 flex-1 truncate text-[12px] text-[var(--d3-text-2)]">{row.reason}</span>
                  {row.admin_note ? (
                    <span className="truncate font-mono text-[10.5px] text-[var(--d3-text-3)]" title={row.admin_note}>
                      note: {row.admin_note}
                    </span>
                  ) : null}
                </li>
              );
            })}
          </ul>
        </div>
      ) : null}
    </Panel>
  );
}
