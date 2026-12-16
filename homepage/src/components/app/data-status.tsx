"use client";

/**
 * Data-status surfaces.
 *
 * These exist so no page has to improvise a claim. A provider that is not
 * configured says "not configured"; one that is streaming says so; a symbol with
 * no closed bar says "no bars" instead of showing a number from somewhere else.
 */

import { badgeClass, type FeedTone } from "@/lib/smdi";
import { useProviders } from "@/lib/use-smdi-quotes";
import { cn } from "@/lib/utils";

const TONE_FOR_STATUS: Record<string, FeedTone> = {
  LIVE: "live",
  PARTIAL: "partial",
  DELAYED: "delayed",
  STALE: "stale",
  OFFLINE: "down",
  UNAVAILABLE: "down",
};

const SHORT_NAME: Record<string, string> = {
  binance: "Binance",
  alpaca: "Alpaca",
  twelvedata: "Twelve Data",
  biquote: "BiQuote",
};

/** Compact strip: every configured provider and its real state. */
export function ProviderStatus({ className }: { className?: string }) {
  const providers = useProviders();

  if (!providers || providers.length === 0) {
    return (
      <span
        className={cn(
          "inline-flex items-center gap-1 rounded-full border border-[#fafafa]/[0.12] px-2 py-[2px] font-mono text-[12px] tracking-[0.08em] text-[#a1a1aa] uppercase",
          className,
        )}
        title="The market data service has not answered yet."
      >
        data · unknown
      </span>
    );
  }

  const live = providers.filter((row) => row.enabled && row.secrets_present);
  const idle = providers.filter((row) => !(row.enabled && row.secrets_present));

  return (
    <div className={cn("flex flex-nowrap items-center gap-1 overflow-hidden", className)}>
      {live.map((row) => {
        // "connected" is about the socket. A provider with no open socket but
        // working REST history is "polled", not "offline" — the bars are real,
        // they simply are not pushed.
        const streaming = row.secrets_present && row.enabled && row.status.connected;
        const tone: FeedTone =
          !row.enabled || !row.secrets_present
            ? "down"
            : streaming
              ? (TONE_FOR_STATUS[row.status.status] ?? "partial")
              : "partial";
        const state = !row.secrets_present
          ? "not configured"
          : !row.enabled
            ? (row.disabled_reason ?? "disabled").replace(/_/g, " ")
            : streaming
              ? row.status.status.toLowerCase()
              : "polled";
        return (
          <span
            key={row.provider}
            className={cn(
              "inline-flex items-center gap-1 rounded-full border px-2 py-[2px] font-mono text-[12px] tracking-[0.08em] uppercase",
              badgeClass(tone),
            )}
            title={`${row.display_name}: ${state}${
              row.status.detail ? ` (${row.status.detail})` : ""
            }. ${row.entitlement.note}`}
          >
            {SHORT_NAME[row.provider] ?? row.provider} · {state}
          </span>
        );
      })}
      {idle.length > 0 ? (
        <span
          className="inline-flex items-center rounded-full border border-[#fafafa]/[0.12] bg-[#171917] px-2 py-[2px] font-mono text-[12px] tracking-[0.08em] text-[#71717a] uppercase"
          title={idle
            .map((row) => `${row.display_name}: ${row.secrets_present ? (row.disabled_reason ?? "disabled") : "credentials missing"}`)
            .join(" · ")}
        >
          +{idle.length} not configured
        </span>
      ) : null}
    </div>
  );
}

/** One symbol's provenance, used inside a quote row. */
export function SourceChip({
  label,
  tone,
  title,
  className,
}: {
  label: string;
  tone: FeedTone;
  title?: string;
  className?: string;
}) {
  return (
    <span
      title={title}
      className={cn(
        "inline-flex max-w-full items-center truncate rounded-full border px-1.5 py-[1px] font-mono text-[12px] tracking-[0.06em] uppercase",
        badgeClass(tone),
        className,
      )}
    >
      {label}
    </span>
  );
}
