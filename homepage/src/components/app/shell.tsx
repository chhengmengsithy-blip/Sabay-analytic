"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  BellRing,
  CandlestickChart,
  ChevronRight,
  Command,
  CreditCard,
  Crosshair,
  FlaskConical,
  LayoutDashboard,
  LogOut,
  Newspaper,
  PanelLeftClose,
  PanelLeftOpen,
  Radio,
  ScanLine,
  Search,
  Settings as SettingsIcon,
  ShieldAlert,
  ShieldCheck,
  X,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { ThemeToggle } from "@/components/theme/theme-toggle";
import { AccountMenu } from "@/components/app/account-menu";
import { signOut } from "@/lib/sign-out";
import { SYMBOLS } from "@/lib/desk-constants";
import { deskApi, type Me } from "@/lib/desk-api";
import { fmtPrice, useLiveMarket } from "@/lib/market";
import { LiveDot, TickerTape } from "@/components/app/deck";

/* ── navigation model ──────────────────────────────────────────────────────
   A dashboard rail: an optional heading per group, leaves with an optional
   badge/shortcut, and parents that expand into children. Parents are containers
   only — every destination is a leaf, so the tree never hides a page behind a
   click that does not navigate.                                              */

type NavLeaf = {
  id: string;
  href: string;
  label: string;
  /** sub-items may stand on the label alone, without a glyph */
  icon?: typeof Search;
  badge?: number | string;
  shortcut?: string;
};

type NavParent = {
  id: string;
  label: string;
  icon: typeof Search;
  children: NavLeaf[];
};

type NavNode = NavLeaf | NavParent;

type NavGroup = { heading?: string; items: NavNode[] };

const isParent = (node: NavNode): node is NavParent => "children" in node;

/** Slug used by the breadcrumb and the active-state test. */
const SECTION_LABELS: Record<string, string> = {
  "/dashboard": "Dashboard",
  "/terminal": "Terminal",
  "/chart": "Chart",
  "/signals": "Signals",
  "/chart-analyzer": "Chart analyzer",
  "/news-signals": "News signals",
  "/news": "News",
  "/alerts": "Alerts",
  "/backtest": "Backtest",
  "/subscription": "Subscription",
  "/settings": "Settings",
  "/admin": "Staff console",
};

function isActive(pathname: string, href: string): boolean {
  return pathname === href || pathname.startsWith(`${href}/`);
}

function sectionLabel(pathname: string): string {
  const key = Object.keys(SECTION_LABELS).find((href) => isActive(pathname, href));
  return key ? SECTION_LABELS[key] : "Desk";
}

/** Rail width is a preference, not a breakpoint: keep the reader's choice. */
const RAIL_KEY = "sabay-rail";

/* ── one row ─────────────────────────────────────────────────────────────── */

function Row({
  icon: Icon,
  label,
  active,
  level = 0,
  badge,
  shortcut,
  expandable,
  expanded,
  onClick,
  href,
}: {
  icon?: typeof Search;
  label: string;
  active?: boolean;
  level?: number;
  badge?: number | string;
  shortcut?: string;
  expandable?: boolean;
  expanded?: boolean;
  onClick?: () => void;
  href?: string;
}) {
  const body = (
    <>
      <span className="flex min-w-0 items-center gap-2.5">
        {Icon ? (
          <Icon
            strokeWidth={1.6}
            className={cn(
              "h-4 w-4 shrink-0 transition-colors",
              active ? "text-[#eec163]" : "text-[#71717a] group-hover:text-[#aab3a7]",
            )}
          />
        ) : null}
        <span className="truncate">{label}</span>
      </span>

      <span className="flex shrink-0 items-center gap-1.5">
        {shortcut ? <kbd className="deck-kbd">{shortcut}</kbd> : null}
        {badge !== undefined && badge !== null ? <span className="deck-count">{badge}</span> : null}
        {expandable ? (
          <ChevronRight
            strokeWidth={2}
            className={cn(
              "h-3.5 w-3.5 text-[#6f7a86] transition-transform duration-200",
              expanded && "rotate-90",
            )}
          />
        ) : null}
      </span>
    </>
  );

  const className = cn("deck-row group", active && "is-on");
  // A row without a glyph is indented by the space the glyph would have taken,
  // so every label keeps one vertical line.
  const style = { paddingLeft: `${level * 12 + 10 + (Icon ? 0 : 26)}px` };

  return href ? (
    <Link href={href} className={className} style={style} aria-current={active ? "page" : undefined} onClick={onClick}>
      {body}
    </Link>
  ) : (
    <button type="button" className={className} style={style} onClick={onClick} aria-expanded={expandable ? expanded : undefined}>
      {body}
    </button>
  );
}

/* ── command palette ─────────────────────────────────────────────────────── */

function Palette({
  entries,
  onClose,
}: {
  entries: NavLeaf[];
  onClose: () => void;
}) {
  const router = useRouter();
  const [query, setQuery] = useState("");
  const [cursor, setCursor] = useState(0);
  const input = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    input.current?.focus();
  }, []);

  const hits = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return entries;
    return entries.filter((e) => e.label.toLowerCase().includes(q));
  }, [entries, query]);

  useEffect(() => setCursor(0), [query]);

  const go = useCallback(
    (entry: NavLeaf | undefined) => {
      if (!entry) return;
      onClose();
      router.push(entry.href);
    },
    [onClose, router],
  );

  return (
    <div className="fixed inset-0 z-[80] flex items-start justify-center bg-black/45 px-4 pt-[12vh] backdrop-blur-sm">
      <button type="button" aria-label="Close search" className="absolute inset-0 cursor-default" onClick={onClose} />
      <div
        role="dialog"
        aria-label="Jump to a page"
        className="deck-palette relative w-full max-w-xl overflow-hidden rounded-xl border border-[#fafafa]/[0.1] shadow-2xl"
        onKeyDown={(event) => {
          if (event.key === "ArrowDown") {
            event.preventDefault();
            setCursor((c) => Math.min(c + 1, hits.length - 1));
          } else if (event.key === "ArrowUp") {
            event.preventDefault();
            setCursor((c) => Math.max(c - 1, 0));
          } else if (event.key === "Enter") {
            event.preventDefault();
            go(hits[cursor]);
          } else if (event.key === "Escape") {
            event.preventDefault();
            onClose();
          }
        }}
      >
        <div className="flex items-center border-b border-[#fafafa]/[0.08] px-4">
          <Search className="mr-3 h-[18px] w-[18px] shrink-0 text-[#71717a]" strokeWidth={1.6} />
          <input
            ref={input}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Jump to a page or tool…"
            className="flex-1 bg-transparent py-4 text-[14px] outline-none"
          />
          <kbd className="deck-kbd hidden sm:inline-flex">ESC</kbd>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close search"
            className="ml-3 rounded-md p-1 text-[#71717a] transition-colors hover:bg-[#fafafa]/[0.06] hover:text-[#fafafa]"
          >
            <X className="h-[18px] w-[18px]" strokeWidth={1.6} />
          </button>
        </div>

        <div className="max-h-[52vh] overflow-y-auto p-2">
          {hits.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-8">
              <Command className="mb-2 h-6 w-6 text-[#6f7a86]/50" strokeWidth={1.6} />
              <p className="text-[13px] font-medium text-[#a1a1aa]">Nothing matches “{query}”</p>
            </div>
          ) : (
            hits.map((entry, i) => (
              <button
                key={entry.id}
                type="button"
                onMouseEnter={() => setCursor(i)}
                onClick={() => go(entry)}
                className={cn(
                  "flex w-full items-center gap-2.5 rounded-md px-2.5 py-2 text-left text-[13px] transition-colors",
                  i === cursor ? "bg-[#e3af35]/[0.12] text-[#fafafa]" : "text-[#aab3a7] hover:bg-[#fafafa]/[0.05]",
                )}
              >
                {entry.icon ? <entry.icon strokeWidth={1.6} className="h-4 w-4 shrink-0 text-[#71717a]" /> : null}
                <span className="truncate">{entry.label}</span>
                <span className="ml-auto font-mono text-[11px] tracking-[0.04em] text-[#6f7a86]">{entry.href}</span>
              </button>
            ))
          )}
        </div>
      </div>
    </div>
  );
}

/* ── shell ───────────────────────────────────────────────────────────────── */

export function DeskShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [me, setMe] = useState<Me | null>(null);
  const [apiUp, setApiUp] = useState<boolean | null>(null);
  const [palette, setPalette] = useState(false);

  useEffect(() => {
    let alive = true;
    deskApi
      .me()
      .then((data) => {
        if (!alive) return;
        setMe(data);
        setApiUp(true);
      })
      .catch(() => {
        if (alive) setApiUp(false);
      });
    return () => {
      alive = false;
    };
  }, []);

  // Restore the rail preference after mount so the server render stays stable.
  useEffect(() => {
    setCollapsed(window.localStorage.getItem(RAIL_KEY) === "collapsed");
  }, []);

  const toggleRail = useCallback(() => {
    setCollapsed((prev) => {
      const next = !prev;
      window.localStorage.setItem(RAIL_KEY, next ? "collapsed" : "open");
      return next;
    });
  }, []);

  // ⌘K / Ctrl-K opens the palette from anywhere in the desk.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPalette((p) => !p);
      }
      if (event.key === "Escape") setPalette(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const market = useLiveMarket();
  const livePlan = me?.user.plan ?? "—";
  const initials = (me?.user.name ?? "RT").slice(0, 2).toUpperCase();
  // A VIP desk has six figures of headroom, so a count there is noise, not a
  // signal: only show a badge a reader can act on.
  const signalsLeft = me?.usage.signals.left;
  const signalsBadge = signalsLeft !== undefined && signalsLeft < 100 ? signalsLeft : undefined;
  const admin = Boolean(me?.plan?.is_admin);

  const groups: NavGroup[] = useMemo(
    () => [
      {
        items: [
          { id: "overview", href: "/dashboard", label: "Overview", icon: LayoutDashboard },
          { id: "terminal", href: "/terminal", label: "Terminal", icon: Crosshair },
          { id: "signals", href: "/signals", label: "Signals", icon: Radio, badge: signalsBadge },
        ],
      },
      {
        heading: "Read the market",
        items: [
          { id: "chart", href: "/chart", label: "Chart", icon: CandlestickChart },
          {
            id: "research",
            label: "Research",
            icon: ScanLine,
            children: [
              { id: "chart-analyzer", href: "/chart-analyzer", label: "Chart analyzer" },
              { id: "news-signals", href: "/news-signals", label: "News signals" },
              { id: "news", href: "/news", label: "News" },
            ],
          },
          { id: "alerts", href: "/alerts", label: "Alerts", icon: BellRing },
        ],
      },
      {
        heading: "Account",
        items: [
          { id: "backtest", href: "/backtest", label: "Backtest", icon: FlaskConical },
          { id: "subscription", href: "/subscription", label: "Subscription", icon: CreditCard },
          { id: "settings", href: "/settings", label: "Settings", icon: SettingsIcon, shortcut: "⌘," },
        ],
      },
      ...(admin
        ? [{ heading: "Staff", items: [{ id: "admin", href: "/admin", label: "Admin console", icon: ShieldCheck }] }]
        : []),
    ],
    [admin, signalsBadge],
  );

  // Everything the palette can reach, including nested children.
  const paletteEntries = useMemo(
    () =>
      groups
        .flatMap((group) => group.items)
        .flatMap((node) => (isParent(node) ? node.children : [node])),
    [groups],
  );

  const tape = SYMBOLS.map((s) => {
    const quote = market.quotes[s.id];
    return {
      id: s.id,
      price: quote ? fmtPrice(quote.price, s.digits) : "—",
      change: quote ? quote.change_pct : null,
      tone: s.id.endsWith("USDT") ? ("crypto" as const) : s.id === "XAUUSD" ? ("metal" as const) : ("fx" as const),
    };
  });

  // any leaf click closes the phone drawer
  const onLeaf = (_leaf: NavLeaf) => setOpen(false);

  return (
    <div className="deck-ground min-h-dvh text-[#fafafa]">
      <div className="relative z-10 flex min-h-dvh md:h-dvh">
        {/* ── rail ─────────────────────────────────────────────────────── */}
        <aside
          className={cn(
            "deck-rail fixed inset-y-0 left-0 z-40 flex w-[260px] shrink-0 flex-col p-3",
            "transition-transform duration-300 md:sticky md:top-0 md:h-dvh md:translate-x-0",
            open ? "translate-x-0" : "-translate-x-full",
            // collapse only exists on desktop; phones always get the drawer
            collapsed && "is-collapsed",
          )}
          aria-hidden={collapsed || undefined}
        >
          {/* Brand lockup. Static on purpose: the plate used to open an account
              menu, which duplicated the avatar menu in the top bar and made the
              logo read as a button. */}
          <div className="mb-4 px-1">
            <img
              src="/brand/sabay-lockup-768.png"
              alt="SABAY Analytics"
              width={132}
              height={108}
              className="h-auto w-[132px] select-none"
              draggable={false}
            />
          </div>

          {/* nav tree */}
          <nav className="deck-scroll mt-1 flex flex-1 flex-col gap-4 overflow-y-auto pr-0.5">
            {groups.map((group, gi) => (
              <div key={group.heading ?? `g${gi}`} className="flex flex-col gap-0.5">
                {group.heading ? <p className="deck-group-label">{group.heading}</p> : null}
                {group.items.map((node) =>
                  isParent(node) ? (
                    <CollapsibleNode key={node.id} node={node} pathname={pathname} onLeaf={onLeaf} />
                  ) : (
                    <Row
                      key={node.id}
                      icon={node.icon}
                      label={node.label}
                      badge={node.badge}
                      shortcut={node.shortcut}
                      href={node.href}
                      active={isActive(pathname, node.href)}
                      onClick={() => onLeaf(node)}
                    />
                  ),
                )}
              </div>
            ))}
          </nav>

          {/* status + sign out, pinned to the bottom of the rail */}
          <div className="mt-auto flex flex-col gap-0.5 border-t border-[#fafafa]/[0.08] pt-3">
            <div className="flex items-center gap-1.5 px-2.5 py-1.5">
              <LiveDot tone={apiUp === false ? "amber" : "jade"} />
              <span className="font-mono text-[11px] tracking-[0.12em] text-[#a1a1aa] uppercase">
                {apiUp === false ? "local data" : apiUp ? "engine live" : "linking"}
              </span>
            </div>
            <div className="md:hidden">
              <ThemeToggle className="h-8 w-8" />
            </div>
            {me ? (
              <button
                type="button"
                onClick={() => void signOut()}
                className="group deck-row text-[13px]"
              >
                <span className="flex items-center gap-2.5">
                  <LogOut strokeWidth={1.6} className="h-4 w-4 text-[#71717a]" />
                  Sign out
                </span>
              </button>
            ) : null}
          </div>
        </aside>

        {open ? (
          <button
            type="button"
            aria-label="Close navigation overlay"
            onClick={() => setOpen(false)}
            className="fixed inset-0 z-30 bg-black/45 backdrop-blur-sm md:hidden"
          />
        ) : null}

        {/* ── main ─────────────────────────────────────────────────────── */}
        <div className="flex min-w-0 flex-1 flex-col">
          <header className="deck-topbar sticky top-0 z-20">
            <div className="flex h-14 items-center justify-between gap-3 px-3 sm:px-4">
              <div className="flex min-w-0 items-center gap-2">
                <button
                  type="button"
                  onClick={() => setOpen(true)}
                  className="deck-icon-btn md:hidden"
                  aria-label="Open navigation"
                >
                  <PanelLeftOpen className="h-[18px] w-[18px]" strokeWidth={1.6} />
                </button>
                <button
                  type="button"
                  onClick={toggleRail}
                  className="deck-icon-btn hidden md:grid"
                  aria-label={collapsed ? "Expand navigation" : "Collapse navigation"}
                  aria-pressed={collapsed}
                >
                  {collapsed ? (
                    <PanelLeftOpen className="h-[18px] w-[18px]" strokeWidth={1.6} />
                  ) : (
                    <PanelLeftClose className="h-[18px] w-[18px]" strokeWidth={1.6} />
                  )}
                </button>

                <span className="deck-ink-3 flex min-w-0 items-center gap-2 text-[13px]">
                  <span className="hidden truncate sm:inline">Desk</span>
                  <span aria-hidden className="deck-ink-4 hidden sm:inline">
                    /
                  </span>
                  <span className="deck-ink-1 truncate font-medium">{sectionLabel(pathname)}</span>
                </span>
              </div>

              <div className="flex items-center gap-2 sm:gap-3">
                <button
                  type="button"
                  onClick={() => setPalette(true)}
                  className="deck-search hidden items-center gap-2 md:flex"
                >
                  <Search className="h-[15px] w-[15px] text-[#71717a]" strokeWidth={1.6} />
                  <span className="text-[13px] text-[#a1a1aa]">Search</span>
                  <kbd className="deck-kbd ml-6">⌘K</kbd>
                </button>
                <button
                  type="button"
                  onClick={() => setPalette(true)}
                  className="deck-icon-btn md:hidden"
                  aria-label="Search the desk"
                >
                  <Search className="h-[18px] w-[18px]" strokeWidth={1.6} />
                </button>

                <ThemeToggle className="h-8 w-8" />

                {pathname === "/terminal" ? null : (
                  <Link href="/terminal" className="deck-cta">
                    <Crosshair className="h-3.5 w-3.5" />
                    Analyze
                  </Link>
                )}

                <AccountMenu
                  email={me?.user.email ?? null}
                  plan={livePlan}
                  initials={initials}
                  admin={admin}
                />
              </div>
            </div>

            {pathname === "/terminal" || pathname === "/dashboard" ? null : <TickerTape items={tape} />}
          </header>

          {pathname === "/terminal" ? (
            <main className="flex min-h-0 w-full flex-1 flex-col overflow-hidden">{children}</main>
          ) : (
            <main className="deck-scroll mx-auto flex min-h-0 w-full max-w-[1440px] flex-1 flex-col overflow-y-auto px-4 py-6 sm:px-6 sm:py-7">
              {children}
            </main>
          )}

          <footer
            className={cn(
              "mt-2 border-t border-[#fafafa]/[0.07] px-4 py-4 text-[13px] text-[#71717a] sm:px-6",
              pathname === "/terminal" && "hidden",
            )}
          >
            <div className="mx-auto flex max-w-[1440px] flex-wrap items-center justify-between gap-2">
              <span>Illustrative desk — analysis, not financial advice.</span>
              <span className="flex items-center gap-2 text-[12px] tracking-[0.12em] uppercase">
                <Activity className="h-3 w-3 text-[#6f7a86]" strokeWidth={1.8} />
                Desk v2 · {livePlan}
              </span>
            </div>
          </footer>
        </div>
      </div>

      {palette ? <Palette entries={paletteEntries} onClose={() => setPalette(false)} /> : null}
    </div>
  );
}

/* A parent row plus its animated child list. It opens automatically when one
   of its children is the current page, so a deep link never hides itself. */
function CollapsibleNode({
  node,
  pathname,
  onLeaf,
}: {
  node: NavParent;
  pathname: string;
  onLeaf: (leaf: NavLeaf) => void;
}) {
  const childActive = node.children.some((child) => isActive(pathname, child.href));
  const [expanded, setExpanded] = useState(childActive);

  useEffect(() => {
    if (childActive) setExpanded(true);
  }, [childActive]);

  return (
    <div className="flex w-full flex-col">
      <Row
        icon={node.icon}
        label={node.label}
        expandable
        expanded={expanded}
        active={childActive && !expanded}
        onClick={() => setExpanded((e) => !e)}
      />
      <div
        className={cn(
          "grid transition-[grid-template-rows,opacity] duration-300 ease-in-out",
          expanded ? "grid-rows-[1fr] opacity-100" : "grid-rows-[0fr] opacity-0",
        )}
      >
        <div className="relative flex min-h-0 flex-col gap-0.5 overflow-hidden">
          <span aria-hidden className="absolute top-0 bottom-0 left-[17px] border-l border-[#fafafa]/[0.08]" />
          {node.children.map((child) => (
            <Row
              key={child.id}
              icon={child.icon}
              label={child.label}
              level={1}
              href={child.href}
              active={isActive(pathname, child.href)}
              onClick={() => onLeaf(child)}
            />
          ))}
        </div>
      </div>
    </div>
  );
}
