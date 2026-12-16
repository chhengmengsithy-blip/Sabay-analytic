import Link from "next/link";
import { ArrowRight, ShieldCheck } from "lucide-react";
import { CountUp } from "@/components/marketing/count-up";
import { Kinetic } from "@/components/marketing/kinetic";

/**
 * Closing band.
 *
 * A statement on the left, the product's own facts on the right. The panel
 * rises out of the page as it crosses the fold (see scroll-3d), which is the
 * only motion here: the argument is the design.
 */
export function CtaBand() {
  return (
    <section id="cta" className="mx-auto max-w-7xl scroll-mt-24 px-5 py-20 sm:px-8 sm:py-28">
      <div className="d3-stage">
        <div
          data-d3="plunge"
          className="relative overflow-hidden rounded-[1.6rem] border border-white/[0.10] bg-[linear-gradient(180deg,rgba(255,255,255,0.04),rgba(255,255,255,0.006))]"
        >
          <div
            aria-hidden
            className="pointer-events-none absolute -top-28 -left-20 h-80 w-80 rounded-full bg-[radial-gradient(circle,rgba(240,185,11,0.16),transparent_62%)] blur-2xl"
          />
          <div
            aria-hidden
            className="pointer-events-none absolute inset-x-10 top-0 h-px bg-[linear-gradient(90deg,transparent,rgba(240,185,11,0.5),transparent)]"
          />

          <div className="relative grid gap-10 p-7 sm:p-12 lg:grid-cols-[1.2fr_0.8fr] lg:gap-16 lg:p-14">
            <div>
              <span className="inline-flex items-center gap-3 font-mono text-[12px] tracking-[0.2em] text-ink-500 uppercase">
                <span aria-hidden className="h-px w-7 bg-white/15" />
                Get started
              </span>

              <h2 className="mt-5 font-display text-[2.05rem] leading-[1.06] font-bold tracking-[-0.025em] text-balance text-white sm:text-[2.6rem] lg:text-[2.9rem]">
                <Kinetic
                  lead="Trade with AI and"
                  accent="risk management"
                  tail="to save your account."
                  as="span"
                  step={52}
                />
              </h2>

              <p className="mt-5 max-w-[34rem] text-[16px] leading-[1.7] text-ink-300">
                Open the terminal, press analyze, and read exactly what the engine will — and will not — do. Three
                reads a day are free, which is enough to test the work before you pay for more of it.
              </p>

              <div className="mt-8 flex flex-wrap items-center gap-3">
                <Link
                  href="/register"
                  className="group inline-flex items-center gap-2 rounded-xl bg-white px-6 py-3.5 text-[15px] font-bold text-[#09090b] transition-transform hover:-translate-y-0.5"
                >
                  Create free account
                  <ArrowRight size={15} aria-hidden className="transition-transform group-hover:translate-x-0.5" />
                </Link>
                <Link
                  href="/pricing"
                  className="inline-flex items-center gap-2 rounded-xl border border-white/[0.14] px-6 py-3.5 text-[15px] font-semibold text-ink-100 transition-colors hover:border-white/30 hover:bg-white/[0.04]"
                >
                  Compare plans
                </Link>
              </div>

              <p className="mt-6 flex items-center gap-2 font-mono text-[12px] tracking-[0.08em] text-ink-500 uppercase">
                <ShieldCheck size={12} aria-hidden className="text-jade-400/80" />
                No card for Free · no orders placed · analysis, not advice
              </p>
            </div>

            <dl className="grid grid-cols-2 gap-px self-center overflow-hidden rounded-2xl border border-white/[0.09] bg-white/[0.07]">
              {[
                [3, "", "free reads a day"],
                [18, "", "engines per read"],
                [0, "", "orders executed"],
                [100, "%", "graded afterwards"],
              ].map(([value, suffix, label]) => (
                <div key={String(label)} className="group bg-[#151a22] px-5 py-5 transition-colors hover:bg-[#17171b]">
                  <dd className="font-display text-[28px] leading-none font-semibold tabular-nums text-ink-50 transition-transform duration-300 group-hover:-translate-y-0.5">
                    <CountUp value={Number(value)} suffix={String(suffix)} />
                  </dd>
                  <dt className="mt-2 font-mono text-[12px] tracking-[0.12em] text-ink-500 uppercase">{label}</dt>
                </div>
              ))}
            </dl>
          </div>
        </div>
      </div>
    </section>
  );
}
