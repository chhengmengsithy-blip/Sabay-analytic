"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { CreditCard, LogOut, Settings, ShieldCheck } from "lucide-react";

import { signOut } from "@/lib/sign-out";
import { cn } from "@/lib/utils";

/**
 * The account button in the top bar.
 *
 * It used to be a bare link to /settings, which meant there was no way to sign
 * out of the desk at all — the session cookie simply stayed on the device. The
 * menu now carries the identity, the two account pages, and the one action a
 * shared machine needs.
 */
export function AccountMenu({
  email,
  plan,
  initials,
  admin = false,
}: {
  email: string | null;
  plan: string;
  initials: string;
  admin?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const root = useRef<HTMLDivElement | null>(null);
  const firstItem = useRef<HTMLAnchorElement | null>(null);

  // Close on an outside click or Escape: a menu that traps the pointer over a
  // chart is worse than no menu.
  useEffect(() => {
    if (!open) return;
    const onPointer = (event: MouseEvent) => {
      if (root.current && !root.current.contains(event.target as Node)) setOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onPointer);
    document.addEventListener("keydown", onKey);
    firstItem.current?.focus();
    return () => {
      document.removeEventListener("mousedown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  if (!email) {
    return (
      <Link
        href="/login"
        className="grid h-7 w-7 place-items-center rounded-full border border-[#e3af35]/30 bg-gradient-to-br from-gold-400/25 to-transparent font-mono text-[12px] text-[#eec163]"
        aria-label="Sign in"
        title="Sign in to the desk API"
      >
        {initials}
      </Link>
    );
  }

  return (
    <div ref={root} className="relative">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`Account menu — ${email}`}
        title={`${email} · ${plan}`}
        className={cn(
          "grid h-7 w-7 place-items-center rounded-full border font-mono text-[12px] transition-colors",
          open
            ? "border-[#e3af35]/70 bg-[#e3af35]/15 text-[#eec163]"
            : "border-[#e3af35]/30 bg-gradient-to-br from-gold-400/25 to-transparent text-[#eec163] hover:border-[#e3af35]/60",
        )}
      >
        {initials}
      </button>

      {open ? (
        <div
          role="menu"
          aria-label="Account"
          className="absolute top-[calc(100%+6px)] right-0 z-40 w-[15.5rem] overflow-hidden rounded-xl border border-[#fafafa]/[0.12] bg-[#17171b] shadow-[0_18px_44px_-24px_rgba(0,0,0,0.85)]"
        >
          <div className="border-b border-[#fafafa]/[0.09] px-3 py-2.5">
            <p className="truncate font-mono text-[11px] text-[#c2c9d2]" title={email}>
              {email}
            </p>
            <p className="mt-0.5 font-mono text-[10px] tracking-[0.14em] text-[#e3af35] uppercase">{plan} plan</p>
          </div>

          <div className="p-1">
            <MenuLink href="/settings" onSelect={() => setOpen(false)} ref={firstItem}>
              <Settings className="h-3.5 w-3.5" />
              Settings
            </MenuLink>
            <MenuLink href="/subscription" onSelect={() => setOpen(false)}>
              <CreditCard className="h-3.5 w-3.5" />
              Plan &amp; billing
            </MenuLink>
            {admin ? (
              <MenuLink href="/admin" onSelect={() => setOpen(false)}>
                <ShieldCheck className="h-3.5 w-3.5" />
                Admin console
              </MenuLink>
            ) : null}
          </div>

          <div className="border-t border-[#fafafa]/[0.09] p-1">
            <button
              type="button"
              role="menuitem"
              disabled={busy}
              onClick={() => {
                setBusy(true);
                void signOut();
              }}
              className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left font-mono text-[12px] text-[#f6465d] transition-colors hover:bg-[#f6465d]/10 disabled:opacity-60"
            >
              <LogOut className="h-3.5 w-3.5" />
              {busy ? "Signing out…" : "Sign out"}
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}

function MenuLink({
  href,
  onSelect,
  children,
  ref,
}: {
  href: string;
  onSelect: () => void;
  children: React.ReactNode;
  ref?: React.Ref<HTMLAnchorElement>;
}) {
  return (
    <Link
      ref={ref}
      href={href}
      role="menuitem"
      onClick={onSelect}
      className="flex items-center gap-2 rounded-lg px-2 py-1.5 font-mono text-[12px] text-[#c8d1c4] transition-colors hover:bg-[#fafafa]/[0.06] hover:text-[#fafafa]"
    >
      {children}
    </Link>
  );
}
