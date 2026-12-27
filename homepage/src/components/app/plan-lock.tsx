"use client";

/**
 * The paywall, in one place.
 *
 * A locked page shows what the desk would do, which plan opens it and the two
 * buttons that actually change the answer. The API enforces the same rules, so
 * this is the honest face of a real gate — not a curtain over broken data.
 */

import Link from "next/link";
import { ArrowUpRight, Check, Lock, LogIn, Sparkles } from "lucide-react";

import { usePlan } from "@/lib/use-plan";
import type { PlanFeature } from "@/lib/desk-api";
import { cn } from "@/lib/utils";
import s from "./plan-lock.module.css";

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

/** The cheapest plan that opens each gated surface (see backend FEATURE_PLANS). */
const UNLOCK: Record<PlanFeature, "pro" | null> = {
  terminal: null,
  chart_analyzer: "pro",
  signals: "pro",
  news: "pro",
  backtest: "pro",
};

const LADDER = [
  { id: "free", name: "Free", price: "$0" },
  { id: "plus", name: "Plus", price: "$15" },
  { id: "pro", name: "Pro", price: "$25" },
  { id: "premium", name: "Premium", price: "$50" },
] as const;

const HEADLINE =
  "mt-4 font-display text-[27px] leading-[1.08] font-extrabold tracking-[-0.025em] text-[var(--d3-text)] sm:text-[33px]";

/** Two slow rings around a gold lock — the same "sealed" idea in both lock screens. */
function Emblem({ icon: Icon }: { icon: typeof Lock }) {
  return (
    <div className={s.emblem} aria-hidden>
      <span className={s.emblemRing} />
      <span className={s.emblemRing2} />
      <span className={s.emblemCore}>
        <Icon className="h-[22px] w-[22px]" strokeWidth={2.1} />
      </span>
    </div>
  );
}

function Shell({ children, className }: { children: React.ReactNode; className?: string }) {
  return (
    <section className={cn(s.shell, className)}>
      <div aria-hidden className={s.grid} />
      <div aria-hidden className={s.topLine} />
      {children}
    </section>
  );
}

export function LockedSurface({ feature, compact = false }: { feature: PlanFeature; compact?: boolean }) {
  const { planId } = usePlan();
  const copy = COPY[feature];
  const current = planId ?? "free";
  const currentName = LADDER.find((plan) => plan.id === current)?.name ?? "Free";
  const unlock = UNLOCK[feature];

  return (
    <Shell>
      <div className={cn("relative", compact ? "p-6" : "px-6 py-9 sm:px-10 sm:py-11")}>
        <div className={cn("grid gap-9", !compact && "lg:grid-cols-[minmax(0,1fr)_236px] lg:items-start")}>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2.5">
              <span className="inline-flex items-center gap-2 rounded-full border border-[var(--d3-line-2)] bg-[var(--d3-gold-soft)] px-3 py-1 font-mono text-[11px] tracking-[0.16em] text-[var(--d3-gold)] uppercase">
                <Lock className="h-3 w-3" aria-hidden />
                {currentName} plan
              </span>
              <span className="font-mono text-[11px] tracking-[0.16em] text-[var(--d3-text-3)] uppercase">locked surface</span>
            </div>

            {/* Gated, the page has no other heading, so this one *is* the page title:
                an h2 left the locked page with no visible h1 at all. Inside a page
                that already has its own h1 (compact) it stays a section heading. */}
            {compact ? (
              <h2 className={HEADLINE}>{copy.title} is not in your plan.</h2>
            ) : (
              <h1 className={HEADLINE}>{copy.title} is not in your plan.</h1>
            )}
            <p className="mt-3 max-w-[54ch] text-[15px] leading-relaxed text-[var(--d3-text-2)]">{copy.blurb}</p>

            {copy.gains.length ? (
              <ul className="mt-6 grid gap-2 sm:grid-cols-3">
                {copy.gains.map((gain, index) => (
                  <li
                    key={gain}
                    className="rounded-xl border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-3 py-3 transition-colors hover:border-[var(--d3-line-2)]"
                  >
                    <span className="flex items-center gap-1.5 font-mono text-[11px] tracking-[0.16em] text-[var(--d3-gold)] uppercase">
                      <Check className="h-3 w-3" aria-hidden />
                      0{index + 1}
                    </span>
                    <span className="mt-1.5 block text-[13px] leading-snug text-[var(--d3-text)]">{gain}</span>
                  </li>
                ))}
              </ul>
            ) : null}

            <div className="mt-7 flex flex-wrap items-center gap-2.5">
              <Link href="/dashboard/subscription" className={s.primary}>
                <Sparkles className="h-3.5 w-3.5" aria-hidden />
                {unlock === "pro" ? "Unlock with Pro — $25/mo" : "See plans"}
              </Link>
              <Link href="/dashboard/terminal" className={s.ghost}>
                Back to the terminal
                <ArrowUpRight className="h-3.5 w-3.5" aria-hidden />
              </Link>
            </div>

            <p className="mt-5 font-mono text-[11px] leading-relaxed tracking-[0.06em] text-[var(--d3-text-3)] uppercase">
              Terminal included on every plan · Free 3 signals/day · Plus 10/day · Pro 25/day + desks · Premium unlimited
            </p>
          </div>

          {!compact && unlock ? (
            <aside className="flex flex-col gap-4 rounded-2xl border border-[var(--d3-line)] bg-[var(--d3-surface)] p-4">
              <div className="flex flex-col items-center gap-2 text-center">
                <Emblem icon={Lock} />
                <p className="font-mono text-[11px] tracking-[0.18em] text-[var(--d3-text-3)] uppercase">opens with</p>
                <p className="font-display text-[18px] leading-none font-extrabold tracking-[-0.02em] text-[var(--d3-text)]">
                  Pro <span className="text-[13px] font-semibold text-[var(--d3-gold)]">$25</span>
                  <span className="text-[11px] font-normal text-[var(--d3-text-3)]">/mo</span>
                </p>
              </div>

              <ol className={s.ladder}>
                {LADDER.map((plan) => {
                  const isCurrent = plan.id === current;
                  const isUnlock = plan.id === unlock;
                  return (
                    <li
                      key={plan.id}
                      className={cn(s.rung, isCurrent ? s.rungNow : isUnlock ? s.rungUnlock : undefined)}
                    >
                      <span className={s.rungDot} aria-hidden />
                      <span className={s.rungName}>{plan.name}</span>
                      <span className={s.rungPrice}>{plan.price}</span>
                      {isCurrent ? (
                        <span className={cn(s.rungTag, s.rungTagNow)}>current</span>
                      ) : isUnlock ? (
                        <span className={cn(s.rungTag, s.rungTagUnlock)}>unlocks</span>
                      ) : null}
                    </li>
                  );
                })}
              </ol>

              <p className="font-mono text-[11px] leading-relaxed tracking-[0.05em] text-[var(--d3-text-3)] uppercase">
                Same engines, same risk checks — a plan only opens the desk.
              </p>
            </aside>
          ) : null}
        </div>
      </div>
    </Shell>
  );
}

/** A signed-out visitor is not a customer who refuses to pay: say the real reason. */
function SignInPrompt({ feature }: { feature: PlanFeature }) {
  const copy = COPY[feature];
  return (
    <Shell>
      <div className="relative px-6 py-9 sm:px-10 sm:py-11">
        <div className="flex flex-col gap-7 md:flex-row md:items-center md:justify-between">
          <div className="min-w-0">
            <span className="inline-flex items-center gap-2 rounded-full border border-[var(--d3-line-2)] bg-[var(--d3-gold-soft)] px-3 py-1 font-mono text-[11px] tracking-[0.16em] text-[var(--d3-gold)] uppercase">
              <Lock className="h-3 w-3" aria-hidden />
              signed out
            </span>
            <h1 className={HEADLINE}>Sign in to open the {copy.title.toLowerCase()}.</h1>
            <p className="mt-3 max-w-[54ch] text-[15px] leading-relaxed text-[var(--d3-text-2)]">
              {copy.blurb} Your plan, your usage and your own signals live behind the login.
            </p>
            <div className="mt-6 flex flex-wrap items-center gap-2.5">
              <Link href="/login" className={s.primary}>
                <LogIn className="h-3.5 w-3.5" aria-hidden />
                Sign in
              </Link>
              <Link href="/register" className={s.ghost}>
                Create a free account
                <ArrowUpRight className="h-3.5 w-3.5" aria-hidden />
              </Link>
            </div>
          </div>
          <div className="hidden shrink-0 md:block">
            <Emblem icon={LogIn} />
          </div>
        </div>
      </div>
    </Shell>
  );
}

export function PlanGate({ feature, children }: { feature: PlanFeature; children: React.ReactNode }) {
  const { allows, loading, error } = usePlan();

  if (loading) {
    return (
      <div role="status" aria-label="Checking your plan" className={s.skeleton}>
        <div className={s.skelLine} style={{ width: 118, height: 22 }} />
        <div className="mt-5 space-y-2.5">
          <div className={s.skelLine} style={{ width: "44%", height: 26 }} />
          <div className={s.skelLine} style={{ width: "62%" }} />
        </div>
        <div className="mt-7 grid gap-2 sm:grid-cols-3">
          {[0, 1, 2].map((index) => (
            <div key={index} className="h-16 rounded-xl border border-[var(--d3-line)] bg-[var(--d3-surface-2)]" />
          ))}
        </div>
        <div className="mt-7 flex flex-wrap gap-2.5">
          <div className={s.skelLine} style={{ width: 178, height: 40, borderRadius: 12 }} />
          <div className={s.skelLine} style={{ width: 148, height: 40, borderRadius: 12 }} />
        </div>
      </div>
    );
  }

  if (!error && allows(feature)) return <>{children}</>;

  // A 401 is not a paywall. Calling it one sends a signed-out visitor to a pricing
  // page for a problem that logging in solves for free.
  if (error && /401|unauthor|sign in/i.test(error)) return <SignInPrompt feature={feature} />;

  return <LockedSurface feature={feature} />;
}
