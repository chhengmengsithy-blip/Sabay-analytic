"use client";

/**
 * The newsroom, in the three shapes a desk actually reads it.
 *
 *   breaking   what just landed — red, at the top, impossible to miss
 *   hot        the handful that matter right now, as cards
 *   wire       the live newswire: every headline, in time order, with a tick
 *
 * All three are fed by the same `/news` payload the page already polls; nothing
 * here invents a headline, a time or a rank. "Breaking" and "hot" are the feed's
 * own `hot` flag plus the item's real publication age, and the wire shows the
 * publisher's timestamp converted to Cambodia time.
 */

import { ExternalLink, Flame, Radio } from "lucide-react";

import type { NewsRow } from "@/lib/desk-api";
import { cn } from "@/lib/utils";

const MINUTE = 60_000;

/** Cambodia time, 24h with seconds — the wire is a log, not a page. */
function wireClock(ms: number): string {
  return new Date(ms).toLocaleTimeString("en-GB", {
    timeZone: "Asia/Phnom_Penh",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function age(ms: number): string {
  const delta = Date.now() - ms;
  if (!Number.isFinite(delta) || delta < 0) return "just now";
  const minutes = Math.floor(delta / MINUTE);
  if (minutes < 1) return "now";
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  return hours < 24 ? `${hours}h` : `${Math.floor(hours / 24)}d`;
}

/** Breaking: the last 45 minutes, or whatever the feed itself flagged hot. */
export function breakingItems(items: NewsRow[], max = 3): NewsRow[] {
  const fresh = items.filter(
    (item) => Date.now() - item.published_at < 45 * MINUTE || item.hot,
  );
  return (fresh.length ? fresh : items).slice(0, max);
}

export function BreakingBanner({ items }: { items: NewsRow[] }) {
  if (!items.length) return null;
  return (
    <section aria-label="Breaking news" className="overflow-hidden rounded-2xl border border-[#f6465d]/40 bg-[#f6465d]/[0.07]">
      <div className="flex items-center gap-2 border-b border-[#f6465d]/25 px-4 py-2">
        <span className="relative flex h-2 w-2" aria-hidden>
          <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-[#f6465d] opacity-60" />
          <span className="relative inline-flex h-2 w-2 rounded-full bg-[#f6465d]" />
        </span>
        <span className="font-mono text-[12px] font-semibold tracking-[0.18em] text-[var(--bear)] uppercase">
          breaking
        </span>
        <span className="font-mono text-[11px] tracking-[0.08em] text-[var(--text-4)] uppercase">
          {items.length} in the last 45 minutes
        </span>
      </div>
      <ul className="divide-y divide-[#f6465d]/15">
        {items.map((item) => (
          <li key={item.id} className="px-4 py-2.5">
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded bg-[#f6465d]/15 px-1.5 py-[1px] font-mono text-[11px] font-semibold tracking-[0.1em] text-[var(--bear)] uppercase">
                {item.tag}
              </span>
              <span className="font-mono text-[11px] text-[var(--text-4)]">{item.source}</span>
              <span className="font-mono text-[11px] tabular-nums text-[var(--text-4)]" title={wireClock(item.published_at)}>
                {age(item.published_at)} ago
              </span>
            </div>
            <a
              href={item.url}
              target="_blank"
              rel="noopener noreferrer"
              className="group mt-1 flex items-start gap-1.5 text-[15px] leading-snug font-medium text-[var(--text-1)] hover:text-[var(--accent)]"
            >
              <span>{item.headline_en}</span>
              <ExternalLink className="mt-[3px] h-3 w-3 shrink-0 text-[var(--text-4)] group-hover:text-[var(--accent)]" />
            </a>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Hot: the same feed, with the items that carry the flag pulled to the top. */
export function HotNews({
  items,
  max = 4,
  khmer,
}: {
  items: NewsRow[];
  max?: number;
  khmer?: (text: string) => string | null;
}) {
  const ranked = [...items]
    .sort((a, b) => Number(b.hot) - Number(a.hot) || b.published_at - a.published_at)
    .slice(0, max);
  if (!ranked.length) return null;
  return (
    <section aria-label="Hot news">
      <div className="mb-2 flex items-center gap-1.5">
        <Flame className="h-3.5 w-3.5 text-[var(--warn)]" />
        <h2 className="font-mono text-[12px] tracking-[0.16em] text-[var(--text-3)] uppercase">hot now</h2>
        <span className="h-px flex-1 bg-[var(--line-1)]" aria-hidden />
      </div>
      <ul className="grid gap-2 sm:grid-cols-2">
        {ranked.map((item) => (
          <li key={item.id} className="rounded-xl border border-[var(--line-1)] bg-[var(--surface-1)] p-3">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="rounded bg-[var(--warn)]/12 px-1.5 py-[1px] font-mono text-[11px] tracking-[0.1em] text-[var(--warn)] uppercase">
                {item.tag}
              </span>
              <span className="font-mono text-[11px] text-[var(--text-4)]">{item.source}</span>
              <span className="ml-auto font-mono text-[11px] tabular-nums text-[var(--text-4)]">{age(item.published_at)}</span>
            </div>
            <a
              href={item.url}
              target="_blank"
              rel="noopener noreferrer"
              className="mt-1.5 block text-[14px] leading-snug text-[var(--text-1)] hover:text-[var(--accent)]"
            >
              {item.headline_en}
            </a>
            {khmer?.(item.headline_en) ? (
              <p lang="km" className="km-text mt-1 text-[14px] leading-snug text-[var(--text-3)]">
                {khmer(item.headline_en)}
              </p>
            ) : null}
          </li>
        ))}
      </ul>
    </section>
  );
}

/** The wire: every headline in time order, newest first, with a flash on arrivals. */
export function LiveNewswire({
  items,
  fresh,
  khmer,
}: {
  items: NewsRow[];
  /** Ids that appeared since the previous poll — they flash once. */
  fresh: Set<string>;
  khmer?: (text: string) => string | null;
}) {
  return (
    <section aria-label="Live newswire">
      <div className="mb-2 flex items-center gap-1.5">
        <Radio className="h-3.5 w-3.5 animate-pulse text-[var(--bull)]" />
        <h2 className="font-mono text-[12px] tracking-[0.16em] text-[var(--text-3)] uppercase">live newswire</h2>
        <span className="rounded-full border border-[var(--bull)]/35 bg-[color-mix(in_srgb,var(--bull)_10%,transparent)] px-1.5 py-[1px] font-mono text-[11px] tracking-[0.1em] text-[var(--bull)] uppercase">
          streaming
        </span>
        <span className="h-px flex-1 bg-[var(--line-1)]" aria-hidden />
        <span className="font-mono text-[11px] tabular-nums text-[var(--text-4)]">{items.length} on the wire</span>
      </div>

      <ol className="overflow-hidden rounded-xl border border-[var(--line-1)] bg-[var(--surface-1)]">
        {items.map((item) => {
          const isNew = fresh.has(item.id);
          return (
            <li
              key={item.id}
              className={cn(
                "flex items-start gap-2.5 border-b border-[var(--line-1)] px-3 py-2 last:border-b-0",
                isNew && "bg-[color-mix(in_srgb,var(--accent)_8%,transparent)]",
              )}
            >
              <span className="w-[62px] shrink-0 font-mono text-[11px] tabular-nums text-[var(--text-4)]" title="Cambodia time">
                {wireClock(item.published_at)}
              </span>
              <span className="min-w-0 flex-1">
                <a
                  href={item.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="block text-[13.5px] leading-snug text-[var(--text-1)] hover:text-[var(--accent)]"
                >
                  {item.headline_en}
                </a>
                {khmer?.(item.headline_en) ? (
                  <span lang="km" className="km-text mt-0.5 block text-[13px] leading-snug text-[var(--text-3)]">
                    {khmer(item.headline_en)}
                  </span>
                ) : null}
                <span className="mt-0.5 block font-mono text-[11px] tracking-[0.06em] text-[var(--text-4)] uppercase">
                  {item.source} · {item.tag}
                </span>
              </span>
              {isNew ? (
                <span className="mt-[2px] shrink-0 rounded bg-[color-mix(in_srgb,var(--accent)_15%,transparent)] px-1 py-[1px] font-mono text-[11px] tracking-[0.12em] text-[var(--accent)] uppercase">
                  new
                </span>
              ) : null}
            </li>
          );
        })}
      </ol>
    </section>
  );
}
