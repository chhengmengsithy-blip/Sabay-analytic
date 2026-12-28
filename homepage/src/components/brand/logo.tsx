"use client";

import { cn } from "@/lib/utils";

/**
 * SABAY ANALYTICS identity — v5 "quiet gold".
 *
 * A single gilded S drawn on deep ink, framed by a hairline keyline and a
 * measured sheen. No orbit, no seasonal stickers, no noise: the mark has to
 * stay calm at 20px in the rail and at 512px on an app icon, and read as a
 * considered instrument rather than a template logo.
 */

function BrandMarkSvg() {
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      src="/brand/sabay-mark-512.png"
      alt=""
      aria-hidden
      draggable={false}
      className="block h-full w-full scale-[1.02] select-none object-contain"
    />
  );
}

export function LogoMark({
  size = 32,
  className,
  id,
  glow = true,
}: {
  size?: number;
  className?: string;
  /** Optional stable id prefix; otherwise React's useId is used. */
  id?: string;
  /** Soft radial halo behind the tile (on by default). */
  glow?: boolean;
}) {
  const compact = size <= 36;
  return (
    <span
      style={{ width: size, height: size }}
      className={cn("relative inline-grid shrink-0 place-items-center", className)}
    >
      {glow ? (
        <span
          aria-hidden
          className="pointer-events-none absolute -inset-[16%] rounded-full opacity-80 blur-[12px]"
          style={{
            background:
              "radial-gradient(circle at 50% 50%, rgba(240,185,11,0.26), rgba(232,174,50,0.12) 52%, rgba(232,174,50,0) 72%)",
          }}
        />
      ) : null}
      <span aria-hidden className="relative block h-full w-full">
        <BrandMarkSvg />
      </span>
    </span>
  );
}

export function Wordmark({
  className,
  showSectors = false,
  tone = "light",
  layout = "stack",
  align = "start",
  size,
}: {
  className?: string;
  showSectors?: boolean;
  /** "light" for dark surfaces, "ink" for the cream pages. */
  tone?: "light" | "ink";
  /** "stack" sets ANALYTICS under SABAY; "inline" keeps them on one line. */
  layout?: "stack" | "inline";
  /** Horizontal alignment of the stacked lockup. */
  align?: "start" | "center";
  /** Base font size in px; every part scales in em from here. */
  size?: number;
}) {
  const sabay = cn(
    "font-display bg-clip-text text-[1em] leading-none font-extrabold tracking-[0.005em] text-transparent",
    tone === "ink"
      ? "bg-gradient-to-br from-[#0c1729] via-[#243a5c] to-[#0c1729]"
      : "bg-gradient-to-b from-[#fff7dc] via-[#ffe2a4] to-[#d8a138]",
  );
  const analytics = cn(
    "font-mono text-[0.56em] leading-none font-medium tracking-[0.32em] uppercase",
    tone === "ink" ? "text-[#8a6420]" : "text-gold-300",
  );

  if (layout === "inline") {
    return (
      <span
        className={cn("inline-flex items-baseline leading-none text-[16px]", className)}
        style={size ? { fontSize: size } : undefined}
      >
        <span className={sabay}>SABAY</span>
        <span
          aria-hidden
          className={cn(
            "mx-[0.5em] inline-block h-[0.16em] w-[0.16em] rounded-full",
            tone === "ink" ? "bg-[#8a6420]/60" : "bg-gold-300/75",
          )}
        />
        <span className={analytics}>Analytics</span>
        {showSectors ? <span className="sr-only"> — forex, bitcoin, gold and energy</span> : null}
      </span>
    );
  }

  return (
    <span
      className={cn(
        "inline-flex flex-col leading-none text-[16px]",
        align === "center" ? "items-center text-center" : "items-start",
        className,
      )}
      style={size ? { fontSize: size } : undefined}
    >
      <span className={sabay}>SABAY</span>
      <span className={cn(analytics, "mt-[0.44em]")}>Analytics</span>
      {showSectors ? <span className="sr-only"> — forex, bitcoin, gold and energy</span> : null}
    </span>
  );
}

export function LogoLockup({
  size = 32,
  tagline,
  className,
  showSectors = false,
  tone = "light",
}: {
  size?: number;
  tagline?: string;
  className?: string;
  showSectors?: boolean;
  tone?: "light" | "ink";
}) {
  return (
    <span className={cn("inline-flex items-center gap-3", className)}>
      <LogoMark size={size} />
      <span className="flex flex-col">
        <Wordmark showSectors={showSectors} tone={tone} size={Math.max(15, Math.round(size * 0.5))} />
        {tagline ? (
          <span
            className={cn(
              "mt-1.5 text-[11px] font-medium tracking-[0.18em] uppercase",
              tone === "ink" ? "text-[#6b7686]" : "text-ink-500",
            )}
          >
            {tagline}
          </span>
        ) : null}
      </span>
    </span>
  );
}

export function Logo({
  className,
  size = 32,
  withWordmark = false,
  tone = "light",
}: {
  className?: string;
  size?: number;
  withWordmark?: boolean;
  tone?: "light" | "ink";
}) {
  return (
    <span className={cn("inline-flex items-center gap-3", className)}>
      <LogoMark size={size} />
      {withWordmark ? <Wordmark tone={tone} size={Math.max(15, Math.round(size * 0.5))} /> : null}
    </span>
  );
}
