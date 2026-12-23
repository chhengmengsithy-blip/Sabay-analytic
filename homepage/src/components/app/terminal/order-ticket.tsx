"use client";

/**
 * Order ticket — the limit price lives here.
 *
 * A trader reading a plan wants to act on it, and almost never at the market:
 * the card says "buy the retest at 3,752", so the ticket has to carry that
 * price. This is a *record* ticket, not a broker: it writes the trade the desk
 * journals (entry, stop, targets, R:R) and nothing is sent anywhere else.
 *
 * Deliberately honest: stop and targets are not invented here. They come from
 * the read on the chart, so the ticket refuses to open a trade until there is a
 * plan to place — a limit price without a stop is a guess, not a trade.
 */

import { useEffect, useMemo, useState } from "react";
import { Loader2, X } from "lucide-react";

import { deskApi } from "@/lib/desk-api";
import { fmtPrice } from "@/lib/market";
import { cn } from "@/lib/utils";

export type TicketPlan = {
  direction: string;
  entry: number;
  stop: number;
  tp1: number;
  tp2: number;
  tp3?: number | null;
  tp4?: number | null;
  tp5?: number | null;
  rr: number;
  /** MARKET when the read takes the price now, LIMIT when it rests at a level. */
  order_type?: "MARKET" | "LIMIT" | "NONE";
};

type Props = {
  symbol: string;
  digits: number;
  spot: number | null;
  plan: TicketPlan | null;
  onClose: () => void;
  onPlaced?: (summary: string) => void;
};

export function OrderTicket({ symbol, digits, spot, plan, onClose, onPlaced }: Props) {
  const [side, setSide] = useState<"BUY" | "SELL">("BUY");
  const [type, setType] = useState<"LIMIT" | "MARKET">("LIMIT");
  const [price, setPrice] = useState("");
  const [size, setSize] = useState("0.10");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  const available = Boolean(plan);
  const anchor = plan?.entry ?? spot;

  /**
   * Seed the ticket from the read — once per *read*, not once per render.
   *
   * The page rebuilds the plan object on every live tick, so keying this on the
   * object identity re-seeded the price a second after the trader typed a limit
   * and silently replaced their order with the plan's entry. The signature below
   * only changes when the levels themselves change.
   */
  const planSignature = plan
    ? `${plan.direction}:${plan.entry}:${plan.stop}:${plan.tp1}:${plan.tp2}`
    : null;
  const seedPrice = plan?.entry;

  const planOrderType = plan?.order_type;

  useEffect(() => {
    if (!planSignature || seedPrice === undefined) return;
    setSide(planSignature.startsWith("SELL") ? "SELL" : "BUY");
    setPrice(seedPrice.toFixed(digits));
    // Seed the order type from the read, not from a default: a market read should
    // open as a market order rather than a limit resting on the current price.
    setType(planOrderType === "MARKET" ? "MARKET" : "LIMIT");
  }, [planSignature, seedPrice, digits, planOrderType]);

  useEffect(() => {
    if (!available) setDone(null);
  }, [available]);

  const tick = Math.pow(10, -digits);
  const entry = Number(price);
  const qty = Number(size);
  const validEntry = Number.isFinite(entry) && entry > 0;
  const validQty = Number.isFinite(qty) && qty > 0;

  const numbers = useMemo(() => {
    if (!plan || !validEntry) return null;
    const risk = Math.abs(entry - plan.stop);
    const reward = Math.abs(plan.tp1 - entry);
    return {
      risk,
      reward,
      rr: risk > 0 ? reward / risk : 0,
      notional: entry * qty,
      // how far the limit sits from the read's own entry, in the trade's favour
      offset: (entry - plan.entry) * (plan.direction === "BUY" ? 1 : -1),
    };
  }, [plan, entry, qty, validEntry]);

  // A stop on the wrong side of the limit is rejected by the API, so say so
  // before the round trip rather than after it.
  const stopOk = Boolean(plan) && (side === "BUY" ? entry > plan!.stop : entry < plan!.stop);

  async function place() {
    if (!plan) return;
    setBusy(true);
    setError(null);
    try {
      await deskApi.createTrade({
        symbol,
        side,
        size: qty,
        entry,
        stop: plan.stop,
        tp1: plan.tp1,
        tp2: plan.tp2,
        ...(plan.tp3 != null ? { tp3: plan.tp3 } : {}),
        ...(plan.tp4 != null ? { tp4: plan.tp4 } : {}),
        ...(plan.tp5 != null ? { tp5: plan.tp5 } : {}),
        origin: "terminal",
        // say which way the read pointed, because a trader can take the other
        // side of it; the journal should not imply the desk called this order
        note: `${type === "LIMIT" ? `limit @ ${entry.toFixed(digits)}` : "market"} · ${side} order · desk read ${plan.direction}`,
      });
      const summary = `${side} ${type === "LIMIT" ? "limit" : "market"} · ${symbol} ${qty} @ ${fmtPrice(entry, digits)}`;
      setDone(summary);
      onPlaced?.(summary);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "The desk refused that order.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="border-t border-[#f2f5f9]/[0.10] bg-[#151a22]">
      <div className="flex flex-wrap items-center gap-1.5 px-3 py-2">
        {/* side */}
        <div className="flex items-center rounded-md border border-[#f2f5f9]/[0.10] bg-[#f2f5f9]/[0.03] p-0.5">
          {(["BUY", "SELL"] as const).map((option) => (
            <button
              key={option}
              type="button"
              onClick={() => setSide(option)}
              className={cn(
                "rounded px-2 py-[3px] font-mono text-[12px] font-semibold tracking-[0.1em] transition-colors",
                side === option
                  ? option === "BUY"
                    ? "bg-[#0ecb81]/15 text-[#0ecb81]"
                    : "bg-[#f6465d]/15 text-[#f6465d]"
                  : "text-[#8d99a6] hover:text-[#c2c9d2]",
              )}
            >
              {option}
              {/* Spelled out: a trader scanning the bar should not have to
                  translate BUY into long in their head. */}
              <span className="ml-1 text-[10px] tracking-[0.06em] opacity-65">
                {option === "BUY" ? "long" : "short"}
              </span>
            </button>
          ))}
        </div>

        {/* order type */}
        <div className="flex items-center rounded-md border border-[#f2f5f9]/[0.10] bg-[#f2f5f9]/[0.03] p-0.5">
          {(["LIMIT", "MARKET"] as const).map((option) => (
            <button
              key={option}
              type="button"
              onClick={() => {
                setType(option);
                if (option === "MARKET" && spot) setPrice(spot.toFixed(digits));
              }}
              className={cn(
                "rounded px-2 py-[3px] font-mono text-[12px] tracking-[0.1em] transition-colors",
                type === option ? "bg-[#f2f5f9]/[0.10] text-[#f2f5f9]" : "text-[#8d99a6] hover:text-[#c2c9d2]",
              )}
            >
              {option === "LIMIT" ? "Limit" : "Market"}
            </button>
          ))}
        </div>

        {/* limit price */}
        <label className="flex items-center gap-1 rounded-md border border-[#f2f5f9]/[0.12] bg-[#12161d] px-1.5 py-[3px] focus-within:border-[#f0b90b]/50">
          <span className="font-mono text-[11px] tracking-[0.1em] text-[#8d99a6] uppercase">
            {type === "LIMIT" ? "limit" : "price"}
          </span>
          <input
            value={price}
            onChange={(event) => setPrice(event.target.value)}
            inputMode="decimal"
            disabled={type === "MARKET"}
            placeholder={plan ? undefined : "—"}
            aria-label={`${side} ${type === "LIMIT" ? "limit" : "market"} price`}
            className="w-[86px] bg-transparent text-right font-mono text-[12px] tabular-nums text-[#f2f5f9] outline-none disabled:text-[#8d99a6]"
          />
          <span className="flex flex-col leading-none">
            <button
              type="button"
              onClick={() => setPrice((entry + tick).toFixed(digits))}
              aria-label="Raise the limit price one tick"
              className="px-[2px] text-[11px] text-[#8d99a6] hover:text-[#f2f5f9]"
            >
              ▲
            </button>
            <button
              type="button"
              onClick={() => setPrice((entry - tick).toFixed(digits))}
              aria-label="Lower the limit price one tick"
              className="px-[2px] text-[11px] text-[#8d99a6] hover:text-[#f2f5f9]"
            >
              ▼
            </button>
          </span>
        </label>

        {/* size */}
        <label className="flex items-center gap-1 rounded-md border border-[#f2f5f9]/[0.12] bg-[#12161d] px-1.5 py-[3px] focus-within:border-[#f0b90b]/50">
          <span className="font-mono text-[11px] tracking-[0.1em] text-[#8d99a6] uppercase">size</span>
          <input
            value={size}
            onChange={(event) => setSize(event.target.value)}
            inputMode="decimal"
            aria-label="Order size"
            className="w-[54px] bg-transparent text-right font-mono text-[12px] tabular-nums text-[#f2f5f9] outline-none"
          />
        </label>

        {/* place / state */}
        <button
          type="button"
          onClick={() => void place()}
          disabled={!available || !validEntry || !validQty || !stopOk || busy}
          className={cn(
            "ml-auto flex items-center gap-1.5 rounded-md px-2.5 py-[5px] font-mono text-[12px] font-semibold tracking-[0.06em] transition-opacity disabled:opacity-45",
            side === "BUY"
              ? "bg-gradient-to-b from-[#3fd6a6] to-[#1c9a70] text-[#0b2620]"
              : "bg-gradient-to-b from-[#f4787f] to-[#c83842] text-[#2a0509]",
          )}
        >
          {busy ? <Loader2 className="h-3 w-3 animate-spin" /> : null}
          {available
            ? `Place ${side.toLowerCase()} ${type === "LIMIT" ? "limit" : "at market"}`
            : "No plan to place"}
        </button>

        <button
          type="button"
          onClick={onClose}
          aria-label="Close the order ticket"
          className="grid h-[22px] w-[22px] place-items-center rounded text-[#8d99a6] transition-colors hover:text-[#f2f5f9]"
        >
          <X className="h-3 w-3" />
        </button>
      </div>

      {/* the numbers the ticket is about to write down */}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-[#f2f5f9]/[0.06] px-3 py-1.5 font-mono text-[12px] text-[#8d99a6]">
        {/* The side leads every number here: entry, stop and targets mean nothing
            without knowing which way the position is taken. */}
        <span
          className={cn(
            "rounded px-1 py-[1px] text-[11px] font-semibold tracking-[0.1em] uppercase",
            side === "BUY" ? "bg-[#0ecb81]/12 text-[#0ecb81]" : "bg-[#f6465d]/12 text-[#f6465d]",
          )}
        >
          {side === "BUY" ? "long" : "short"}
        </span>
        {plan ? (
          <>
            <span>
              entry <span className="tabular-nums text-[#c2c9d2]">{fmtPrice(plan.entry, digits)}</span>
            </span>
            <span>
              stop <span className="tabular-nums text-[#c2c9d2]">{fmtPrice(plan.stop, digits)}</span>
            </span>
            <span>
              tp1 <span className="tabular-nums text-[#c2c9d2]">{fmtPrice(plan.tp1, digits)}</span>
            </span>
            <span>
              tp2 <span className="tabular-nums text-[#c2c9d2]">{fmtPrice(plan.tp2, digits)}</span>
            </span>
            {plan.tp3 != null ? (
              <span>
                tp3 <span className="tabular-nums text-[#c2c9d2]">{fmtPrice(plan.tp3, digits)}</span>
              </span>
            ) : null}
            {plan.tp4 != null ? (
              <span>
                tp4 <span className="tabular-nums text-[#c2c9d2]">{fmtPrice(plan.tp4, digits)}</span>
              </span>
            ) : null}
            {plan.tp5 != null ? (
              <span>
                tp5 <span className="tabular-nums text-[#c2c9d2]">{fmtPrice(plan.tp5, digits)}</span>
              </span>
            ) : null}
            {numbers ? (
              <>
                <span>
                  risk <span className="tabular-nums text-[#c2c9d2]">{fmtPrice(numbers.risk, digits)}</span>
                </span>
                <span>
                  R:R <span className="tabular-nums text-[#c2c9d2]">1:{numbers.rr.toFixed(2)}</span>
                </span>
                <span>
                  notional{" "}
                  <span className="tabular-nums text-[#c2c9d2]">
                    {numbers.notional.toLocaleString("en-US", { maximumFractionDigits: 0 })}
                  </span>
                </span>
                {type === "LIMIT" && Math.abs(numbers.offset) > 0 ? (
                  <span className={numbers.offset >= 0 ? "text-[#0ecb81]" : "text-[#f6465d]"}>
                    {numbers.offset >= 0 ? "better" : "worse"} by{" "}
                    <span className="tabular-nums">{fmtPrice(Math.abs(numbers.offset), digits)}</span> vs the read
                  </span>
                ) : null}
              </>
            ) : null}
            {!stopOk ? <span className="text-[#f6465d]">limit is on the wrong side of the stop</span> : null}
          </>
        ) : (
          <span className="text-[#8d99a6]">
            The ticket writes the read&apos;s own stop and targets — press Analyze first, then set any limit you like.
          </span>
        )}
        {plan && anchor ? (
          <button
            type="button"
            onClick={() => setPrice((plan?.entry ?? anchor).toFixed(digits))}
            className="ml-auto rounded border border-[#f2f5f9]/[0.10] px-1.5 py-[1px] text-[11px] tracking-[0.06em] text-[#8d99a6] uppercase transition-colors hover:border-[#f0b90b]/40 hover:text-[#f0b90b]"
          >
            use read entry
          </button>
        ) : null}
      </div>

      {error ? (
        <p className="border-t border-[#f6465d]/20 bg-[#f6465d]/[0.06] px-3 py-1.5 font-mono text-[12px] text-[#ffa8b0]">
          {error}
        </p>
      ) : null}
      {done ? (
        <p className="border-t border-[#0ecb81]/20 bg-[#0ecb81]/[0.06] px-3 py-1.5 font-mono text-[12px] text-[#7fe8c4]">
          recorded · {done}
        </p>
      ) : null}
    </div>
  );
}
