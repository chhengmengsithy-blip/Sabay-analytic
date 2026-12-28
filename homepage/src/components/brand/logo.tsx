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
    <svg
      viewBox="0 0 64 64"
      aria-hidden
      focusable="false"
      className="block h-full w-full select-none"
    >
      <defs>
        <linearGradient id="sabay-tile" x1="8" y1="4" x2="56" y2="62" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="#22314b" />
          <stop offset="0.45" stopColor="#0e1828" />
          <stop offset="1" stopColor="#060b14" />
        </linearGradient>
        <linearGradient id="sabay-gold" x1="18" y1="12" x2="46" y2="54" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="#fff6d8" />
          <stop offset="0.32" stopColor="#ffe3a0" />
          <stop offset="0.68" stopColor="#e3ac45" />
          <stop offset="1" stopColor="#a9761a" />
        </linearGradient>
        <linearGradient id="sabay-gold-hi" x1="20" y1="12" x2="38" y2="36" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="#ffffff" stopOpacity="0.85" />
          <stop offset="1" stopColor="#ffffff" stopOpacity="0" />
        </linearGradient>
        <linearGradient id="sabay-rim" x1="8" y1="8" x2="56" y2="56" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="#ffe9b0" stopOpacity="0.85" />
          <stop offset="0.5" stopColor="#ffe9b0" stopOpacity="0.18" />
          <stop offset="1" stopColor="#d99b2a" stopOpacity="0.55" />
        </linearGradient>
        <radialGradient id="sabay-warm" cx="0.5" cy="0.5" r="0.6">
          <stop offset="0" stopColor="#f5bd3c" stopOpacity="0.18" />
          <stop offset="1" stopColor="#f5bd3c" stopOpacity="0" />
        </radialGradient>
      </defs>
      <rect x="2" y="2" width="60" height="60" rx="16" fill="url(#sabay-tile)" />
      <rect x="2" y="2" width="60" height="60" rx="16" fill="url(#sabay-warm)" />
      <rect x="3" y="3" width="58" height="58" rx="15" fill="none" stroke="url(#sabay-rim)" strokeWidth="1.2" />
      <g stroke="url(#sabay-gold)" strokeWidth="2.1" fill="none" strokeLinecap="round" strokeLinejoin="round">
        <path d="M35 43 L40.5 37.5 L44.5 41 L52.5 29.5" />
        <path d="M46.8 29.2 L52.8 29.2 L52.5 35.2" />
      </g>
      <g fill="url(#sabay-gold)" stroke="url(#sabay-gold)" strokeWidth="0.9" strokeLinecap="round" opacity="0.92">
        <line x1="18.2" y1="40.5" x2="18.2" y2="49.2" />
        <rect x="16.8" y="42.6" width="2.8" height="3.8" rx="0.4" />
        <line x1="22.4" y1="38.4" x2="22.4" y2="46.4" />
        <rect x="21" y="40.4" width="2.8" height="3.6" rx="0.4" />
        <line x1="26.4" y1="42" x2="26.4" y2="51" />
        <rect x="25" y="44.2" width="2.8" height="4.2" rx="0.4" />
      </g>
      <path
        d="M44.2 18.6C40.9 14.6 35.6 12.9 29.6 13.6C21.4 14.6 16.8 19.2 17.3 24.6C17.8 30.2 23.4 32.1 31.2 33.7C39.2 35.3 45 37.4 45.4 42.9C45.8 48.9 39.8 52.2 31.6 52.2C25.2 52.2 19.7 49.8 16.6 45.4"
        fill="none"
        stroke="#02050a"
        strokeOpacity="0.55"
        strokeWidth="8"
        strokeLinecap="round"
        transform="translate(0 1.4)"
      />
      <path
        d="M44.2 18.6C40.9 14.6 35.6 12.9 29.6 13.6C21.4 14.6 16.8 19.2 17.3 24.6C17.8 30.2 23.4 32.1 31.2 33.7C39.2 35.3 45 37.4 45.4 42.9C45.8 48.9 39.8 52.2 31.6 52.2C25.2 52.2 19.7 49.8 16.6 45.4"
        fill="none"
        stroke="url(#sabay-gold)"
        strokeWidth="6.3"
        strokeLinecap="round"
      />
      <path
        d="M44.2 18.6C40.9 14.6 35.6 12.9 29.6 13.6C21.4 14.6 16.8 19.2 17.3 24.6C17.8 30.2 23.4 32.1 31.2 33.7C39.2 35.3 45 37.4 45.4 42.9C45.8 48.9 39.8 52.2 31.6 52.2C25.2 52.2 19.7 49.8 16.6 45.4"
        fill="none"
        stroke="url(#sabay-gold-hi)"
        strokeWidth="1.5"
        strokeLinecap="round"
        transform="translate(-0.6 -0.7)"
        opacity="0.65"
      />
    </svg>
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
