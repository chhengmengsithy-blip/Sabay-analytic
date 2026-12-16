import Link from "next/link";
import { ArrowUpRight, Check } from "lucide-react";
import { LogoMark, Wordmark } from "@/components/brand/logo";

/**
 * The left half of the auth screen.
 *
 * Typography only: identity, one promise, and three lines of hard-won trading
 * wisdom that a trader recognises instantly. No sample signal, no carousel —
 * a sign-in page should not pretend to be the product's dashboard.
 */
export function AuthVisual() {
  return (
    <aside className="relative hidden overflow-hidden border-r border-white/[0.07] bg-[#101013] lg:flex lg:flex-col lg:justify-between lg:px-12 lg:py-10 xl:px-16 xl:py-12">
      {/* faint structural rules + one warm bloom, kept quiet under the type */}
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0"
        style={{
          backgroundImage: "linear-gradient(90deg, rgba(255,255,255,0.045) 1px, transparent 1px)",
          backgroundSize: "33.333% 100%",
          maskImage: "linear-gradient(to bottom, transparent, #000 14%, #000 86%, transparent)",
        }}
      />
      <div
        aria-hidden
        className="pointer-events-none absolute -top-48 -right-32 h-[38rem] w-[38rem] rounded-full bg-[radial-gradient(circle,rgba(198,164,103,0.16),transparent_64%)]"
      />
      <div
        aria-hidden
        className="pointer-events-none absolute -bottom-56 -left-24 h-[34rem] w-[34rem] rounded-full bg-[radial-gradient(circle,rgba(90,217,178,0.10),transparent_66%)]"
      />

      <div className="relative flex items-center gap-3">
        <LogoMark size={36} glow={false} />
        <span className="flex flex-col">
          <Wordmark tone="light" className="text-[17px]" />
          <span className="mt-1.5 font-mono text-[10px] tracking-[0.22em] text-[#71717a] uppercase">
            Market analysis desk
          </span>
        </span>
      </div>

      <div className="relative max-w-[34rem] py-10">
        <p className="flex items-center gap-2 font-mono text-[10.5px] tracking-[0.22em] text-[#98a3b0] uppercase">
          <span className="relative flex h-1.5 w-1.5">
            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-jade-500 opacity-50" />
            <span className="relative inline-flex h-1.5 w-1.5 rounded-full bg-jade-500" />
          </span>
          Forex · Gold · Bitcoin · Energy
        </p>

        <h1 className="mt-5 font-display text-[2.35rem] leading-[1.05] font-semibold tracking-[-0.038em] text-[#f7f8fb] xl:text-[2.85rem]">
          Trade the plan,
          <br />
          <span className="text-[#e3af35]">not the feeling.</span>
        </h1>

        <p className="mt-4 max-w-[30rem] text-[14.5px] leading-[1.68] text-[#a6b1bd]">
          Five analysts read the same closed candles. One verdict comes out with its levels
          and its reasoning attached — and every call stays on the record, win or lose.
        </p>

        <TradingWords />
      </div>

      <div className="relative flex flex-col gap-4 border-t border-white/10 pt-4">
        <ul className="flex flex-wrap gap-x-5 gap-y-1.5">
          {["Three graded reads a day", "18 engines · 7 instruments", "Full public record"].map((item) => (
            <li key={item} className="flex items-center gap-1.5 text-[11.5px] text-[#a6b1bd]">
              <Check className="h-3 w-3 shrink-0 text-[#25dca0]" strokeWidth={3.5} aria-hidden />
              {item}
            </li>
          ))}
        </ul>

        <div className="flex items-center gap-5">
          {[
            { label: "Features", href: "/features" },
            { label: "Pricing", href: "/pricing" },
          ].map((link) => (
            <Link
              key={link.href}
              href={link.href}
              className="group inline-flex items-center gap-1 font-mono text-[10px] tracking-[0.16em] text-[#98a3b0] uppercase transition-colors hover:text-[#f7f8fb]"
            >
              {link.label}
              <ArrowUpRight className="h-3 w-3 transition-transform group-hover:-translate-y-0.5" aria-hidden />
            </Link>
          ))}
        </div>
      </div>
    </aside>
  );
}

/** Three rules of the craft, set as type — not as another dashboard card. */
function TradingWords() {
  const words: Array<{ line: string; who: string }> = [
    {
      line: "Risk comes from not knowing what you are doing.",
      who: "Warren Buffett",
    },
    {
      line: "Amateurs ask how much they can make. Professionals ask how much they can lose.",
      who: "Jack Schwager, Market Wizards",
    },
    {
      line: "Cut your losses, cut your losses, cut your losses.",
      who: "Ed Seykota",
    },
  ];

  return (
    <div className="mt-8 border-t border-white/10">
      {words.map((w, i) => (
        <figure key={w.who} className="flex gap-4 border-b border-white/[0.07] py-3.5">
          <span className="mt-[3px] font-mono text-[9.5px] tracking-[0.12em] text-[#c2820a]/70 tabular-nums">
            0{i + 1}
          </span>
          <div>
            <blockquote className="text-[13.5px] leading-[1.55] text-[#e4e9ef]">
              “{w.line}”
            </blockquote>
            <figcaption className="mt-1 font-mono text-[9px] tracking-[0.16em] text-[#6f7a76] uppercase">
              {w.who}
            </figcaption>
          </div>
        </figure>
      ))}
    </div>
  );
}
