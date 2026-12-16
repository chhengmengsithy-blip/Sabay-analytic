"use client";

import { Languages, Loader2 } from "lucide-react";
import { cn } from "@/lib/utils";
import type { Lang } from "@/lib/use-translate";

/**
 * English / Khmer switch.
 *
 * Khmer never replaces the English: the page keeps the source line and adds the
 * translation under it, so a reader can always check what the publisher wrote.
 */
export function LangToggle({
  lang,
  onChange,
  busy,
  provider,
  error,
}: {
  lang: Lang;
  onChange: (next: Lang) => void;
  busy?: boolean;
  provider?: string | null;
  error?: string | null;
}) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Languages className="h-3.5 w-3.5 text-[#71717a]" />
      <div className="flex overflow-hidden rounded-lg border border-[#fafafa]/[0.14]">
        {(
          [
            ["en", "EN"],
            ["km", "ខ្មែរ"],
          ] as const
        ).map(([value, label]) => (
          <button
            key={value}
            type="button"
            onClick={() => onChange(value)}
            aria-pressed={lang === value}
            className={cn(
              "px-2.5 py-1 font-mono text-[11px] tracking-[0.08em] transition-colors",
              lang === value
                ? "bg-[var(--ink-solid)] text-[var(--ink-solid-on)]"
                : "text-[#9aa6b5] hover:bg-[#fafafa]/[0.06] hover:text-[#fafafa]",
            )}
          >
            <span lang={value === "km" ? "km" : undefined} className={value === "km" ? "km-text" : undefined}>
              {label}
            </span>
          </button>
        ))}
      </div>
      {busy ? (
        <span className="inline-flex items-center gap-1 font-mono text-[11px] text-[#9aa6b5]">
          <Loader2 className="h-3 w-3 animate-spin" /> translating
        </span>
      ) : null}
      {!busy && lang === "km" && provider ? (
        <span className="font-mono text-[11px] text-[#5C6055]">Khmer by {provider}</span>
      ) : null}
      {error ? <span className="font-mono text-[11px] text-[#ff9f43]">{error}</span> : null}
    </div>
  );
}
