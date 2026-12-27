"use client";

import { useId } from "react";
import { cn } from "@/lib/utils";

/**
 * SABAY ANALYTICS identity — v5 "quiet gold".
 *
 * A single gilded S drawn on deep ink, framed by a hairline keyline and a
 * measured sheen. No orbit, no seasonal stickers, no noise: the mark has to
 * stay calm at 20px in the rail and at 512px on an app icon, and read as a
 * considered instrument rather than a template logo.
 */

const S_PATH =
  "M44.3 20.6C41.9 15.9 37.3 13.4 31.4 13.4C24.5 13.4 19.6 17.6 19.6 23.3C19.6 29.2 24.7 31.3 32.2 33.4C39.8 35.5 44.6 37.7 44.6 43.1C44.6 48.9 39.4 53.1 31.6 53.1C25.6 53.1 21.1 50.6 18.5 45.8";

function BrandMarkSvg({ id, compact }: { id: string; compact: boolean }) {
  const tile = `${id}-tile`;
  const warm = `${id}-warm`;
  const sheen = `${id}-sheen`;
  const gold = `${id}-gold`;
  const goldHi = `${id}-goldhi`;
  const edge = `${id}-edge`;
  const rim = `${id}-rim`;
  return (
    <svg viewBox="0 0 64 64" width="100%" height="100%" className="block" aria-hidden focusable="false">
      <defs>
        <linearGradient id={tile} x1="10" y1="4" x2="54" y2="62" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="#202c3e" />
          <stop offset="0.5" stopColor="#0e1624" />
          <stop offset="1" stopColor="#070a10" />
        </linearGradient>
        <radialGradient id={warm} cx="0.52" cy="0.52" r="0.62">
          <stop offset="0" stopColor="#f0b90b" stopOpacity="0.16" />
          <stop offset="0.62" stopColor="#f0b90b" stopOpacity="0.03" />
          <stop offset="1" stopColor="#f0b90b" stopOpacity="0" />
        </radialGradient>
        <linearGradient id={sheen} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#ffffff" stopOpacity="0.20" />
          <stop offset="0.38" stopColor="#ffffff" stopOpacity="0" />
        </linearGradient>
        <linearGradient id={gold} x1="22" y1="10" x2="42" y2="57" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="#fff3c4" />
          <stop offset="0.3" stopColor="#ffdc7a" />
          <stop offset="0.62" stopColor="#ecb63c" />
          <stop offset="1" stopColor="#b17b17" />
        </linearGradient>
        <linearGradient id={goldHi} x1="20" y1="12" x2="38" y2="38" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="#fffdf2" stopOpacity="0.9" />
          <stop offset="1" stopColor="#fffdf2" stopOpacity="0" />
        </linearGradient>
        <linearGradient id={edge} x1="4" y1="4" x2="60" y2="60" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="#ffe9ad" stopOpacity="0.40" />
          <stop offset="0.45" stopColor="#ffffff" stopOpacity="0.06" />
          <stop offset="1" stopColor="#ffdd94" stopOpacity="0.14" />
        </linearGradient>
        <linearGradient id={rim} x1="8" y1="8" x2="56" y2="56" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="#ffe7a6" stopOpacity="0.5" />
          <stop offset="0.5" stopColor="#ffe7a6" stopOpacity="0.08" />
          <stop offset="1" stopColor="#ffe7a6" stopOpacity="0.22" />
        </linearGradient>
      </defs>

      {/* tile */}
      <rect x="2" y="2" width="60" height="60" rx="17" fill={`url(#${tile})`} />
      <rect x="2" y="2" width="60" height="60" rx="17" fill={`url(#${warm})`} />

      {/* recessed inner keyline */}
      {compact ? null : (
        <rect
          x="4.6"
          y="4.6"
          width="54.8"
          height="54.8"
          rx="14"
          fill="none"
          stroke={`url(#${rim})`}
          strokeWidth="1"
        />
      )}

      {/* the S: grounding shadow, gilded stroke, top-left light */}
      <path
        d={S_PATH}
        fill="none"
        stroke="#03060b"
        strokeOpacity="0.6"
        strokeWidth={compact ? 9.4 : 8.4}
        strokeLinecap="round"
        transform="translate(0 1.6)"
      />
      <path
        d={S_PATH}
        fill="none"
        stroke={`url(#${gold})`}
        strokeWidth={compact ? 7.6 : 6.6}
        strokeLinecap="round"
      />
      {compact ? null : (
        <path
          d={S_PATH}
          fill="none"
          stroke={`url(#${goldHi})`}
          strokeWidth="1.4"
          strokeLinecap="round"
          transform="translate(-0.7 -0.8)"
          opacity="0.55"
        />
      )}

      {/* glass sheen, outer edge */}
      <rect x="2" y="2" width="60" height="60" rx="17" fill={`url(#${sheen})`} />
      <rect
        x="2.6"
        y="2.6"
        width="58.8"
        height="58.8"
        rx="16.4"
        fill="none"
        stroke={`url(#${edge})`}
        strokeWidth="1.2"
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
  const auto = useId().replace(/[^a-zA-Z0-9_-]/g, "");
  const uid = `sb${id ?? auto}`;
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
        <BrandMarkSvg id={uid} compact={compact} />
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
    "font-display text-[1em] leading-none font-extrabold tracking-[0.005em]",
    tone === "ink" ? "text-[#101b2e]" : "text-ink-50",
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
