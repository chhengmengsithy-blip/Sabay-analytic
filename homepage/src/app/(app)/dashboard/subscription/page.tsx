"use client";

import { useState } from "react";
import Link from "next/link";
import { BadgeCheck, Check, Lock, QrCode, Sparkles } from "lucide-react";

import { ActionError, Async, errorMessage } from "@/components/app/async";
import { CreditRequestPanel } from "@/components/app/credit-request-panel";
import { CopyButton, Field, PageHead, Panel, SectionTitle, Tabs } from "@/components/app/ui";
import { deskApi } from "@/lib/desk-api";
import { clearPlanCache, usePlan } from "@/lib/use-plan";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";
import { GiftIcon } from "@/components/festive/gift";
import s from "./subscription.module.css";

const FEATURE_ROWS: { key: string; label: string; value: (plan: PlanRow) => string }[] = [
  {
    key: "signals",
    label: "Terminal signals / day",
    value: (plan) => (plan.unlimited ? "Unlimited" : String(plan.signals_per_day)),
  },
  {
    key: "analyzer",
    label: "Chart analyzer",
    value: (plan) =>
      plan.analyzer_per_day === 0 ? "Locked" : plan.unlimited ? "Unlimited" : `${plan.analyzer_per_day} / day`,
  },
  { key: "signals_dash", label: "Signals dashboard", value: (plan) => (plan.features.includes("signals") ? "Included" : "Locked") },
  { key: "news", label: "News desk", value: (plan) => (plan.features.includes("news") ? "Included" : "Locked") },
  { key: "backtest", label: "Backtest lab", value: (plan) => (plan.features.includes("backtest") ? "Included" : "Locked") },
];

type PlanRow = NonNullable<ReturnType<typeof useApi<Awaited<ReturnType<typeof deskApi.plans>>>>["data"]>["plans"][number];

export default function SubscriptionPage() {
  const plans = useApi(() => deskApi.plans(), []);
  const billing = useApi(() => deskApi.billingCurrent(), []);
  // The counters the API enforces against — shown here so a plan's limit is
  // visible before a scan is refused, not after.
  const usage = useApi(() => deskApi.usagePlan(), []);
  const plan = usePlan();
  const [cycle, setCycle] = useState<"monthly" | "yearly">("monthly");
  const [selected, setSelected] = useState("pro");
  const [checkout, setCheckout] = useState<{ reference: string; qr: string; amount: number } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [paid, setPaid] = useState(false);

  const currentPlan = plan.planId ?? "free";
  // Narrowed once, so the meters below can read it without null checks.
  const today = usage.data;

  async function startCheckout() {
    setBusy(true);
    setError(null);
    setPaid(false);
    try {
      const chosen = plans.data?.plans.find((row) => row.id === selected);
      const result = await deskApi.checkout(selected, cycle);
      setCheckout({ reference: result.subscription.reference, qr: result.qr.payload, amount: chosen?.price ?? 0 });
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  }

  async function confirmPayment() {
    if (!checkout) return;
    setBusy(true);
    setError(null);
    try {
      await deskApi.confirmPaid(checkout.reference);
      clearPlanCache();
      await plan.reload();
      billing.reload();
      setPaid(true);
      setCheckout(null);
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-5">
      <PageHead
        eyebrow="Billing"
        title="Plans"
        sub="Four plans, one desk. The terminal is on every plan; the analysis desks unlock on Pro and are unlimited on Premium."
        right={
          <Tabs
            tabs={["Monthly", "Yearly −17%"]}
            active={cycle === "monthly" ? "Monthly" : "Yearly −17%"}
            onChange={(label) => setCycle(label === "Monthly" ? "monthly" : "yearly")}
          />
        }
      />

      {/* the season's one offer: yearly takes two months off, no code needed */}
      <section className={s.gift} aria-label="Yearly billing offer">
        <div className="relative flex flex-wrap items-center gap-3 px-4 py-3.5 sm:px-5">
          <span data-winter-item className={s.giftIcon}>
            <GiftIcon className="h-[22px] w-[22px]" />
          </span>
          <div className="min-w-0 flex-1">
            <p className={cn(s.giftEyebrow, "font-mono text-[10.5px] tracking-[0.16em] uppercase")}>
              Seasonal offer
            </p>
            <p className="mt-0.5 text-[14px] leading-snug font-medium text-[var(--text-1)]">
              Yearly billing takes 17% off — two months on us, on any paid plan.
            </p>
          </div>
          <button
            type="button"
            onClick={() => setCycle("yearly")}
            disabled={cycle === "yearly"}
            className={s.giftBtn}
          >
            <Sparkles className="h-3.5 w-3.5" aria-hidden />
            {cycle === "yearly" ? "Yearly selected" : "Switch to yearly"}
          </button>
        </div>
      </section>

      {today ? (
        <Panel className="p-4">
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <h2 className="font-display text-[15px] font-bold tracking-[-0.01em] text-[var(--text-1)]">
              Today on your plan
            </h2>
            <span className="font-mono text-[11px] tracking-[0.1em] text-[var(--text-4)] uppercase">
              {today.plan} · resets at midnight GMT+7
            </span>
          </div>
          <dl className="mt-3 grid gap-3 sm:grid-cols-3">
            {(
              [
                { key: "signals", label: "Terminal signals", row: today.usage.signals },
                { key: "credits", label: "AI credits", row: today.usage.credits },
                { key: "analyzer", label: "Chart analyzer reads", row: today.usage.analyzer },
              ] as const
            ).map((item) => {
              const unlimited = today.unlimited || item.row.limit >= 100_000;
              // A zero limit is not a used-up meter: the plan does not include it.
              const excluded = !unlimited && item.row.limit === 0;
              const share = unlimited || excluded ? 0 : Math.min(1, item.row.used / item.row.limit);
              const spent = !unlimited && !excluded && item.row.left === 0;
              return (
                <div key={item.key}>
                  <div className="flex items-baseline justify-between gap-2">
                    <dt className="font-mono text-[11px] tracking-[0.08em] text-[var(--text-4)] uppercase">{item.label}</dt>
                    <dd className="font-mono text-[12px] tabular-nums text-[var(--text-2)]">
                      {unlimited ? "Unlimited" : excluded ? "Not included" : `${item.row.used} / ${item.row.limit}`}
                    </dd>
                  </div>
                  <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-[color-mix(in_srgb,var(--d3-text)_0.09%,transparent)]" role="presentation">
                    <div
                      className={cn(
                        "h-full rounded-full transition-[width] duration-500",
                        spent ? "bg-[var(--bear)] shadow-[0_0_10px_rgba(246,70,93,.35)]" : "bg-[var(--accent)] shadow-[0_0_10px_rgba(240,185,11,.30)]",
                      )}
                      style={{ width: unlimited && !excluded ? "100%" : `${Math.max(0, share * 100)}%` }}
                    />
                  </div>
                  {spent || excluded ? (
                    <p className="mt-1 font-mono text-[11px] text-[var(--text-4)]">
                      {excluded ? "Upgrade to unlock — " : "Limit reached — "}
                      <Link href="#plans" className="text-[var(--accent)] underline decoration-dotted">
                        choose a plan
                      </Link>
                    </p>
                  ) : null}
                </div>
              );
            })}
          </dl>
        </Panel>
      ) : null}

      <CreditRequestPanel onRequested={() => usage.reload()} />

      <Async query={plans}>
        {(data) => (
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
            {data.plans.map((row) => {
              const active = row.id === selected;
              const isCurrent = row.id === currentPlan;
              const price = cycle === "yearly" && typeof row.yearly === "number" ? row.yearly : row.price;
              return (
                <button
                  key={row.id}
                  type="button"
                  onClick={() => row.price > 0 && setSelected(row.id)}
                  className={cn(
                    s.card,
                    "group relative flex flex-col rounded-2xl border p-4 text-left transition-all",
                    active
                      ? "border-[#f0b90b]/45 bg-[var(--d3-surface-2)] shadow-[0_18px_40px_-32px_rgba(22,23,15,0.5)]"
                      : "border-[color-mix(in_srgb,var(--d3-text)_0.1%,transparent)] bg-[var(--d3-surface-2)] hover:border-[color-mix(in_srgb,var(--d3-text)_0.2%,transparent)]",
                    row.id === "premium" && "bg-[linear-gradient(180deg,rgba(240,185,11,0.09),rgba(240,185,11,0.02))]",
                  )}
                >
                  <div className="flex items-center justify-between">
                    <span className="font-display text-[16px] font-bold tracking-[-0.01em] text-[var(--d3-text)]">{row.name}</span>
                    {isCurrent ? (
                      <span className="rounded-full bg-[#0ecb81]/10 px-2 py-[2px] font-mono text-[11px] tracking-[0.1em] text-[#2fbc92] uppercase">
                        current
                      </span>
                    ) : row.id === "pro" ? (
                      <span className="rounded-full bg-[var(--ink-solid)] px-2 py-[2px] font-mono text-[11px] tracking-[0.1em] text-[var(--ink-solid-on)] uppercase">
                        most popular
                      </span>
                    ) : row.id === "premium" ? (
                      <span className="rounded-full bg-[#f0b90b]/12 px-2 py-[2px] font-mono text-[11px] tracking-[0.1em] text-[var(--accent)] uppercase">
                        unlimited
                      </span>
                    ) : null}
                  </div>

                  <p className="mt-2 font-display text-[30px] leading-none font-extrabold tracking-[-0.03em] text-[var(--d3-text)]">
                    ${price}
                    <span className="ml-1 text-[13px] font-normal text-[var(--d3-text-3)]">/{cycle === "yearly" ? "yr" : "mo"}</span>
                  </p>
                  <p className="mt-1.5 text-[13px] leading-relaxed text-[var(--d3-text-3)]">{row.label}</p>

                  <ul className="mt-3 flex-1 space-y-1.5">
                    {row.highlights.map((line) => {
                      const locked = /locked|not included|stay locked/i.test(line);
                      return (
                        <li
                          key={line}
                          className={cn("flex gap-1.5 text-[13px] leading-snug", locked ? "text-[var(--d3-text-3)]" : "text-[#c3cabf]")}
                        >
                          {locked ? (
                            <Lock className="mt-[2px] h-3 w-3 shrink-0 text-[#a5a79a]" />
                          ) : (
                            <Check className="mt-[2px] h-3 w-3 shrink-0 text-[var(--d3-jade)]" />
                          )}
                          {line}
                        </li>
                      );
                    })}
                  </ul>

                  <span
                    className={cn(
                      "mt-4 inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-[13px] font-semibold",
                      isCurrent
                        ? "border border-[#0ecb81]/30 bg-[#0ecb81]/[0.07] text-[#2fbc92]"
                        : active
                          ? "bg-[var(--ink-solid)] text-[var(--ink-solid-on)]"
                          : "border border-[color-mix(in_srgb,var(--d3-text)_0.14%,transparent)] text-[#c3cabf] group-hover:bg-[color-mix(in_srgb,var(--d3-text)_0.04%,transparent)]",
                    )}
                  >
                    {isCurrent ? (
                      <>
                        <BadgeCheck className="h-3.5 w-3.5" /> Your plan
                      </>
                    ) : row.price === 0 ? (
                      "Included with every account"
                    ) : (
                      <>
                        <Sparkles className="h-3.5 w-3.5" /> Choose {row.name}
                      </>
                    )}
                  </span>
                </button>
              );
            })}
          </div>
        )}
      </Async>

      <Panel className="overflow-hidden p-0">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[640px] border-collapse text-left">
            <thead>
              <tr className="border-b border-[color-mix(in_srgb,var(--d3-text)_0.09%,transparent)]">
                <th className="px-4 py-2.5 font-mono text-[11px] tracking-[0.14em] text-[var(--d3-text-3)] uppercase">What you get</th>
                {[
                  ["Free", 0],
                  ["Plus", 15],
                  ["Pro", 25],
                  ["Premium", 50],
                ].map(([name, price]) => (
                  <th key={String(name)} className="px-3 py-2.5 text-center">
                    <span className="block font-mono text-[11px] tracking-[0.14em] text-[var(--d3-text-3)] uppercase">{name}</span>
                    <span className="block font-mono text-[12px] text-[#c3cabf]">${price}</span>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {plans.data
                ? FEATURE_ROWS.map((row) => (
                    <tr key={row.key} className="border-b border-[color-mix(in_srgb,var(--d3-text)_0.06%,transparent)] last:border-0">
                      <td className="px-4 py-2 text-[13px] text-[#c3cabf]">{row.label}</td>
                      {plans.data!.plans.map((planRow) => (
                        <td key={planRow.id} className="px-3 py-2 text-center">
                          <span
                            className={cn(
                              "font-mono text-[12px]",
                              /locked/i.test(row.value(planRow)) ? "text-[#a6ad9f]" : "text-[var(--d3-text-2)]",
                            )}
                          >
                            {row.value(planRow)}
                          </span>
                        </td>
                      ))}
                    </tr>
                  ))
                : null}
            </tbody>
          </table>
        </div>
      </Panel>

      <div className="grid gap-4 lg:grid-cols-[1fr_360px]">
        <Panel className="space-y-3">
          <SectionTitle>Checkout</SectionTitle>
          <ActionError message={error} />
          {paid ? (
            <p className="flex items-center gap-1.5 rounded-md border border-[#0ecb81]/25 bg-[#0ecb81]/[0.06] px-3 py-2 text-[14px] text-[#2fbc92]">
              <BadgeCheck className="h-3.5 w-3.5" /> Payment confirmed — the plan is active on this account now.
            </p>
          ) : null}
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Selected">
              <div className="rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.12%,transparent)] bg-[var(--d3-surface-2)] px-3 py-2 font-mono text-[14px] text-[var(--d3-text)] capitalize">
                {selected} · {cycle}
              </div>
            </Field>
            <Field label="Reference">
              <div className="rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.12%,transparent)] bg-[var(--d3-surface-2)] px-3 py-2 font-mono text-[14px] text-[var(--d3-text)]">
                {checkout?.reference ?? "—"}
              </div>
            </Field>
          </div>
          <button
            type="button"
            onClick={startCheckout}
            disabled={busy || selected === currentPlan}
            className="w-full rounded-lg bg-gradient-to-b from-[#ffd75e] to-[#f0b90b] px-3 py-2.5 text-[14px] font-semibold text-[#1a1d23] transition-transform hover:-translate-y-px disabled:opacity-40"
          >
            {busy ? "Creating order…" : selected === currentPlan ? "This is already your plan" : `Create ${cycle} order · ${selected}`}
          </button>
          <button
            type="button"
            onClick={confirmPayment}
            disabled={busy || !checkout}
            className="w-full rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.14%,transparent)] px-3 py-2.5 text-[14px] text-[var(--d3-text-2)] hover:border-[#f0b90b]/40 disabled:opacity-40"
          >
            I paid — confirm the order
          </button>
          <p className="text-[13px] leading-relaxed text-[var(--d3-text-3)]">
            The order is stored server-side with a reference; confirming credits the plan to this account only. No card details are
            collected here, and a plan change applies immediately.
          </p>
        </Panel>

        <Panel className="space-y-3">
          <SectionTitle right={<QrCode className="h-3.5 w-3.5 text-[var(--accent)]" />}>KHQR payload</SectionTitle>
          {checkout ? (
            <>
              <pre className="max-h-40 overflow-auto rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.1%,transparent)] bg-[var(--d3-surface-2)] p-2.5 font-mono text-[12px] leading-relaxed text-[var(--d3-text-2)]">
                {checkout.qr}
              </pre>
              <div className="flex justify-between text-[14px]">
                <span className="text-[var(--d3-text-3)]">Amount</span>
                <span className="font-mono text-[var(--d3-text)]">{checkout.amount} USD</span>
              </div>
              <CopyButton text={checkout.qr} label="Copy payload" />
            </>
          ) : (
            <p className="text-[14px] leading-relaxed text-[var(--d3-text-3)]">
              Create an order to receive the KHQR payload from the server. The payload is deterministic for the order reference and is
              what your bank app scans.
            </p>
          )}
        </Panel>
      </div>
    </div>
  );
}
