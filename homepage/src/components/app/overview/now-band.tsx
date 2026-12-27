"use client";

/**
 * The now band — the first thing the desk says when it opens.
 *
 * One ruled sheet, three cells:
 *
 *   1. the session clock  — which venues are quoting right now and where the
 *      current UTC hour sits in their day, drawn as a 24-slot hour strip;
 *   2. next high-impact   — the next release on the economic calendar with a
 *      live countdown, the forecast and the prior print;
 *   3. your day           — the plan and today's two quota meters.
 *
 * Everything time-shaped reads from one ticking clock, and the strip is drawn
 * from a fixed rule about venue hours in UTC rather than from a quote that
 * happens to have moved — so the picture and the label beside it cannot
 * disagree. Server render has no clock: cells show an empty state until mount,
 * which is also what stops a hydration mismatch.
 */

import { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowUpRight, CalendarClock } from "lucide-react";

import { Meter } from "@/components/app/ui";
import { deskApi, type HighImpactBoard, type HighImpactEvent, type Me } from "@/lib/desk-api";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

/* ── clock ─────────────────────────────────────────────────────────── */

function useNow(intervalMs = 1000): Date | null {
  const [now, setNow] = useState<Date | null>(null);
  useEffect(() => {
    setNow(new Date());
    const id = window.setInterval(() => setNow(new Date()), intervalMs);
    return () => window.clearInterval(id);
  }, [intervalMs]);
  return now;
}

const pad = (n: number) => String(n).padStart(2, "0");

function clockUtc(now: Date | null): string {
  if (!now) return "--:--:--";
  return `${pad(now.getUTCHours())}:${pad(now.getUTCMinutes())}:${pad(now.getUTCSeconds())}`;
}

function clockLocal(now: Date | null): string {
  if (!now) return "your clock —";
  const time = `${pad(now.getHours())}:${pad(now.getMinutes())}`;
  const off = -now.getTimezoneOffset();
  const sign = off >= 0 ? "+" : "−";
  const h = Math.floor(Math.abs(off) / 60);
  const m = Math.abs(off) % 60;
  return `your clock ${time} GMT${sign}${h}${m ? `:${pad(m)}` : ""}`;
}

/* ── venue hours (UTC) ─────────────────────────────────────────────── */

type Kind = "crypto" | "fx" | "cme";

type Venue = {
  name: string;
  pairs: string;
  kind: Kind;
  /** One hue per venue family, matching the coverage cards on the landing. */
  tone: string;
};

const VENUES: Venue[] = [
  { name: "Bitcoin", pairs: "BTCUSDT · ETHUSDT", kind: "crypto", tone: "#d98a2f" },
  { name: "Gold", pairs: "XAUUSD", kind: "cme", tone: "var(--accent)" },
  { name: "Forex", pairs: "EURUSD · GBPUSD", kind: "fx", tone: "var(--info)" },
  { name: "Energy", pairs: "USO · WTI", kind: "cme", tone: "#4b9c7d" },
];

/**
 * Is a venue quoting at this UTC day (0 = Sunday) and hour?
 *
 * These are the venue hours themselves, not a guess from price movement.
 * Crypto never closes. FX runs from Sunday 21:00 to Friday 21:00 UTC and is
 * treated as 24/5 inside that window. Metals and energy run Sunday 22:00 to
 * Friday 21:00 with the CME's daily 21:00–22:00 break. DST moves the New York
 * close in wall-clock terms but never in UTC, so the rule stays fixed.
 */
function isOpenAt(kind: Kind, day: number, hour: number): boolean {
  if (kind === "crypto") return true;
  if (day === 6) return false; // Saturday
  if (day === 5 && hour >= 21) return false; // Friday close
  if (day === 0 && hour < (kind === "fx" ? 21 : 22)) return false; // Sunday reopen
  if (kind === "cme" && hour === 21) return false; // daily break
  return true;
}

/* ── cell: session clock ───────────────────────────────────────────── */

function SessionClock({ now }: { now: Date | null }) {
  const day = now ? now.getUTCDay() : 3;
  const hour = now ? now.getUTCHours() : -1;

  return (
    <div className="flex h-full flex-col gap-4 p-5 sm:p-6">
      <div className="flex items-start justify-between gap-3">
        <p className="d3-label pt-1 text-[11px]">Session clock</p>
        <p className="text-right leading-none">
          <span className="block font-mono text-[20px] font-semibold tracking-[0.01em] tabular-nums text-[var(--d3-text)]">
            {clockUtc(now)}
            <span className="ml-1.5 font-mono text-[11px] font-normal tracking-[0.14em] text-[var(--d3-text-3)]">UTC</span>
          </span>
          <span className="mt-1.5 block font-mono text-[11px] text-[var(--d3-text-3)]">{clockLocal(now)}</span>
        </p>
      </div>

      <div className="flex flex-col gap-2">
        {VENUES.map((venue) => {
          const open = now ? isOpenAt(venue.kind, day, hour) : null;
          return (
            <div key={venue.name} className="flex items-center gap-3">
              <span className="flex w-[6.75rem] shrink-0 items-center gap-2 sm:w-[8.25rem]">
                <span
                  aria-hidden
                  className="h-1.5 w-1.5 shrink-0 rounded-full transition-colors"
                  style={{
                    background: open ? venue.tone : "transparent",
                    boxShadow: open === false ? "inset 0 0 0 1px var(--d3-line-2)" : undefined,
                  }}
                />
                <span className="min-w-0">
                  <span className="block truncate text-[13px] leading-tight font-medium text-[var(--d3-text)]">
                    {venue.name}
                  </span>
                  <span className="mt-0.5 hidden truncate font-mono text-[11px] leading-none text-[var(--d3-text-3)] sm:block">
                    {venue.pairs}
                  </span>
                </span>
              </span>

              {/* One slot per hour of the UTC day. Lit while the venue quotes,
                  hollow while it is shut; the hour we are in burns brighter, so
                  the strip has a playhead without drawing a second line. */}
              <span aria-hidden className="flex h-[13px] min-w-0 flex-1 items-stretch gap-[2px]">
                {Array.from({ length: 24 }, (_, h) => {
                  const slotOpen = now ? isOpenAt(venue.kind, day, h) : false;
                  const current = h === hour;
                  return (
                    <span
                      key={h}
                      className="flex-1 rounded-[1px] transition-[background-color,opacity] duration-500"
                      style={{
                        background: slotOpen ? venue.tone : "transparent",
                        opacity: slotOpen ? (current ? 1 : 0.4) : 1,
                        boxShadow: slotOpen ? undefined : "inset 0 0 0 1px var(--d3-line-2)",
                      }}
                    />
                  );
                })}
              </span>

              <span
                className={cn(
                  "w-[3.4rem] shrink-0 text-right font-mono text-[11px] tracking-[0.08em] uppercase",
                  open ? "text-[var(--d3-text-2)]" : "text-[var(--d3-text-3)]",
                )}
              >
                {open === null ? "—" : open ? "open" : "closed"}
              </span>
            </div>
          );
        })}

        {/* The scale under the strips says which clock they are on. */}
        <div aria-hidden className="flex items-center gap-3 pt-0.5">
          <span className="w-[6.75rem] shrink-0 sm:w-[8.25rem]" />
          <span className="flex flex-1 justify-between font-mono text-[11px] tracking-[0.08em] text-[var(--d3-text-3)]">
            <span>00</span>
            <span>06</span>
            <span>12</span>
            <span>18</span>
            <span>24</span>
          </span>
          <span className="w-[3.4rem] shrink-0" />
        </div>
      </div>

      <p className="mt-auto font-mono text-[11px] text-[var(--d3-text-3)]">venue hours · UTC</p>
    </div>
  );
}

/* ── cell: next high-impact event ──────────────────────────────────── */

/** "in 28 min", "in 3 h 10 min", "in 2 d 4 h" — coarse on purpose. */
function countdown(ms: number): string {
  const minutes = Math.round(ms / 60_000);
  if (minutes < 1) return "any minute";
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  if (hours < 24) return rest ? `${hours} h ${rest} min` : `${hours} h`;
  return `${Math.floor(hours / 24)} d ${hours % 24} h`;
}

function NextEvent({ board, now }: { board: HighImpactBoard | null; now: Date | null }) {
  const event: HighImpactEvent | null = board?.focus ?? board?.next ?? board?.events?.[0] ?? null;
  const delta = event && now ? event.release_at - now.getTime() : null;

  return (
    <div className="flex h-full flex-col gap-3 p-5 sm:p-6">
      <div className="flex items-center justify-between gap-3">
        <p className="d3-label text-[11px]">Next high-impact</p>
        <CalendarClock aria-hidden className="h-3.5 w-3.5 text-[var(--d3-text-3)]" />
      </div>

      {event ? (
        <>
          <div className="min-w-0">
            <p className="line-clamp-2 text-[15px] leading-snug font-semibold text-[var(--d3-text)]" title={event.title}>
              {event.title}
            </p>
            <p className="mt-1.5 text-[12px] text-[var(--d3-text-3)]">
              {event.country} · {event.when_kh} <span className="text-[var(--d3-text-3)]">GMT+7</span>
            </p>
            {event.symbols.length > 0 ? (
              <p className="mt-2.5 flex flex-wrap gap-1">
                {event.symbols.slice(0, 6).map((symbol) => (
                  <span
                    key={symbol}
                    className="rounded-[4px] border border-[var(--d3-line)] px-1.5 py-[1px] font-mono text-[11px] leading-[1.5] text-[var(--d3-text-3)]"
                  >
                    {symbol}
                  </span>
                ))}
                {event.symbols.length > 6 ? (
                  <span className="px-1 py-[1px] font-mono text-[11px] text-[var(--d3-text-3)]">
                    +{event.symbols.length - 6}
                  </span>
                ) : null}
              </p>
            ) : null}
          </div>

          <div className="mt-1">
            <p className="font-display text-[24px] leading-none font-bold tracking-[-0.02em] text-[var(--d3-text)]">
              {delta === null ? (
                event.clock_kh
              ) : delta > 0 ? (
                <>
                  <span className="text-[13px] font-medium tracking-normal text-[var(--d3-text-3)]">in </span>
                  {countdown(delta)}
                </>
              ) : (
                <span className="text-[var(--d3-text-2)]">released</span>
              )}
            </p>
            <p className="mt-2.5 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[11px] text-[var(--d3-text-3)]">
              {event.forecast ? (
                <span>
                  forecast <span className="text-[var(--d3-text-2)]">{event.forecast}{event.unit}</span>
                </span>
              ) : null}
              {event.previous ? (
                <span>
                  prior <span className="text-[var(--d3-text-2)]">{event.previous}{event.unit}</span>
                </span>
              ) : null}
              {event.actual ? (
                <span>
                  actual <span className="text-[var(--d3-text)]">{event.actual}{event.unit}</span>
                </span>
              ) : null}
              {!event.forecast && !event.previous && !event.actual ? (
                <span>no forecast on the board</span>
              ) : null}
            </p>
          </div>

          {board ? (
            <p className="mt-auto border-t border-[var(--d3-line)] pt-3 text-[11.5px] leading-relaxed text-[var(--d3-text-3)]">
              The desk opens a read on this release {board.window.before_minutes} min before the print and keeps
              it {board.window.after_minutes} min after.
            </p>
          ) : null}
        </>
      ) : (
        <p className="max-w-[34ch] text-[13px] leading-relaxed text-[var(--d3-text-3)]">
          {board
            ? "Nothing high-impact left on the board for today. The desk keeps reading."
            : "The economic calendar has not answered yet."}
        </p>
      )}
    </div>
  );
}

/* ── cell: your day ────────────────────────────────────────────────── */

function QuotaRow({ label, used, limit, left }: { label: string; used: number; limit: number; left: number }) {
  // 100000 is the column's "no ceiling" sentinel: printing it as a real quota
  // is worse than printing an infinity sign.
  const unlimited = limit >= 10_000;
  return (
    <div>
      <div className="flex items-baseline justify-between gap-2">
        <span className="text-[13px] text-[var(--d3-text-2)]">{label}</span>
        <span className="font-mono text-[12px] tabular-nums text-[var(--d3-text)]">
          {limit === 0 ? (
            <span className="text-[var(--d3-text-3)]">not on this plan</span>
          ) : (
            <>
              {used.toLocaleString("en-US")}
              <span className="text-[var(--d3-text-3)]">
                {" / "}
                {unlimited ? "∞" : limit.toLocaleString("en-US")}
              </span>
            </>
          )}
        </span>
      </div>
      {limit > 0 && !unlimited ? (
        <div className="mt-2">
          <Meter value={used} max={limit} tone={left === 0 ? "bear" : "gold"} />
        </div>
      ) : null}
    </div>
  );
}

function YourDay({ me }: { me: Me | null }) {
  const plan = me?.user.plan ?? null;
  return (
    <div className="flex h-full flex-col gap-4 p-5 sm:p-6">
      <div className="flex items-center justify-between gap-3">
        <p className="d3-label text-[11px]">Your day</p>
        {plan ? (
          <span className="rounded-full border border-[var(--accent)]/40 bg-[var(--accent-soft)] px-2 py-[2px] font-mono text-[11px] font-semibold tracking-[0.14em] text-[var(--accent)] uppercase">
            {plan}
          </span>
        ) : null}
      </div>

      {me ? (
        <>
          <div className="flex flex-col gap-3.5">
            <QuotaRow label="Analyzer reads" {...me.usage.analyzer} />
            <QuotaRow label="Signals" {...me.usage.signals} />
            <QuotaRow label="Credits" {...me.usage.credits} />
          </div>
          <p className="mt-auto flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-[11px] text-[var(--d3-text-3)]">
            <span>Resets at midnight GMT+7</span>
            <Link
              href="/dashboard/subscription"
              className="d3-focus inline-flex items-center gap-1 text-[var(--accent)] hover:underline"
            >
              Manage <ArrowUpRight className="h-3 w-3" />
            </Link>
          </p>
        </>
      ) : (
        <p className="text-[13px] leading-relaxed text-[var(--d3-text-3)]">
          Sign in to see your plan and today&apos;s quotas.
        </p>
      )}
    </div>
  );
}

/* ── the band ──────────────────────────────────────────────────────── */

const CELL = "border-[var(--d3-line)] border-b lg:border-b-0 lg:border-r";

export function NowBand({ me }: { me: Me | null }) {
  const now = useNow();
  const events = useApi(() => deskApi.events(3, false), []);

  return (
    <section aria-label="Right now" className="d3-card relative overflow-hidden p-0">
      {/* the same single gold hairline every panel carries on its top edge */}
      <span
        aria-hidden
        className="pointer-events-none absolute inset-x-6 top-0 h-px"
        style={{
          background:
            "linear-gradient(90deg, transparent, color-mix(in srgb, var(--accent) 40%, transparent), transparent)",
        }}
      />
      <div className="grid lg:grid-cols-[1.1fr_1fr_0.92fr]">
        <div className={CELL}>
          <SessionClock now={now} />
        </div>
        <div className={CELL}>
          <NextEvent board={events.data} now={now} />
        </div>
        <div>
          <YourDay me={me} />
        </div>
      </div>
    </section>
  );
}
