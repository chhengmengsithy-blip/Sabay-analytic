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
    <aside className="relative hidden overflow-hidden border-r border-white/[0.06] bg-[#090b10] lg:flex lg:flex-col lg:justify-between lg:px-14 lg:pt-16 lg:pb-16 xl:px-20 xl:pt-20 xl:pb-20">
      {/* Quiet lamp-light: gold from the top-left, a breath of jade bottom-right. */}
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0"
        style={{
          background:
            "radial-gradient(70% 55% at 12% 0%, rgba(233,189,79,0.11), transparent 62%), radial-gradient(55% 45% at 90% 100%, rgba(37,220,160,0.07), transparent 65%)",
        }}
      />

      {/* quiet column rules — a printed page, no glows */}
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 opacity-70"
        style={{
          backgroundImage: "linear-gradient(90deg, rgba(255,255,255,0.035) 1px, transparent 1px)",
          backgroundSize: "25% 100%",
        }}
      />

      <div className="relative flex items-center gap-3.5">
        <LogoMark size={38} glow={false} />
        <span className="flex flex-col">
          <Wordmark tone="light" layout="inline" size={19} />
          <span className="mt-1.5 font-mono text-[10px] tracking-[0.24em] text-[#8a93a0] uppercase">
            Market analysis desk
          </span>
        </span>
      </div>

      <div className="relative max-w-[36rem] py-10">
        <p className="flex items-center gap-2.5 font-mono text-[10.5px] tracking-[0.24em] text-[#a3adba] uppercase">
          <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-[#e9bd4f]" />
          Forex · Gold · Bitcoin · Energy
        </p>

        <h1
          className="mt-6 text-[3.15rem] leading-[0.96] tracking-[-0.02em] text-[#f7f3e9] xl:text-[4.15rem]"
          style={{ fontFamily: "var(--font-serif-face), Georgia, serif", fontWeight: 400 }}
        >
          Trade the plan,
          <br />
          <em className="text-[#e9bd4f]" style={{ fontStyle: "italic" }}>
            not the feeling.
          </em>
        </h1>

        <p className="mt-6 max-w-[31rem] text-[15.5px] leading-[1.75] text-[#aeb8c4]">
          Five analysts read the same closed candles. One verdict comes out with its levels
          and its reasoning attached — and every call stays on the record, win or lose.
        </p>

        <TradingWords />
      </div>

      <div className="relative flex flex-col gap-5 border-t border-white/10 pt-5">
        <ul className="flex flex-wrap gap-x-6 gap-y-2">
          {["Three graded reads a day", "18 engines · 7 instruments", "Full public record"].map((item) => (
            <li key={item} className="flex items-center gap-2 text-[12px] text-[#aeb8c4]">
              <Check className="h-3.5 w-3.5 shrink-0 text-[#25dca0]" strokeWidth={3.5} aria-hidden />
              {item}
            </li>
          ))}
        </ul>

        <div className="flex items-center gap-6">
          {[
            { label: "Features", href: "/features" },
            { label: "Pricing", href: "/pricing" },
          ].map((link) => (
            <Link
              key={link.href}
              href={link.href}
              className="group inline-flex items-center gap-1.5 font-mono text-[10.5px] tracking-[0.18em] text-[#9aa5b3] uppercase transition-colors hover:text-[#f7f8fb]"
            >
              {link.label}
              <ArrowUpRight className="h-3.5 w-3.5 transition-transform group-hover:-translate-y-0.5" aria-hidden />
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
    <div className="mt-10 border-t border-white/10">
      {words.map((w, i) => (
        <figure key={w.who} className="flex gap-4 border-b border-white/[0.07] py-4">
          <span className="mt-1.5 font-mono text-[10px] tracking-[0.14em] text-[#d4a017]/80 tabular-nums">
            0{i + 1}
          </span>
          <div>
            <blockquote
              className="text-[17px] leading-[1.48] text-[#e8ecf1] xl:text-[18px]"
              style={{ fontFamily: "var(--font-serif-face), Georgia, serif" }}
            >
              “{w.line}”
            </blockquote>
            <figcaption className="mt-2 font-mono text-[9.5px] tracking-[0.18em] text-[#8a93a0] uppercase">
              {w.who}
            </figcaption>
          </div>
        </figure>
      ))}
    </div>
  );
}
