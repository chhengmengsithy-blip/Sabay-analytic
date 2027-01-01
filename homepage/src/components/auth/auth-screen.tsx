import Link from "next/link";
import { LockKeyhole } from "lucide-react";
import { AuthForm } from "@/components/auth/auth-form";
import { AuthVisual } from "@/components/auth/auth-visual";
import { WinterToggle } from "@/components/festive/winter-toggle";
import { LogoMark } from "@/components/brand/logo";

const FOOTER_LINKS = [
  { label: "Features", href: "/features" },
  { label: "Pricing", href: "/pricing" },
  { label: "Contact", href: "/contact" },
  { label: "Terms", href: "/legal/terms" },
  { label: "Privacy", href: "/legal/privacy" },
  { label: "Risk disclosure", href: "/legal/risk" },
];

/**
 * The auth layout, shared by `/login` and `/register`.
 *
 * Night field, like the terminal: the form is the only bright surface on the
 * page. Three bands — the split content area, the security strip under the
 * card, and a full-width footer carrying the legal links. Below `lg` the
 * visual half drops away so the form is reachable without scrolling.
 */
export function AuthScreen({
  mode,
  signedOut = false,
}: {
  mode: "signin" | "signup";
  /** Arrived from Sign out: confirm the session really ended. */
  signedOut?: boolean;
}) {
  return (
    <main
      className="auth-dark relative flex min-h-dvh flex-col overflow-hidden bg-[#090b0f] text-[#f4f1e9]"
      style={{ backgroundColor: "#090b0f" }}
    >
      {/* The night field: a cold wash behind the form, gold at the seam. */}
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0"
        style={{
          background:
            "radial-gradient(55% 48% at 82% 0%, rgba(240,185,11,0.075), transparent 62%), radial-gradient(45% 42% at 100% 100%, rgba(37,220,160,0.05), transparent 65%)",
        }}
      />
      <div className="relative flex flex-1 flex-col lg:grid lg:grid-cols-[1.06fr_0.94fr]">
        <AuthVisual />

        <section className="relative flex min-h-0 flex-col">
          <header className="relative flex items-center justify-between gap-4 px-6 pt-6 sm:px-10 lg:px-12 lg:pt-8">
            <Link href="/" className="group flex items-center gap-2.5 lg:hidden" aria-label="SABAY Analytics home">
              <LogoMark size={32} glow={false} />
              <span className="flex flex-col">
                <span
                  className="text-[22px] leading-none text-[#f6f2e8]"
                  style={{ fontFamily: "var(--font-serif-face), Georgia, serif" }}
                >
                  Sabay{" "}
                  <span
                    className="ml-0.5 align-baseline text-[9px] font-medium tracking-[0.24em] text-[#e9bd4f] uppercase"
                    style={{ fontFamily: "var(--font-mono)" }}
                  >
                    Analytics
                  </span>
                </span>
                <span className="mt-1 font-mono text-[8.5px] tracking-[0.2em] text-[#7c8794] uppercase">
                  Market analysis desk
                </span>
              </span>
            </Link>

            <Link
              href="/"
              className="group ml-auto inline-flex items-center gap-1.5 rounded-full border border-white/15 bg-white/[0.03] px-4 py-2 text-[12px] font-medium text-[#d9d5c9] backdrop-blur-sm transition-colors hover:border-[#e9bd4f]/70 hover:bg-white/[0.06] hover:text-[#f6f2e8]"
            >
              <svg
                viewBox="0 0 16 16"
                aria-hidden
                className="h-3 w-3 transition-transform duration-200 group-hover:-translate-x-0.5"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.5"
                strokeLinecap="round"
                strokeLinejoin="round"
              >
                <path d="M10 3.5 5.5 8l4.5 4.5" />
              </svg>
              Back to the desk
            </Link>
          </header>

          <div className="relative flex flex-1 items-center justify-center px-5 py-8 sm:px-10 lg:px-10 lg:py-6">
            <AuthForm initialMode={mode} signedOut={signedOut} />
          </div>

          <div className="relative px-6 pb-5 sm:px-10 lg:px-12 lg:pb-6">
            <div className="mx-auto max-w-[27.5rem] border-t border-white/[0.08] pt-4">
              <p className="flex flex-wrap items-center justify-center gap-x-2.5 gap-y-1 font-mono text-[10px] tracking-[0.15em] text-[#7f8a97] uppercase">
                <span className="inline-flex items-center gap-1.5">
                  <LockKeyhole className="h-3 w-3 text-[#25dca0]" aria-hidden />
                  Encrypted
                </span>
                <span aria-hidden className="text-[#3a403e]">·</span>
                <span>HttpOnly session</span>
                <span aria-hidden className="text-[#3a403e]">·</span>
                <span>No card</span>
                <span aria-hidden className="text-[#3a403e]">·</span>
              </p>
              <p className="mt-2.5 text-center text-[11.5px] leading-relaxed text-[#7a8592]">
                Need a hand?{" "}
                <a
                  href="mailto:support@sabay-analytics.app"
                  className="whitespace-nowrap text-[#98a3b0] underline decoration-white/20 decoration-1 underline-offset-4 transition-colors hover:text-[#e4e9ef]"
                >
                  support@sabay-analytics.app
                </a>
              </p>
            </div>
          </div>
        </section>
      </div>

      <AuthFooter />
    </main>
  );
}

/** Legal, contact and attribution — the information a sign-in page should not hide. */
function AuthFooter() {
  const year = new Date().getFullYear();

  return (
    <footer className="relative border-t border-white/[0.07] bg-[#0b0e14]/90 backdrop-blur-sm">
      <div className="mx-auto flex w-full max-w-[92rem] flex-col gap-2.5 px-6 py-4 sm:px-10 lg:flex-row lg:items-center lg:justify-between lg:py-4">
        <p className="flex flex-wrap items-center gap-x-2.5 gap-y-1 font-mono text-[9.5px] tracking-[0.15em] text-[#7a8592] uppercase">
          <span>© {year} SABAY Analytics</span>
          <span aria-hidden className="h-2.5 w-px bg-white/12" />
          <span>Market data by Twelve Data</span>
          <span aria-hidden className="h-2.5 w-px bg-white/12" />
          <span>Analysis, not advice</span>
        </p>

        <nav aria-label="Site" className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[12px] text-[#96a1ae] sm:gap-x-5">
          {FOOTER_LINKS.map((link) => (
            <Link
              key={link.href}
              href={link.href}
              className="transition-colors hover:text-[#f7f8fb]"
            >
              {link.label}
            </Link>
          ))}
          <WinterToggle className="text-[#98a3b0]" />
        </nav>
      </div>
    </footer>
  );
}
