"use client";

/**
 * Plan lifecycle + card actions — the Zoqira-style strip that turns a card into
 * a workflow: arm alerts at entry/stop/TP1, keep it in the journal, re-check the
 * plan, and open the full detail sheet.
 *
 * Every line is read from the published Card / Alert rows; nothing is guessed.
 * A plan that never fills ends as EXPIRED or CANCELLED and is shown that way.
 */

import { Bell, BellRing, BookmarkPlus, Check, ChevronRight, RefreshCw, ShieldAlert } from "lucide-react";
import type { Card, CardAlert } from "@/lib/desk-api";
import { fmtPrice } from "@/lib/market";
import { cn } from "@/lib/utils";

export type LifecycleFeedback = { tone: "ok" | "warn" | "err"; text: string } | null;

function stateLine(card: Card, alerts: CardAlert[]): { tone: string; title: string; note: string } {
  const armedAt = alerts.find((a) => a.kind === "Plan level")?.level ?? card.alert_at;
  switch (card.state) {
    case "LIVE":
      return {
        tone: "text-[var(--bull)]",
        title: "is now live — TRADE NOW",
        note: "Open the card, verify price on your broker, then enter with the stop.",
      };
    case "STILL":
      return {
        tone: "text-[var(--warn)]",
        title: "still a plan, not a trade",
        note: "The re-check did not confirm at the level. Do not enter.",
      };
    case "EXPIRED":
      return {
        tone: "text-[var(--d3-text-3)]",
        title: "Plan expired",
        note: "Valid until passed before price reached the level.",
      };
    case "CANCELLED":
      return {
        tone: "text-[var(--d3-text-3)]",
        title: "Plan cancelled",
        note: "The cancel condition was met, or the plan was dismissed.",
      };
    default:
      return {
        tone: "text-[var(--accent)]",
        title:
          alerts.some((a) => a.kind === "Plan level")
            ? `Alert armed at ${fmtPrice(armedAt, 2)}`
            : "Waiting for the level",
        note: alerts.some((a) => a.kind === "Plan level")
          ? "We re-check the moment price gets there."
          : "Arm an alert and the desk re-checks when price arrives.",
      };
  }
}

function alertLabel(alert: CardAlert, card: Card, digits: number): string {
  if (alert.kind === "Plan level") return `entry @ ${fmtPrice(alert.level, digits)}`;
  const nearStop = Math.abs(alert.level - card.stop) <= Math.abs(alert.level - card.tp1);
  return `${nearStop ? "stop" : "tp1"} @ ${fmtPrice(alert.level, digits)}`;
}

export function PlanLifecycle({
  card,
  alerts,
  digits,
  busy,
  feedback,
  journalSaved,
  onArm,
  onJournal,
  onDetails,
  onRecheck,
}: {
  card: Card;
  alerts: CardAlert[];
  digits: number;
  busy: "arm" | "journal" | "recheck" | null;
  feedback: LifecycleFeedback;
  journalSaved: boolean;
  onArm: () => void;
  onJournal: () => void;
  onDetails: () => void;
  onRecheck: () => void;
}) {
  const line = stateLine(card, alerts);
  const live = card.state === "LIVE";
  const ended = card.state === "EXPIRED" || card.state === "CANCELLED";
  const entryArmed = alerts.some((a) => a.kind === "Plan level");
  const allArmed =
    entryArmed &&
    alerts.some((a) => Math.abs(a.level - card.stop) < 1e-6) &&
    alerts.some((a) => Math.abs(a.level - card.tp1) < 1e-6);
  const canRecheck = !ended && !live && card.kind !== "REFUSED";

  return (
    <div className="pointer-events-auto w-[252px] overflow-hidden rounded-[var(--d3-r)] border border-[var(--d3-line)] bg-[var(--d3-surface)]/95 text-[var(--d3-text)] shadow-[var(--shadow-2)] backdrop-blur-[8px]">
      <div className="flex items-center justify-between gap-2 border-b border-[var(--d3-line)] px-2.5 py-1.5">
        <span className="font-mono text-[10.5px] tracking-[0.14em] text-[var(--d3-text-3)] uppercase">
          Plan lifecycle
        </span>
        <span className="rounded border border-[var(--d3-line-2)] px-1.5 py-[1px] font-mono text-[10.5px] tracking-[0.08em] text-[var(--d3-text-2)] uppercase">
          {card.state.toLowerCase()}
        </span>
      </div>

      <div className="space-y-1 px-2.5 py-2 font-mono text-[11px] leading-relaxed">
        <p className={cn("tracking-[0.04em]", line.tone)}>{line.title}</p>
        <p className="text-[var(--d3-text-3)]">{line.note}</p>
        {card.kind !== "REFUSED" ? (
          <>
            <p className="text-[var(--d3-text-2)]">
              Valid until <span className="tabular-nums">{card.valid_until_label}</span>
            </p>
            <p className="text-[var(--d3-text-3)]">Cancelled if {card.cancel_if}</p>
          </>
        ) : null}
        {card.kind === "REFUSED" && card.refusal_reason ? (
          <p className="text-[var(--warn)]">
            {card.cautions[0] ?? card.refusal_reason.replace(/[_:]/g, " ").replace(/\s+/g, " ")}
          </p>
        ) : null}
      </div>

      {card.kind !== "REFUSED" ? (
        <div className="border-t border-[var(--d3-line)] px-2.5 py-1.5">
          <div className="flex items-center gap-1.5 font-mono text-[11px] tracking-[0.08em] text-[var(--d3-text-3)] uppercase">
            <BellRing className="h-3 w-3" />
            Alerts
            <span className="ml-auto tabular-nums normal-case">
              {card.rechecks_left}/{3} re-checks left
            </span>
          </div>
          {alerts.length ? (
            <ul className="mt-1 space-y-0.5 font-mono text-[11px] tabular-nums text-[var(--d3-text-2)]">
              {alerts.slice(0, 3).map((alert) => (
                <li key={alert.id} className="flex items-center justify-between gap-2">
                  <span>{alertLabel(alert, card, digits)}</span>
                  <span
                    className={cn(
                      "text-[10.5px] tracking-[0.06em] uppercase",
                      alert.state === "fired" ? "text-[var(--bull)]" : "text-[var(--d3-text-3)]",
                    )}
                  >
                    {alert.state}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-1 font-mono text-[11px] text-[var(--d3-text-3)]">No alert armed on this plan yet.</p>
          )}
        </div>
      ) : null}

      {feedback ? (
        <p
          className={cn(
            "border-t border-[var(--d3-line)] px-2.5 py-1.5 font-mono text-[11px] leading-relaxed",
            feedback.tone === "ok"
              ? "text-[var(--bull)]"
              : feedback.tone === "warn"
                ? "text-[var(--warn)]"
                : "text-[var(--bear)]",
          )}
        >
          {feedback.text}
        </p>
      ) : null}

      <div className="grid grid-cols-2 gap-1.5 border-t border-[var(--d3-line)] p-2">
        {card.kind !== "REFUSED" ? (
          <button
            type="button"
            onClick={onArm}
            disabled={busy !== null || allArmed}
            className={cn(
              "col-span-2 inline-flex items-center justify-center gap-1.5 rounded-md border px-2 py-1.5 font-mono text-[11px] tracking-[0.06em] uppercase transition-colors disabled:opacity-60",
              allArmed
                ? "border-[var(--bull)]/35 bg-[var(--bull)]/10 text-[var(--bull)]"
                : "border-[var(--accent)]/40 bg-[var(--accent-soft)] text-[var(--accent)] hover:border-[var(--accent)]",
            )}
          >
            {busy === "arm" ? (
              <RefreshCw className="h-3 w-3 animate-spin" />
            ) : allArmed ? (
              <Check className="h-3 w-3" />
            ) : (
              <Bell className="h-3 w-3" />
            )}
            {allArmed ? "Alerts armed at entry, stop, TP1" : "Alert me on this plan"}
          </button>
        ) : null}

        {card.kind !== "REFUSED" ? (
          <button
            type="button"
            onClick={onJournal}
            disabled={busy !== null || journalSaved}
            className={cn(
              "inline-flex items-center justify-center gap-1 rounded-md border px-1.5 py-1.5 font-mono text-[11px] transition-colors disabled:opacity-60",
              journalSaved
                ? "border-[var(--bull)]/35 text-[var(--bull)]"
                : "border-[var(--d3-line-2)] text-[var(--d3-text-2)] hover:border-[var(--d3-text-3)] hover:text-[var(--d3-text)]",
            )}
          >
            {journalSaved ? <Check className="h-3 w-3" /> : <BookmarkPlus className="h-3 w-3" />}
            {journalSaved ? "In journal" : "Journal"}
          </button>
        ) : null}

        {canRecheck ? (
          <button
            type="button"
            onClick={onRecheck}
            disabled={busy !== null}
            className="inline-flex items-center justify-center gap-1 rounded-md border border-[var(--d3-line-2)] px-1.5 py-1.5 font-mono text-[11px] text-[var(--d3-text-2)] transition-colors hover:border-[var(--d3-text-3)] hover:text-[var(--d3-text)] disabled:opacity-60"
          >
            {busy === "recheck" ? <RefreshCw className="h-3 w-3 animate-spin" /> : <ShieldAlert className="h-3 w-3" />}
            Re-check
          </button>
        ) : null}

        <button
          type="button"
          onClick={onDetails}
          className={cn(
            "inline-flex items-center justify-center gap-0.5 rounded-md border border-[var(--d3-line-2)] px-1.5 py-1.5 font-mono text-[11px] text-[var(--d3-text-2)] transition-colors hover:border-[var(--d3-text-3)] hover:text-[var(--d3-text)]",
            card.kind === "REFUSED" || !canRecheck ? "col-span-2" : "",
          )}
        >
          View details
          <ChevronRight className="h-3 w-3" />
        </button>
      </div>
    </div>
  );
}
