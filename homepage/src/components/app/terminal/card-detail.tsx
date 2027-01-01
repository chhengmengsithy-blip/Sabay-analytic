"use client";

/**
 * Card detail sheet — the "View details →" destination for a terminal card.
 *
 * Shows everything the published Card actually carries: levels, validity, the
 * factor count, the three desk reads (Indicators / Smart-money read / Market
 * structure), cautions, and the card's own event trail (created, alerts armed,
 * re-check results, expiry). No field is recomputed here.
 */

import { useEffect } from "react";
import { X } from "lucide-react";
import type { Card, CardAlert, CardEventRow } from "@/lib/desk-api";
import { fmtPrice } from "@/lib/market";
import { cn } from "@/lib/utils";

export type CardDetailData = { card: Card; events: CardEventRow[]; alerts: CardAlert[] };

const TABS = ["Indicators", "Smart-money read", "Market structure", "Timeline"] as const;

function when(ms: number): string {
  if (!ms) return "—";
  try {
    return new Date(ms).toLocaleString(undefined, {
      month: "short",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return "—";
  }
}

function stateTone(card: Card): string {
  if (card.kind === "TRADE_NOW" || card.state === "LIVE") return "text-[var(--bull)]";
  if (card.kind === "REFUSED" || card.state === "CANCELLED" || card.state === "EXPIRED") return "text-[var(--bear)]";
  return "text-[var(--warn)]";
}

export function CardDetail({
  open,
  detail,
  loading,
  error,
  digits,
  tab,
  onTab,
  onClose,
}: {
  open: boolean;
  detail: CardDetailData | null;
  loading: boolean;
  error: string | null;
  digits: number;
  tab: (typeof TABS)[number];
  onTab: (tab: (typeof TABS)[number]) => void;
  onClose: () => void;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  if (!open) return null;
  const card = detail?.card ?? null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Card details"
      className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/65 px-4 py-8 backdrop-blur-sm"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="w-full max-w-2xl overflow-hidden rounded-[var(--d3-r)] border border-[var(--d3-line-2)] bg-[var(--d3-surface)] text-[var(--d3-text)] shadow-[var(--shadow-3)]">
        <header className="flex items-start justify-between gap-3 border-b border-[var(--d3-line)] px-5 py-4">
          <div className="min-w-0">
            <p className="font-mono text-[11px] tracking-[0.14em] text-[var(--d3-text-3)] uppercase">
              Card details
            </p>
            {card ? (
              <h2 className="mt-1 flex flex-wrap items-baseline gap-2 text-[18px] font-semibold">
                <span>{card.symbol}</span>
                <span className="font-mono text-[12px] text-[var(--d3-text-3)]">{card.timeframe}</span>
                <span className={cn("font-mono text-[12px] uppercase", stateTone(card))}>
                  {card.kind.replace("_", " ")} · {card.direction}
                </span>
                <span className="rounded border border-[var(--d3-line-2)] px-1.5 py-[1px] font-mono text-[11px] uppercase text-[var(--d3-text-2)]">
                  {card.state.toLowerCase()}
                </span>
              </h2>
            ) : (
              <h2 className="mt-1 text-[16px] font-semibold">Loading the read…</h2>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close card details"
            className="grid h-8 w-8 shrink-0 place-items-center rounded-md border border-[var(--d3-line-2)] text-[var(--d3-text-3)] hover:text-[var(--d3-text)]"
          >
            <X className="h-4 w-4" />
          </button>
        </header>

        {loading && !card ? (
          <p className="px-5 py-8 text-[13.5px] text-[var(--d3-text-3)]">Loading from the desk…</p>
        ) : error && !card ? (
          <p className="px-5 py-8 text-[13.5px] text-[var(--bear)]">{error}</p>
        ) : card ? (
          <>
            <div className="grid grid-cols-2 gap-x-6 gap-y-2 border-b border-[var(--d3-line)] px-5 py-4 font-mono text-[12px] sm:grid-cols-4">
              <Level label="entry" value={fmtPrice(card.entry, digits)} />
              <Level label="stop" value={fmtPrice(card.stop, digits)} tone="bear" />
              <Level label="tp1" value={fmtPrice(card.tp1, digits)} tone="bull" />
              <Level label="tp2" value={fmtPrice(card.tp2, digits)} tone="bull" />
              <Level label="tp3" value={card.tp3 != null ? fmtPrice(card.tp3, digits) : "—"} tone="bull" />
              <Level label="reward / risk" value={`1:${card.rr}`} />
              <Level label="factors" value={`${card.factors.met} of ${card.factors.total}`} />
              <Level label="conviction" value={card.conviction} />
            </div>

            <div className="grid grid-cols-1 gap-2 border-b border-[var(--d3-line)] px-5 py-3 font-mono text-[11.5px] text-[var(--d3-text-3)] sm:grid-cols-3">
              <p>
                <span className="text-[var(--d3-text-2)]">Valid until</span> {card.valid_until_label}
                <span className="ml-1 tabular-nums">({when(card.valid_until)})</span>
              </p>
              <p>
                <span className="text-[var(--d3-text-2)]">Alert at</span> {fmtPrice(card.alert_at, digits)}
                <span className="ml-1">· {detail?.alerts.length ?? 0} armed</span>
              </p>
              <p>
                <span className="text-[var(--d3-text-2)]">Re-checks left</span> {card.rechecks_left}
                {card.grade ? ` · grade ${card.grade}` : ""}
                {typeof card.strength === "number" ? ` · ${Math.round(card.strength * 100)}/100` : ""}
              </p>
              <p className="sm:col-span-3">
                <span className="text-[var(--d3-text-2)]">Cancelled if</span> {card.cancel_if}
              </p>
            </div>

            {card.kind === "REFUSED" && card.refusal_reason ? (
              <p className="border-b border-[var(--d3-line)] bg-[var(--warn)]/10 px-5 py-2.5 text-[12px] leading-relaxed text-[var(--warn)]">
                Refused: {card.refusal_reason.replace(/[_:]/g, " ").replace(/\s+/g, " ")}
              </p>
            ) : null}

            <div className="flex gap-1 overflow-x-auto border-b border-[var(--d3-line)] px-4 pt-3">
              {TABS.map((name) => (
                <button
                  key={name}
                  type="button"
                  onClick={() => onTab(name)}
                  className={cn(
                    "rounded-t-md border-b-2 px-2.5 py-1.5 text-[12px] whitespace-nowrap transition-colors",
                    tab === name
                      ? "border-[var(--accent)] text-[var(--d3-text)]"
                      : "border-transparent text-[var(--d3-text-3)] hover:text-[var(--d3-text)]",
                  )}
                >
                  {name}
                </button>
              ))}
            </div>

            <div className="max-h-[42vh] overflow-y-auto px-5 py-4 text-[13px] leading-relaxed">
              {tab === "Indicators" ? (
                <div className="space-y-3">
                  {card.reasoning ? <p className="whitespace-pre-wrap text-[var(--d3-text-2)]">{card.reasoning}</p> : null}
                  {card.cautions.length ? (
                    <div>
                      <p className="font-mono text-[11px] tracking-[0.12em] text-[var(--d3-text-3)] uppercase">
                        Cautions
                      </p>
                      <ul className="mt-1 list-disc space-y-1 pl-4 text-[var(--warn)]">
                        {card.cautions.map((item, index) => (
                          <li key={index}>{item}</li>
                        ))}
                      </ul>
                    </div>
                  ) : null}
                  {card.warnings && card.warnings.length ? (
                    <ul className="list-disc space-y-1 pl-4 text-[var(--d3-text-3)]">
                      {card.warnings.map((item, index) => (
                        <li key={index}>{item}</li>
                      ))}
                    </ul>
                  ) : null}
                  <p className="font-mono text-[11px] text-[var(--d3-text-3)]">
                    {card.exit_policy ?? "scale out TP1, runner to TP2, final target TP3"}
                  </p>
                </div>
              ) : null}
              {tab === "Smart-money read" ? (
                <p className="whitespace-pre-wrap text-[var(--d3-text-2)]">
                  {card.smart_money || "No smart-money read was recorded for this card."}
                </p>
              ) : null}
              {tab === "Market structure" ? (
                <p className="whitespace-pre-wrap text-[var(--d3-text-2)]">
                  {card.structure || "No market-structure read was recorded for this card."}
                </p>
              ) : null}
              {tab === "Timeline" ? (
                <div className="space-y-3">
                  {detail?.events.length ? (
                    <ol className="space-y-2">
                      {detail.events.map((event, index) => (
                        <li key={index} className="flex gap-3 font-mono text-[11.5px]">
                          <span className="w-24 shrink-0 tabular-nums text-[var(--d3-text-3)]">{when(event.at)}</span>
                          <span className="min-w-0">
                            <span className="text-[var(--d3-text)]">{event.kind.replace(/_/g, " ")}</span>
                            {event.detail ? (
                              <span className="block text-[var(--d3-text-3)]">{event.detail}</span>
                            ) : null}
                          </span>
                        </li>
                      ))}
                    </ol>
                  ) : (
                    <p className="text-[var(--d3-text-3)]">No events recorded yet.</p>
                  )}
                  {detail?.alerts.length ? (
                    <div className="border-t border-[var(--d3-line)] pt-2">
                      <p className="font-mono text-[11px] tracking-[0.12em] text-[var(--d3-text-3)] uppercase">
                        Alerts on this card
                      </p>
                      <ul className="mt-1 space-y-1 font-mono text-[11.5px] tabular-nums text-[var(--d3-text-2)]">
                        {detail.alerts.map((alert) => (
                          <li key={alert.id} className="flex justify-between gap-2">
                            <span>
                              {alert.kind} @ {fmtPrice(alert.level, digits)}
                            </span>
                            <span className="text-[var(--d3-text-3)] uppercase">{alert.state}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  ) : null}
                </div>
              ) : null}
            </div>

            <footer className="flex items-center justify-between gap-3 border-t border-[var(--d3-line)] px-5 py-2.5 font-mono text-[11px] text-[var(--d3-text-3)]">
              <span>Engine {card.engine_label ?? card.engine ?? "SABAY"} · source {card.source ?? "terminal"}</span>
              <button
                type="button"
                onClick={onClose}
                className="rounded-md border border-[var(--d3-line-2)] px-3 py-1.5 text-[var(--d3-text-2)] hover:text-[var(--d3-text)]"
              >
                Close
              </button>
            </footer>
          </>
        ) : null}
      </div>
    </div>
  );
}

function Level({
  label,
  value,
  tone,
}: {
  label: string;
  value: string;
  tone?: "bull" | "bear";
}) {
  return (
    <div>
      <p className="text-[10.5px] tracking-[0.12em] text-[var(--d3-text-3)] uppercase">{label}</p>
      <p
        className={cn(
          "mt-0.5 font-semibold tabular-nums",
          tone === "bull" ? "text-[var(--bull)]" : tone === "bear" ? "text-[var(--bear)]" : "text-[var(--d3-text)]",
        )}
      >
        {value}
      </p>
    </div>
  );
}
