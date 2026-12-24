"use client";

import { useState } from "react";
import { Bell, Plus, Trash2 } from "lucide-react";

import { ActionError, Async, errorMessage } from "@/components/app/async";
import { Badge, Empty, Field, PageHead, Panel, SectionTitle, Select, Stat } from "@/components/app/ui";
import { deskApi } from "@/lib/desk-api";
import { fmtPrice, useLiveMarket } from "@/lib/market";
import { useApi } from "@/lib/use-api";
import { cn, formatPrice } from "@/lib/utils";

const SYMBOLS = ["XAUUSD", "BTCUSDT", "ETHUSDT", "EURUSD", "GBPUSD", "NAS100", "USO"];

export default function AlertsPage() {
  const alerts = useApi(() => deskApi.alerts(), []);
  const me = useApi(() => deskApi.me(), []);
  const market = useLiveMarket();
  const [symbol, setSymbol] = useState("XAUUSD");
  const [kind, setKind] = useState("Price");
  const [level, setLevel] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function create() {
    setBusy(true);
    setError(null);
    try {
      await deskApi.createAlert(symbol, kind, Number(level));
      setLevel("");
      alerts.reload();
      me.reload();
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setBusy(false);
    }
  }

  async function remove(id: string) {
    setError(null);
    try {
      await deskApi.deleteAlert(id);
      alerts.reload();
      me.reload();
    } catch (cause) {
      setError(errorMessage(cause));
    }
  }

  const quote = market.quotes[symbol];

  return (
    <div className="space-y-5">
      <PageHead
        eyebrow="Alerts"
        title="Price alerts"
        sub="The desk checks these against the live feed and reports when a level is reached. They never place an order."
        right={<Badge tone="gold"><Bell className="h-2.5 w-2.5" /> server-checked</Badge>}
      />

      <Async query={alerts}>
        {(data) => (
          <div className="grid gap-3 sm:grid-cols-3">
            <Stat label="Active alerts" value={data.alerts.length} hint={`limit ${data.limit} on your plan`} />
            <Stat label="Used today" value={data.used} hint="resets at midnight GMT+7" />
            <Stat label="Feed" value={market.live ? "Live" : "Offline"} hint={quote ? `${symbol} ${fmtPrice(quote.price, quote.digits)}` : "—"} />
          </div>
        )}
      </Async>

      <div className="grid gap-4 lg:grid-cols-[1fr_340px]">
        <Panel>
          <SectionTitle>Your alerts</SectionTitle>
          <ActionError message={error} />
          <Async query={alerts}>
            {(data) =>
              data.alerts.length === 0 ? (
                <Empty>No alerts yet. Add the first level on the right.</Empty>
              ) : (
                <div className="divide-y divide-[color-mix(in_srgb,var(--d3-text)_0.08%,transparent)]">
                  {data.alerts.map((alert) => {
                    const spot = market.quotes[alert.symbol];
                    const distance = spot ? Math.abs((spot.price - alert.level) / spot.price) * 100 : null;
                    return (
                    <div
                      key={alert.id}
                      className={cn(
                        "flex items-center justify-between gap-3 rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.07%,transparent)] bg-[color-mix(in_srgb,var(--d3-text)_0.02%,transparent)] px-3 py-2.5 my-1 border-l-2 transition-colors hover:border-[#f0b90b]/40",
                        alert.state === "armed" ? "border-l-[#0ecb81]/60" : "border-l-[#f2f5f9]/[0.20]",
                      )}
                    >
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-[14px] font-semibold text-[var(--d3-text)]">{alert.symbol}</span>
                        <Badge tone="neutral">{alert.kind}</Badge>
                        <span className="font-mono text-[14px] tabular-nums text-[var(--d3-text-2)]">{formatPrice(alert.level, 2)}</span>
                        {spot ? (
                          <span className="font-mono text-[12px] text-[var(--d3-text-3)]">
                            spot {fmtPrice(spot.price, spot.digits)}
                            {distance != null ? (
                              <span
                                className={cn(
                                  "ml-1.5 rounded px-1 py-[1px] tabular-nums",
                                  distance < 0.15 ? "bg-[#0ecb81]/[0.12] text-[#25dca0]" : "bg-[color-mix(in_srgb,var(--d3-text)_0.06%,transparent)] text-[var(--d3-text-2)]",
                                )}
                              >
                                {distance < 0.15 ? "at level" : `${distance.toFixed(2)}% away`}
                              </span>
                            ) : null}
                          </span>
                        ) : null}
                      </div>
                      <div className="flex items-center gap-2">
                        <Badge tone={alert.state === "armed" ? "jade" : "neutral"}>{alert.state}</Badge>
                        <button
                          type="button"
                          aria-label={`Delete ${alert.symbol} alert`}
                          onClick={() => remove(alert.id)}
                          className="rounded-md border border-[color-mix(in_srgb,var(--d3-text)_0.12%,transparent)] p-1.5 text-[var(--d3-text-3)] transition-colors hover:border-[#f6465d]/40 hover:text-[var(--d3-coral)]"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </div>
                    </div>
                    );
                  })}
                </div>
              )
            }
          </Async>
        </Panel>

        <Panel>
          <SectionTitle>New alert</SectionTitle>
          <div className="space-y-3">
            <Field label="Symbol">
              <Select ariaLabel="Symbol" value={symbol} onChange={setSymbol} options={SYMBOLS} />
            </Field>
            <Field label="Kind">
              <Select ariaLabel="Kind" value={kind} onChange={setKind} options={["Price", "Percent", "Regime"]} />
            </Field>
            <Field label={`Level${quote ? ` · spot ${fmtPrice(quote.price, quote.digits)}` : ""}`}>
              <input
                value={level}
                onChange={(event) => setLevel(event.target.value)}
                inputMode="decimal"
                placeholder="2400.00"
                className="w-full rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.12%,transparent)] bg-[var(--d3-surface-2)] px-3 py-2 font-mono text-[14px] outline-none focus:border-[#f0b90b]/45"
              />
            </Field>
            <button
              type="button"
              onClick={create}
              disabled={busy || level.trim() === ""}
              className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-gradient-to-b from-[#ffd75e] to-[#f0b90b] px-3 py-2 text-[14px] font-semibold text-[#1a1d23] transition-transform hover:-translate-y-px disabled:opacity-50"
            >
              <Plus className="h-3.5 w-3.5" /> {busy ? "Saving…" : "Create alert"}
            </button>
            <p className="text-[13px] leading-relaxed text-[var(--d3-text-3)]">
              Alerts count against your plan limit ({alerts.data?.limit ?? "—"} on this account). Deleting one frees the slot
              immediately.
            </p>
          </div>
        </Panel>
      </div>
    </div>
  );
}
