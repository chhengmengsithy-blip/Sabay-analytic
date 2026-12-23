"use client";

import { useEffect, useId, useState } from "react";
import { LogoMark, Wordmark } from "@/components/brand/logo";

/**
 * Boot screen with a real sense of progress.
 *
 * The App Router gives this component no measurable progress to report, so the
 * counter below is a short, honest startup animation from 0 to 100 while the
 * route resolves. It runs fast, then the workspace replaces the screen.
 *
 * Design: one quiet dark canvas, a warm halo behind the mark, one live price
 * line and a numeric 0-100 progress bar. Nothing else competes for attention.
 */

const PATH =
  "M0 78 C 30 73 48 52 72 54 C 96 56 106 72 132 66 C 156 60 164 36 192 38 C 216 40 226 56 250 48 C 272 41 280 24 306 26 C 328 28 344 18 366 14";

export const BOOT_DURATION_MS = 1100;
export const REDUCED_DURATION_MS = 400;
/** How long the boot screen stays up before the workspace reveals itself. */
export const BOOT_TOTAL_MS = BOOT_DURATION_MS + 200;

export function BootLoader() {
  const [progress, setProgress] = useState(0);
  const uid = useId().replace(/[^a-zA-Z0-9]/g, "");
  const strokeId = `boot-stroke-${uid}`;
  const fillId = `boot-fill-${uid}`;
  const softId = `boot-soft-${uid}`;
  const haloId = `boot-halo-${uid}`;
  const scanId = `boot-scan-${uid}`;
  const clipId = `boot-clip-${uid}`;

  useEffect(() => {
    const reduced = window.matchMedia(
      "(prefers-reduced-motion: reduce)",
    ).matches;
    const duration = reduced ? REDUCED_DURATION_MS : BOOT_DURATION_MS;
    const started = performance.now();

    const tick = () => {
      const t = Math.min(1, (performance.now() - started) / duration);
      // Ease out so the count rises quickly then settles on 100.
      const eased = 1 - Math.pow(1 - t, 2.2);
      setProgress(Math.min(100, Math.round(eased * 100)));
      if (t >= 1) window.clearInterval(timer);
    };

    const timer = window.setInterval(tick, 20);
    tick();
    return () => window.clearInterval(timer);
  }, []);

  const percent = Math.max(0, Math.min(100, progress));
  const done = percent >= 100;

  return (
    <div className="boot">
      <div className="boot-aurora" aria-hidden />
      <div className="boot-grid" aria-hidden />

      <main className="boot-stage">
        <div className="boot-brand" aria-hidden>
          <span className="boot-halo" />
          <span className="boot-ring" />
          <span className="boot-mark">
            <LogoMark size={58} />
          </span>
        </div>

        <Wordmark className="boot-wordmark" size={22} align="center" />
        <p className="boot-tagline">Market intelligence desk</p>

        <div className="boot-visual" aria-hidden>
          <svg viewBox="0 0 380 96" fill="none" role="presentation">
            <defs>
              <linearGradient
                id={strokeId}
                x1="0"
                y1="0"
                x2="366"
                y2="0"
                gradientUnits="userSpaceOnUse"
              >
                <stop stopColor="#e8b23e" stopOpacity="0" />
                <stop offset="0.14" stopColor="#e8b23e" stopOpacity="0.55" />
                <stop offset="0.52" stopColor="#f0c35a" stopOpacity="0.86" />
                <stop offset="1" stopColor="#fff3cf" stopOpacity="1" />
              </linearGradient>
              <linearGradient
                id={fillId}
                x1="0"
                y1="8"
                x2="0"
                y2="96"
                gradientUnits="userSpaceOnUse"
              >
                <stop stopColor="#f0b90b" stopOpacity="0.2" />
                <stop offset="1" stopColor="#f0b90b" stopOpacity="0" />
              </linearGradient>
              <linearGradient id={scanId} x1="0" y1="0" x2="1" y2="0">
                <stop stopColor="#f0b90b" stopOpacity="0" />
                <stop offset="0.5" stopColor="#f6d27a" stopOpacity="0.14" />
                <stop offset="1" stopColor="#f0b90b" stopOpacity="0" />
              </linearGradient>
              <filter id={softId} x="-20%" y="-80%" width="140%" height="260%">
                <feGaussianBlur stdDeviation="3.6" />
              </filter>
              <radialGradient id={haloId} cx="0.5" cy="0.5" r="0.5">
                <stop stopColor="#fff3cf" stopOpacity="0.45" />
                <stop offset="1" stopColor="#fff3cf" stopOpacity="0" />
              </radialGradient>
              <clipPath id={clipId}>
                <rect x="0" y="0" width="380" height="96" />
              </clipPath>
            </defs>

            <g stroke="rgba(255,255,255,0.055)" strokeDasharray="2 6">
              <line x1="8" y1="24" x2="372" y2="24" />
              <line x1="8" y1="48" x2="372" y2="48" />
              <line x1="8" y1="72" x2="372" y2="72" />
            </g>

            <g clipPath={`url(#${clipId})`}>
              <rect
                className="boot-scan"
                x="-90"
                y="0"
                width="90"
                height="96"
                fill={`url(#${scanId})`}
              />
            </g>

            <path
              className="boot-area"
              d={`${PATH} L366 96 L0 96 Z`}
              fill={`url(#${fillId})`}
            />
            <path
              className="boot-line-glow"
              d={PATH}
              pathLength={1}
              stroke="rgba(240,185,11,0.24)"
              strokeWidth="5.5"
              strokeLinecap="round"
              filter={`url(#${softId})`}
            />
            <path
              className="boot-line"
              d={PATH}
              pathLength={1}
              stroke={`url(#${strokeId})`}
              strokeWidth="1.9"
              strokeLinecap="round"
              strokeLinejoin="round"
            />

            <g className="boot-tip">
              <circle cx="366" cy="14" r="14" fill={`url(#${haloId})`} />
              <circle className="boot-ping" cx="366" cy="14" r="7" stroke="#fff3cf" strokeWidth="1" />
              <circle cx="366" cy="14" r="2.4" fill="#fff3cf" />
            </g>
          </svg>
        </div>

        <div className="boot-progress">
          <div className="boot-progress-head">
            <span className="boot-status">
              <span className="boot-status-dot" aria-hidden />
              {done ? "Workspace ready" : "Opening the market desk"}
            </span>
            <span className="boot-percent" aria-hidden>
              <span className="boot-percent-num">{percent}</span>
              <span className="boot-percent-sign">%</span>
            </span>
          </div>

          <div
            className="boot-bar"
            role="progressbar"
            aria-label="Loading the workspace"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={percent}
          >
            <span className="boot-bar-fill" style={{ width: `${percent}%` }}>
              <span className="boot-bar-shine" aria-hidden />
            </span>
          </div>
        </div>

        <span className="sr-only" role="status" aria-live="polite">
          {done ? "Workspace ready" : "Loading the workspace"}
        </span>
      </main>

      <p className="boot-foot" aria-hidden>
        Forex <span>·</span> Crypto <span>·</span> Metals <span>·</span> Energy
      </p>
    </div>
  );
}
