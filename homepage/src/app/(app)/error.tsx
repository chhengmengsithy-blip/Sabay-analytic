"use client";

import { useEffect } from "react";
import { RefreshCw, ServerCrash } from "lucide-react";

/**
 * Route-level boundary for the desk.
 *
 * The usual cause is the Python API being down or restarting: the rewrite to
 * `/api/desk/*` fails, the failing request bubbles up, and without this file the
 * whole screen becomes Next's default error page. One retry is attempted
 * automatically, then the user gets a plain explanation and a button.
 */
/*
 * Auto-retry guard. reset() re-renders the route; if the API is still down the
 * boundary mounts again and — without this flag — calls reset() again, which
 * read to the user as the page auto-refreshing every 2.5 s for as long as the
 * backend stayed down. One automatic retry per full page load, then the button.
 */
let autoRetryUsed = false;

export default function DeskError({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  useEffect(() => {
    console.error(error);
    if (autoRetryUsed) return;
    autoRetryUsed = true;
    const id = window.setTimeout(() => reset(), 2500);
    return () => window.clearTimeout(id);
  }, [reset]);

  return (
    <div className="mx-auto max-w-[520px] py-16 text-center">
      <div className="mx-auto flex h-11 w-11 items-center justify-center rounded-full border border-[#fafafa]/[0.12] bg-[#17171b]">
        <ServerCrash className="h-4 w-4 text-[#f6465d]" />
      </div>
      <h1 className="mt-4 font-serif text-[1.55rem] leading-tight text-[#fafafa]">The desk API did not answer</h1>
      <p className="mt-2 text-[14px] leading-relaxed text-[#9aa6b5]">
        This screen needs the Python service on <span className="font-mono text-[13px]">127.0.0.1:8000</span>. Start it, then
        try again — nothing you entered has been lost.
      </p>
      <p className="mt-1 font-mono text-[12px] text-[#71717a]">{error.digest ? `ref ${error.digest}` : error.message}</p>
      <button
        type="button"
        onClick={() => reset()}
        className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-[var(--ink-solid)] px-3.5 py-2 text-[14px] font-semibold text-[var(--ink-solid-on)]"
      >
        <RefreshCw className="h-3.5 w-3.5" /> Try again
      </button>
    </div>
  );
}
