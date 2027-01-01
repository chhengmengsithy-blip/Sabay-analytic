"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import {
  BellRing,
  CandlestickChart,
  ChevronRight,
  CircleUserRound,
  CreditCard,
  Crosshair,
  FileText,
  FlaskConical,
  LayoutDashboard,
  Newspaper,
  Radio,
  ScanLine,
  Settings,
  ShieldAlert,
  ShieldCheck,
  TrendingUp,
} from "lucide-react";
import { cn, formatPrice } from "@/lib/utils";
import { Logo } from "@/components/brand/logo";
import { Menu } from "lucide-react";
import { ThemeToggle } from "@/components/theme/theme-toggle";
import { AccountMenu } from "@/components/app/account-menu";
import { signOut } from "@/lib/sign-out";
import { SYMBOLS } from "@/lib/desk-constants";
import { deskApi, type Me } from "@/lib/desk-api";
import { fmtChange, fmtPrice, useLiveMarket } from "@/lib/market";
import { TickerTape } from "@/components/app/deck";
import { Avatar } from "@/components/app/avatar";
import { WinterToggle } from "@/components/festive/winter-toggle";

const GROUPS = [
  {
    label: "Trade",
    items: [
      { href: "/dashboard", label: "Overview", icon: LayoutDashboard },
      { href: "/dashboard/terminal", label: "Terminal", icon: Crosshair },
      { href: "/dashboard/chart", label: "Chart", icon: CandlestickChart },
      { href: "/dashboard/signals", label: "Signals", icon: Radio },
      { href: "/dashboard/trades", label: "My Trades", icon: FileText },
      { href: "/dashboard/track-record", label: "Track record", icon: TrendingUp },
    ],
  },
  {
    label: "Read the market",
    items: [
      { href: "/dashboard/chart-analyzer", label: "Chart Analyzer", icon: ScanLine },
      { href: "/dashboard/news-signals", label: "News Signals", icon: ShieldAlert },
      { href: "/dashboard/news", label: "News", icon: Newspaper },
    ],
  },
  {
    label: "Account",
    items: [
      { href: "/dashboard/alerts", label: "Alerts", icon: BellRing },
      { href: "/dashboard/backtest", label: "Backtest", icon: FlaskConical },
      { href: "/dashboard/subscription", label: "Subscription", icon: CreditCard },
      { href: "/dashboard/profile", label: "Profile", icon: CircleUserRound },
      { href: "/dashboard/settings", label: "Settings", icon: Settings },
    ],
  },
] as const;

const SECTION_LABELS: Record<string, string> = {
  "/dashboard": "Overview",
  "/dashboard/terminal": "Terminal",
  "/dashboard/chart": "Chart",
  "/dashboard/signals": "Desk feed",
  "/dashboard/trades": "My Trades",
  "/dashboard/track-record": "Track record",
  "/dashboard/chart-analyzer": "Chart analyzer",
  "/dashboard/news-signals": "News signals",
  "/dashboard/news": "News",
  "/dashboard/alerts": "Alerts",
  "/dashboard/backtest": "Backtest",
  "/dashboard/subscription": "Subscription",
  "/dashboard/profile": "Profile",
  "/dashboard/settings": "Settings",
  "/dashboard/admin": "Staff console",
};

function sectionLabel(pathname: string): string {
  // Exact match first, then the longest prefix: "/dashboard/terminal" must not
  // be labelled by its "/dashboard" parent just because it comes first.
  if (SECTION_LABELS[pathname]) return SECTION_LABELS[pathname];
  const key = Object.keys(SECTION_LABELS)
    .filter((href) => pathname.startsWith(`${href}/`))
    .sort((a, b) => b.length - a.length)[0];
  return key ? SECTION_LABELS[key] : "Desk";
}

// The bar a phone actually gets. Signals and Chart were the two pages a reader
// reaches for most often and both were two taps deep inside the drawer, so the
// bar carries every top-level destination and the drawer keeps the rest.
const MOBILE_NAV = [
  { href: "/dashboard", label: "Home", icon: LayoutDashboard },
  { href: "/dashboard/terminal", label: "Terminal", icon: Crosshair },
  { href: "/dashboard/chart", label: "Chart", icon: CandlestickChart },
  { href: "/dashboard/signals", label: "Signals", icon: Radio },
  { href: "/dashboard/news", label: "News", icon: Newspaper },
  { href: "/dashboard/profile", label: "Profile", icon: CircleUserRound },
] as const;

const ADMIN_GROUP = {
  label: "Staff",
  items: [{ href: "/dashboard/admin", label: "Admin console", icon: ShieldCheck }],
} as const;

export function DeskShell({
  children,
  signalsLeft = 0,
  credits = 0,
  plan = "—",
}: {
  children: React.ReactNode;
  signalsLeft?: number;
  credits?: number;
  plan?: string;
}) {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [me, setMe] = useState<Me | null>(null);

  useEffect(() => {
    let alive = true;
    deskApi
      .me()
      .then((data) => {
        if (!alive) return;
        setMe(data);
      })
      .catch(() => {
        /* signed out or the API is down: the rail card renders the signed-out state */
      });
    return () => {
      alive = false;
    };
  }, []);

  // The profile page saves a new logo or display name; the shell fetched /me long
  // ago, so without this the top bar and the account menu would keep showing the
  // old account logo until a full reload.
  useEffect(() => {
    const onProfileUpdated = (event: Event) => {
      const detail = (event as CustomEvent<{ name?: string; avatar?: string | null }>).detail;
      setMe((current) =>
        current
          ? {
              ...current,
              user: {
                ...current.user,
                name: detail.name ?? current.user.name,
                avatar: detail.avatar !== undefined ? detail.avatar : current.user.avatar,
              },
            }
          : current,
      );
    };
    window.addEventListener("sabay:profile-updated", onProfileUpdated);
    return () => window.removeEventListener("sabay:profile-updated", onProfileUpdated);
  }, []);

  const market = useLiveMarket();
  const livePlan = me?.user.plan ?? plan;
  const signalsMax = me?.usage.signals.limit ?? 3;
  const initials = (me?.user.name ?? "·").slice(0, 2).toUpperCase();
  // Staff see the console in their own group; everyone else never learns it exists.
  type NavGroup = { label: string; items: ReadonlyArray<{ href: string; label: string; icon: typeof Settings }> };
  const groups: ReadonlyArray<NavGroup> = me?.plan?.is_admin ? [...GROUPS, ADMIN_GROUP] : GROUPS;

  // Real prices when the feed answers, desk-tape values otherwise — the badge
  // in the top bar says which one you are looking at.
  const tape = SYMBOLS.map((s, i) => {
    const quote = market.quotes[s.id];
    return {
      id: s.id,
      price: quote ? fmtPrice(quote.price, s.digits) : "—",
      change: quote ? quote.change_pct : null,
      tone: s.id.endsWith("USDT") ? ("crypto" as const) : s.id === "XAUUSD" ? ("metal" as const) : ("fx" as const),
    };
  });

  return (
    <div className="deck-ground min-h-dvh text-[#f2f5f9]">
      <div className="relative z-10 flex min-h-dvh md:h-dvh">
        {/* ── rail ─────────────────────────────────────────────── */}
        <aside
          className={cn(
            "deck-rail fixed inset-y-0 left-0 z-40 flex w-[254px] shrink-0 flex-col px-3.5 py-5",
            "transition-transform duration-300 lg:sticky lg:top-0 lg:h-dvh lg:translate-x-0",
            open ? "translate-x-0" : "-translate-x-full",
          )}
        >
          <div className="flex items-center justify-between px-1.5">
            <Link href="/" className="group flex items-center gap-2.5" aria-label="SABAY Analytics home">
              <Logo className="transition-transform duration-300 group-hover:scale-[1.04]" />
              <span className="flex flex-col leading-none">
                <span className="font-display text-[14.5px] font-extrabold tracking-[0.005em] text-[#f2f5f9]">
                  SABAY
                </span>
                <span className="mt-[5px] font-mono text-[11px] font-medium tracking-[0.3em] text-[#f0b90b]/90 uppercase">
                  Analytics
                </span>
              </span>
            </Link>
            <button
              type="button"
              onClick={() => setOpen(false)}
              className="text-[#8d99a6] hover:text-[#d5dbd1] lg:hidden"
              aria-label="Close navigation"
            >
              <ChevronRight className="h-4 w-4 rotate-180" />
            </button>
          </div>

          <nav className="deck-scroll mt-5 flex-1 space-y-4 overflow-y-auto pr-0.5">
            {groups.map((group, gi) => (
              <div key={group.label}>
                {gi > 0 ? <div className="deck-rule mb-3" aria-hidden /> : null}
                <p className="deck-label mb-1.5 px-1.5 text-[12px] tracking-[0.2em]">{group.label}</p>
                <ul className="space-y-[1px]">
                  {group.items.map((item) => {
                    const active = pathname === item.href;
                    const Icon = item.icon;
                    return (
                      <li key={item.href}>
                        <Link
                          href={item.href}
                          onClick={() => setOpen(false)}
                          className={cn("deck-nav-item", active && "is-on")}
                          aria-current={active ? "page" : undefined}
                        >
                          <span className="deck-nav-icon">
                            <Icon
                              strokeWidth={1.75}
                              className={cn(
                                "h-[14px] w-[14px] shrink-0 transition-colors",
                                active ? "text-[#f5c542]" : "text-[#7c8794]",
                              )}
                            />
                          </span>
                          <span className="truncate">{item.label}</span>
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              </div>
            ))}
          </nav>

          {/* The account card: who is at the desk and what the plan allows today.
              It replaces the old "engine live / GMT+7" strip, which repeated the
              same words on every page and earned none of this space. */}
          <div className="mt-4 rounded-xl border border-[#f2f5f9]/[0.09] bg-[#f2f5f9]/[0.02] p-3">
            {me ? (
              <>
                <Link
                  href="/dashboard/profile"
                  onClick={() => setOpen(false)}
                  className="group flex items-center gap-2.5 rounded-lg p-1 transition-colors hover:bg-[#f2f5f9]/[0.05]"
                  title="Open profile"
                >
                  <Avatar
                    preset={me.user.avatar}
                    googlePicture={me.user.google_picture}
                    initials={initials}
                    size={38}
                  />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[13px] font-medium text-[#f2f5f9]">
                      {me.user.name}
                    </span>
                    <span className="block truncate font-mono text-[11px] text-[#7c8794]" title={me.user.email}>
                      {me.user.email}
                    </span>
                  </span>
                  <ChevronRight
                    strokeWidth={1.75}
                    className="h-3.5 w-3.5 shrink-0 text-[#7c8794] transition-transform group-hover:translate-x-0.5"
                  />
                </Link>

                <div className="mt-2.5 border-t border-[#f2f5f9]/[0.08] pt-2.5">
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-[11px] tracking-[0.16em] text-[#7c8794] uppercase">Plan</span>
                    <span className="rounded-full border border-[#f0b90b]/30 bg-[#f0b90b]/10 px-2 py-[2px] font-mono text-[11px] tracking-[0.12em] text-[#f5c542] uppercase">
                      {livePlan}
                    </span>
                  </div>
                  <RailMeter label="Signals" used={me.usage.signals.used} limit={me.usage.signals.limit} />
                  <RailMeter label="Credits" used={me.usage.credits.used} limit={me.usage.credits.limit} />
                </div>

                {/* The drawer is the only navigation a phone gets, so signing out has
                    to be reachable here as well as from the account menu. */}
                <button
                  type="button"
                  onClick={() => void signOut()}
                  className="mt-2.5 flex w-full items-center gap-2 border-t border-[#f2f5f9]/[0.08] pt-2.5 font-mono text-[12px] tracking-[0.06em] text-[#8d99a6] transition-colors hover:text-[#f6465d]"
                >
                  <span aria-hidden className="grid h-[14px] w-[14px] place-items-center">⏻</span>
                  Sign out
                </button>
              </>
            ) : (
              /* Signed out: the card still earns its place by offering the way in. */
              <Link
                href="/login"
                className="flex items-center gap-2.5 rounded-lg p-1 transition-colors hover:bg-[#f2f5f9]/[0.05]"
              >
                <Avatar preset={null} initials={initials} size={38} className="opacity-70" />
                <span className="min-w-0 flex-1">
                  <span className="block text-[13px] font-medium text-[#f2f5f9]">Sign in</span>
                  <span className="block font-mono text-[11px] text-[#7c8794]">to open your desk</span>
                </span>
              </Link>
            )}
          </div>
        </aside>

        {open ? (
          <button
            type="button"
            aria-label="Close navigation overlay"
            onClick={() => setOpen(false)}
            className="fixed inset-0 z-30 bg-[#f2f5f9]/25 backdrop-blur-sm lg:hidden"
          />
        ) : null}

        {/* ── main ─────────────────────────────────────────────── */}
        <div className="flex min-w-0 flex-1 flex-col">
          <header className="deck-topbar sticky top-0 z-20">
            <div className="flex items-center gap-3 px-4 py-2.5 sm:px-6">
              <button
                type="button"
                onClick={() => setOpen(true)}
                className="grid h-9 w-9 place-items-center rounded-[10px] border border-[#f2f5f9]/[0.12] text-[#aab3a7] lg:hidden"
                aria-label="Open navigation"
              >
                <Menu className="h-[18px] w-[18px]" strokeWidth={1.8} />
              </button>

              {/* The header used to repeat four live quotes on every page. Each
                  page already shows its own prices (the workspace cards, the
                  watchlist on the terminal), so the strip was noise: a section
                  label takes its place and leaves the numbers where they belong. */}
              {/* The plan name used to sit here as well as in the rail card and
                  on the plan stat, so "VIP" appeared three times before the
                  reader reached a price. The bar keeps the section only. */}
              <div className="min-w-0 flex-1">
                <span className="flex items-center gap-2 truncate">
                  <span aria-hidden className="h-[3px] w-3.5 shrink-0 rounded-full bg-gradient-to-r from-[#f0b90b] to-[#f0b90b]/30" />
                  <span className="truncate font-mono text-[12px] font-semibold tracking-[0.16em] text-[#f0b90b] uppercase">
                    {sectionLabel(pathname)}
                  </span>
                </span>
              </div>

              <div className="ml-auto flex items-center gap-2 sm:gap-3">
                <ThemeToggle className="h-8 w-8" />

                {pathname === "/dashboard/terminal" ? null : (
                  <Link href="/dashboard/terminal" className="deck-cta max-sm:hidden">
                    <Crosshair className="h-3.5 w-3.5" />
                    Analyze
                  </Link>
                )}

                <AccountMenu
                  email={me?.user.email ?? null}
                  plan={livePlan}
                  initials={initials}
                  avatar={me?.user.avatar ?? null}
                  googlePicture={me?.user.google_picture ?? null}
                  admin={Boolean(me?.plan?.is_admin)}
                />
              </div>
            </div>

            {/* The overview already carries a Market panel with the same six
                quotes, so the global tape repeats every value twice on the one
                screen that has to stay quiet. It stays on the other pages. */}
            {pathname === "/dashboard/terminal" || pathname === "/dashboard" ? null : <TickerTape items={tape} />}
          </header>

          {pathname === "/dashboard/terminal" ? (
            // The terminal is a workstation, not a document: it owns the whole
            // viewport. A max-width and page padding here is what made the chart
            // a small square in the middle of the screen.
            <main className="flex min-h-0 w-full flex-1 flex-col overflow-hidden max-lg:overflow-y-auto max-lg:pb-[86px]">{children}</main>
          ) : (
            <main className="deck-scroll mx-auto flex min-h-0 w-full max-w-[1440px] flex-1 flex-col overflow-y-auto px-4 py-6 pb-28 sm:px-6 sm:py-7 sm:pb-28 lg:pb-7">
              <div key={pathname} className="dash-page-enter flex min-h-0 w-full flex-1 flex-col">
                {children}
              </div>
            </main>
          )}

          {/* the terminal owns the full viewport: a page footer here would be clipped mid-line */}
          <footer
            className={cn(
              "mt-2 border-t border-[#f2f5f9]/[0.07] px-4 py-4 text-[13px] text-[#7c8794] sm:px-6",
              pathname === "/dashboard/terminal" && "hidden",
            )}
          >
            <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-2">
              <span>Illustrative desk. Analysis, not financial advice.</span>
              <span className="inline-flex items-center gap-2 text-[12px] tracking-[0.1em] uppercase">
                Desk v2 · {livePlan}
                <WinterToggle className="ml-1 text-[#9aa6b5]" />
              </span>
            </div>
          </footer>
        </div>
      </div>
      <nav aria-label="Mobile navigation" className="fixed inset-x-3 bottom-3 z-30 lg:hidden">
        <div
          className="mx-auto flex max-w-md items-center justify-between gap-0.5 rounded-2xl border border-[var(--d3-line-2)] bg-[color-mix(in_srgb,var(--d3-surface)_94%,transparent)] px-1.5 pt-1.5 shadow-[0_18px_44px_rgba(0,0,0,0.28)] backdrop-blur-xl"
          style={{ paddingBottom: "calc(0.375rem + env(safe-area-inset-bottom))" }}
        >
          {MOBILE_NAV.map((item) => {
            const active =
              pathname === item.href || (item.href !== "/dashboard" && pathname.startsWith(`${item.href}/`));
            const Icon = item.icon;
            return (
              <Link
                key={item.href}
                href={item.href}
                onClick={() => setOpen(false)}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "relative flex min-w-0 flex-1 flex-col items-center gap-1 rounded-xl px-1 py-2 transition-colors",
                  active ? "bg-[color-mix(in_srgb,var(--d3-text)_6%,transparent)] text-[var(--accent)]" : "text-[var(--d3-text-3)] hover:text-[var(--d3-text-2)]",
                )}
              >
                <Icon className="h-[18px] w-[18px]" strokeWidth={1.8} />
                <span className="whitespace-nowrap text-[11px] leading-none font-medium">{item.label}</span>
                {active ? <span aria-hidden className="absolute top-0 h-[2px] w-5 rounded-full bg-[var(--accent)]" /> : null}
              </Link>
            );
          })}
        </div>
      </nav>
    </div>
  );
}

/** One thin usage bar for the rail card: label, used, and where it stops. */
function RailMeter({ label, used, limit }: { label: string; used: number; limit: number }) {
  // The API signals "no ceiling" with 0, and some premium plans carry a sentinel
  // like 100000. Printing 100000 as if it were a real quota is worse than
  // printing ∞, so anything past a plausible daily cap reads as unlimited.
  const unlimited = limit <= 0 || limit >= 10_000;
  const pct = unlimited ? 0 : Math.min(100, (used / Math.max(1, limit)) * 100);
  return (
    <div className="mt-2">
      <div className="flex items-center justify-between font-mono text-[11px]">
        <span className="tracking-[0.12em] text-[#8d99a6] uppercase">{label}</span>
        <span className="text-[#c2c9d2]">
          {used}
          <span className="text-[#7c8794]"> / {unlimited ? "∞" : limit}</span>
        </span>
      </div>
      <div className="mt-1 h-1 overflow-hidden rounded-full bg-ink-300">
        <div
          className="h-full rounded-full bg-gradient-to-r from-[#f0b90b] to-[#f0b90b]/40"
          style={{ width: `${pct}%` }}
        />
      </div>
    </div>
  );
}
