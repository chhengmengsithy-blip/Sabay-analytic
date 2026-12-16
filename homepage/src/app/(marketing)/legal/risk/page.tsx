import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "Risk disclosure",
  description:
    "Leverage, delayed data and why a confidence score is not a probability of profit.",
};

const RISKS = [
  {
    title: "Leverage cuts both ways",
    body: "FX and CFDs are usually traded with leverage. A small move against a levered position can lose more than the margin you posted. Position sizing is your decision, and the platform never knows your account balance unless you enter it.",
  },
  {
    title: "Public data is delayed or partial",
    body: "Yahoo is a chart feed with no guaranteed delay; Alpaca's free plan is IEX, a minority of US volume; Twelve Data's basic plan is limited by credits. Each of these is labelled on screen. A price that is labelled delayed must not be treated as the current touch price.",
  },
  {
    title: "Futures are not spot",
    body: "The desk labels gold via COMEX front month (GC=F), oil via WTI front month (CL=F) and the Nasdaq-100 via the cash index (^NDX). A futures print carries a basis against spot, and a cash index has no tradable price at all.",
  },
  {
    title: "Confidence is rule agreement",
    body: "When the desk shows a confidence value, it is the share of configured rules that agree — not a win rate and not a probability. A 0.9 agreement score can still lose, and often does in a ranging market.",
  },
  {
    title: "Signals expire",
    body: "A plan has a validity window and an invalidation condition. If price leaves the zone, the plan is dead: it is not to be entered late, widened, or averaged into.",
  },
  {
    title: "No track record is a forecast",
    body: "Past results are computed from closed trades only and say nothing about the next one. The platform publishes its record including the losing trades; it will not publish a win-rate claim without a denominator.",
  },
  {
    title: "Technology risk",
    body: "Providers go down, sockets drop, databases can be lost. Keep your own records of anything that matters, and never rely on a single screen during a live position.",
  },
];

export default function RiskPage() {
  return (
    <div className="mx-auto max-w-3xl px-5 py-16 sm:px-8">
      <p className="font-mono text-[12px] tracking-[0.2em] text-white/45 uppercase">Legal</p>
      <h1 className="mt-3 font-display text-3xl font-bold text-white sm:text-4xl">Risk disclosure</h1>
      <p className="mt-4 text-[16px] leading-relaxed text-white/70">
        Trading can lose money faster than most people expect. This page is the short version of why,
        and where the platform's own limits sit.
      </p>

      <div className="mt-10 space-y-8">
        {RISKS.map((risk) => (
          <section key={risk.title}>
            <h2 className="text-[16px] font-semibold text-white/90">{risk.title}</h2>
            <p className="mt-2 text-[15px] leading-relaxed text-white/65">{risk.body}</p>
          </section>
        ))}
      </div>

      <div className="mt-12 rounded-xl border border-[#e3af35]/30 bg-[#e3af35]/[0.06] p-5">
        <p className="text-[15px] leading-relaxed text-white/75">
          Nothing on this platform is financial advice, and no output is a recommendation to buy or
          sell any instrument. If you are unsure, do not trade — talk to a licensed adviser in your
          jurisdiction.
        </p>
      </div>

      <p className="mt-8 text-[14px] text-white/45">
        Read the{" "}
        <Link href="/legal/terms" className="underline decoration-white/25 hover:text-white/70">
          terms of use
        </Link>{" "}
        as well.
      </p>
    </div>
  );
}
