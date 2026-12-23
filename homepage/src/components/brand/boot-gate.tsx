"use client";

import { useEffect, useState, type ReactNode } from "react";
import { BOOT_TOTAL_MS, BootLoader, REDUCED_DURATION_MS } from "@/components/brand/boot-loader";

/**
 * Shows the boot screen on every full page load of the workspace, long enough
 * for the four startup stages to land one by one, then reveals the desk.
 * Client-side navigation inside the app does not remount this layout, so the
 * gate never replays while moving between pages.
 */
export function BootGate({ children }: { children: ReactNode }) {
  const [booting, setBooting] = useState(true);

  useEffect(() => {
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const timer = window.setTimeout(
      () => setBooting(false),
      reduced ? REDUCED_DURATION_MS + 100 : BOOT_TOTAL_MS,
    );
    return () => window.clearTimeout(timer);
  }, []);

  if (booting) return <BootLoader />;
  return <>{children}</>;
}
