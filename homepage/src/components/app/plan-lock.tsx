"use client";

/**
 * The paywall, in one place.
 *
 * A locked page shows what the desk would do, which plan opens it and the two
 * buttons that actually change the answer. The API enforces the same rules, so
 * this is the honest face of a real gate — not a curtain over broken data.
 */

import Link from "next/link";
import { ArrowUpRight, Check, Lock, Sparkles } from "lucide-react";

import { usePlan } from "@/lib/use-plan";
import type { PlanFeature } from "@/lib/desk-api";
import { cn } from "@/lib/utils";

const COPY: Record<PlanFeature, { title: string; blurb: string; gains: string[] }> = {
  terminal: {
    title: "Terminal",
    blurb: "Every plan can open the terminal.",
    gains: [],
  },
  chart_analyzer: {
    title: "Chart analyzer",
    blurb: "Upload a chart screenshot and the desk reads it with the same engines it runs live.",
    gains: ["Vision read of your own chart", "3 reads a day on Pro", "Unlimited on Premium"],
  },
  signals: {
    title: "Signals dashboard",
    blurb: "Every published card, its state, its grading and the running track record.",
    gains: ["Full signal history", "Graded outcomes", "Performance and R multiples"],
  },
  news: {
    title: "News desk",
    blurb: "Real headlines and the economic calendar with the blackout windows the engine uses.",
    gains: ["Publisher headlines", "Release calendar", "Pre-news blackout view"],
  },
  backtest: {
    title: "Backtest lab",
    blurb: "Run the desk's own rules over real bars and see what they would have done.",
    gains: ["Rule presets", "Win rate and expectancy", "Trade-by-trade output"],
  },
};

const HEADLINE =
  "mt-4 font-display text-[28px] leading-tight font-extrabold tracking-[-0.02em] text-[#fafafa] sm:text-[32px]";

export function LockedSurface({ feature, compact = false }: { feature: PlanFeature; compact?: boolean }) {
  const { planId } = usePlan();
  const copy = COPY[feature];
  const planName = planId ? planId[0].toUpperCase() + planId.slice(1) : "Free";

  return (
    <div className="relative overflow-hidden rounded-2xl border border-[#fafafa]/[0.14] bg-[#131922]">
      <div
        aria-hidden
        className="pointer-events-none absolute -top-24 -right-16 h-56 w-56 rounded-full bg-gradient-to-br from-gold-400/25 to-transparent blur-2xl"
      />
      <div className={cn("relative", compact ? "p-6" : "px-6 py-10 sm:px-10")}>
        <span className="inline-flex items-center gap-2 rounded-full border border-[#fafafa]/[0.12] bg-[#17171b] px-3 py-1 font-mono text-[12px] tracking-[0.14em] text-[#eec163] uppercase">
          <Lock className="h-3 w-3" />
          {planName} plan
        </span>

        {/* Gated, the page has no other heading, so this one *is* the page title:
            an h2 left the locked page with no visible h1 at all. Inside a page
            that already has its own h1 (compact) it stays a section heading. */}
        {compact ? (
          <h2 className={HEADLINE}>{copy.title} is not in your plan.</h2>
        ) : (
          <h1 className={HEADLINE}>{copy.title} is not in your plan.</h1>
        )}
        <p className="mt-2 max-w-[52ch] text-[15px] leading-relaxed text-[#9aa6b5]">{copy.blurb}</p>

        <ul className="mt-5 grid gap-2 sm:grid-cols-3">
          {copy.gains.map((gain) => (
            <li key={gain} className="flex items-start gap-2 rounded-xl border border-[#fafafa]/[0.08] bg-[#17171b] px-3 py-2.5">
              <Check className="mt-[2px] h-3.5 w-3.5 shrink-0 text-[#0ecb81]" />
              <span className="text-[13px] leading-snug text-[#c3cabf]">{gain}</span>
            </li>
          ))}
        </ul>

        <div className="mt-6 flex flex-wrap items-center gap-2.5">
          <Link
            href="/subscription"
            className="inline-flex items-center gap-2 rounded-xl bg-[var(--ink-solid)] px-4 py-2.5 text-[14px] font-semibold text-[var(--ink-solid-on)] transition-transform hover:-translate-y-[1px]"
          >
            <Sparkles className="h-3.5 w-3.5" />
            See plans — Pro $25 / Premium $50
          </Link>
          <Link
            href="/terminal"
            className="inline-flex items-center gap-1.5 rounded-xl border border-[#fafafa]/[0.14] px-4 py-2.5 text-[14px] font-semibold text-[#c3cabf] transition-colors hover:bg-[#fafafa]/[0.04]"
          >
            Back to the terminal
            <ArrowUpRight className="h-3.5 w-3.5" />
          </Link>
        </div>

        <p className="mt-4 font-mono text-[12px] leading-relaxed tracking-[0.04em] text-[#a1a1aa] uppercase">
          Terminal included on every plan · Free 3 signals/day · Plus 10/day · Pro 25/day + desks · Premium unlimited
        </p>
      </div>
    </div>
  );
}

/** A signed-out visitor is not a customer who refuses to pay: say the real reason. */
function SignInPrompt({ feature }: { feature: PlanFeature }) {
  const copy = COPY[feature];
  return (
    <div className="rounded-2xl border border-[#fafafa]/[0.14] bg-[#131922] px-6 py-10 sm:px-10">
      <span className="inline-flex items-center gap-2 rounded-full border border-[#fafafa]/[0.12] bg-[#17171b] px-3 py-1 font-mono text-[12px] tracking-[0.14em] text-[#eec163] uppercase">
        <Lock className="h-3 w-3" /> signed out
      </span>
      <h1 className={HEADLINE}>Sign in to open the {copy.title.toLowerCase()}.</h1>
      <p className="mt-2 max-w-[52ch] text-[15px] leading-relaxed text-[#9aa6b5]">
        {copy.blurb} Your plan, your usage and your own signals live behind the login.
      </p>
      <Link
        href="/login"
        className="mt-6 inline-flex items-center gap-2 rounded-xl bg-[var(--ink-solid)] px-4 py-2.5 text-[14px] font-semibold text-[var(--ink-solid-on)]"
      >
        <ArrowUpRight className="h-3.5 w-3.5" /> Sign in
      </Link>
    </div>
  );
}

export function PlanGate({ feature, children }: { feature: PlanFeature; children: React.ReactNode }) {
  const { allows, loading, error } = usePlan();

  if (loading) {
    return (
      <div className="space-y-3">
        <div className="h-8 w-48 animate-pulse rounded-lg bg-[#fafafa]/[0.06]" />
        <div className="h-40 animate-pulse rounded-2xl border border-[#fafafa]/[0.08] bg-[#17171b]" />
      </div>
    );
  }

  if (!error && allows(feature)) return <>{children}</>;

  // A 401 is not a paywall. Calling it one sends a signed-out visitor to a pricing
  // page for a problem that logging in solves for free.
  if (error && /401|unauthor|sign in/i.test(error)) return <SignInPrompt feature={feature} />;

  return <LockedSurface feature={feature} />;
}
