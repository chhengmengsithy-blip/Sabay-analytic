import Link from "next/link";
import { LockKeyhole } from "lucide-react";
import { AuthForm } from "@/components/auth/auth-form";
import { AuthVisual } from "@/components/auth/auth-visual";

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
      className="auth-dark flex min-h-dvh flex-col bg-[#101013] text-[#f7f8fb]"
      style={{ backgroundColor: "#101013" }}
    >
      <div className="flex flex-1 flex-col lg:grid lg:grid-cols-[1.06fr_0.94fr]">
        <AuthVisual />

        <section className="relative flex min-h-0 flex-col">
          {/* the landing page's grid, inverted for the night field */}
          <div
            aria-hidden
            className="pointer-events-none absolute inset-0"
            style={{
              backgroundImage:
                "linear-gradient(rgba(255,255,255,0.030) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,0.030) 1px, transparent 1px)",
              backgroundSize: "48px 48px",
              maskImage: "radial-gradient(ellipse 75% 60% at 60% 18%, #000 5%, transparent 70%)",
            }}
          />
          <div
            aria-hidden
            className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_60%_45%_at_75%_0%,rgba(198,164,103,0.10),transparent_70%)]"
          />

          <header className="relative flex items-center justify-between gap-4 px-5 pt-5 sm:px-8 lg:pt-7">
            <Link href="/" className="group flex items-center gap-2.5 lg:hidden" aria-label="SABAY Analytics home">
              <img
                src="/brand/sabay-mark-256.png"
                alt=""
                aria-hidden
                width={30}
                height={30}
                className="h-[30px] w-[30px] object-contain"
              />
              <span className="flex flex-col">
                <span className="text-[15px] leading-none font-semibold tracking-[-0.028em] text-[#f7f8fb]">
                  SABAY{" "}
                  <span className="ml-0.5 text-[11px] font-medium tracking-[0.16em] text-[#e3af35] uppercase">
                    Analytics
                  </span>
                </span>
                <span className="mt-1 font-mono text-[8.5px] tracking-[0.2em] text-[#71717a] uppercase">
                  Market analysis desk
                </span>
              </span>
            </Link>

            <Link
              href="/"
              className="group ml-auto inline-flex items-center gap-1.5 rounded-full border border-white/12 bg-white/[0.04] px-3.5 py-1.5 text-[12.5px] font-medium text-[#ccd3db] backdrop-blur transition-colors hover:border-white/25 hover:bg-white/[0.07] hover:text-[#f7f8fb]"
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

          <div className="relative flex flex-1 items-center justify-center px-4 py-5 sm:px-8 lg:py-5">
            <AuthForm initialMode={mode} signedOut={signedOut} />
          </div>

          <div className="relative px-5 pb-4 sm:px-8 lg:pb-5">
            <div className="mx-auto max-w-[26.75rem] border-t border-white/[0.08] pt-3.5">
              <p className="flex flex-wrap items-center justify-center gap-x-2 gap-y-1 font-mono text-[9.5px] tracking-[0.13em] text-[#71717a] uppercase">
                <span className="inline-flex items-center gap-1.5">
                  <LockKeyhole className="h-3 w-3 text-[#25dca0]" aria-hidden />
                  Encrypted
                </span>
                <span aria-hidden className="text-[#3a403e]">·</span>
                <span>HttpOnly session</span>
                <span aria-hidden className="text-[#3a403e]">·</span>
                <span>No card</span>
              </p>
              <p className="mt-2 text-center text-[11px] leading-relaxed text-[#6f7a76]">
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
    <footer className="relative border-t border-white/[0.08] bg-[#181d26]">
      <div className="mx-auto flex w-full max-w-[92rem] flex-col gap-2.5 px-5 py-4 sm:px-8 lg:flex-row lg:items-center lg:justify-between lg:py-3.5">
        <p className="flex flex-wrap items-center gap-x-2.5 gap-y-1 font-mono text-[9px] tracking-[0.14em] text-[#6f7a76] uppercase">
          <span>© {year} SABAY Analytics</span>
          <span aria-hidden className="h-2.5 w-px bg-white/12" />
          <span>Market data by Twelve Data</span>
          <span aria-hidden className="h-2.5 w-px bg-white/12" />
          <span>Analysis, not advice</span>
        </p>

        <nav aria-label="Site" className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-[11.5px] text-[#98a3b0] sm:gap-x-5">
          {FOOTER_LINKS.map((link) => (
            <Link
              key={link.href}
              href={link.href}
              className="transition-colors hover:text-[#f7f8fb]"
            >
              {link.label}
            </Link>
          ))}
        </nav>
      </div>
    </footer>
  );
}
