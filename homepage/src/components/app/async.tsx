"use client";

import type { ReactNode } from "react";
import { AlertTriangle, Loader2, RefreshCw } from "lucide-react";

import type { Query } from "@/lib/use-api";
import { DeskApiError } from "@/lib/desk-api";
import { cn } from "@/lib/utils";

/** Uniform loading / error / empty handling for every page fed by the API. */
export function Async<T>({
  query,
  children,
  skeleton,
}: {
  query: Query<T>;
  children: (data: T) => ReactNode;
  skeleton?: ReactNode;
}) {
  if (query.loading && query.data === null) {
    return (
      <div className="flex items-center gap-2 rounded-xl border border-[#fafafa]/[0.08] bg-white/[0.03] px-4 py-6 text-[14px] text-[#a1a1aa]">
        <Loader2 className="h-3.5 w-3.5 animate-spin" />
        Loading from the desk…
        {skeleton}
      </div>
    );
  }

  if (query.error && query.data === null) {
    const unauthorized = query.error.toLowerCase().includes("sign in");
    return (
      <div className="rounded-xl border border-[#f6465d]/25 bg-[#f6465d]/[0.05] px-4 py-5">
        <p className="flex items-center gap-1.5 text-[14px] font-medium text-[#f6465d]">
          <AlertTriangle className="h-3.5 w-3.5" />
          {unauthorized ? "Sign in to load this page" : "The desk API did not answer"}
        </p>
        <p className="mt-1 text-[14px] leading-relaxed text-[#9aa6b5]">{query.error}</p>
        <div className="mt-3 flex gap-2">
          <button
            type="button"
            onClick={query.reload}
            className="inline-flex min-h-6 items-center gap-1.5 rounded-lg border border-[#fafafa]/[0.14] px-3 py-1.5 text-[13px] text-[#d5dbd1] hover:border-[#e3af35]/40"
          >
            <RefreshCw className="h-3 w-3" />
            Retry
          </button>
          {unauthorized ? (
            <a
              href="/login"
              className="rounded-lg bg-[var(--ink-solid)] px-3 py-1.5 text-[13px] font-semibold text-[var(--ink-solid-on)]"
            >
              Sign in
            </a>
          ) : null}
        </div>
      </div>
    );
  }

  if (query.data === null) {
    return <div className="rounded-xl border border-[#fafafa]/[0.08] px-4 py-5 text-[14px] text-[#a1a1aa]">No data.</div>;
  }

  return (
    <div className={cn("relative", query.loading && "opacity-70")}>
      {query.error ? (
        <p className="mb-2 rounded-md border border-warn-400/30 bg-warn-400/[0.06] px-2.5 py-1.5 text-[13px] text-[#ff9f43]">
          Showing the last good response · {query.error}
        </p>
      ) : null}
      {children(query.data)}
    </div>
  );
}

/** Small inline error line for action buttons. */
export function ActionError({ message }: { message: string | null }) {
  if (!message) return null;
  return (
    <p className="mt-2 flex items-center gap-1.5 rounded-md border border-[#f6465d]/25 bg-[#f6465d]/[0.05] px-2.5 py-1.5 text-[13px] text-[#f6465d]">
      <AlertTriangle className="h-3 w-3" />
      {message}
    </p>
  );
}

export function errorMessage(cause: unknown): string {
  if (cause instanceof DeskApiError) {
    if (cause.code === "quota_exceeded") return `${cause.message} Upgrade on the Subscription page.`;
    return cause.message;
  }
  return cause instanceof Error ? cause.message : "Something went wrong.";
}
