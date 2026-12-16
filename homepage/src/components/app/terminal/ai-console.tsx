"use client";

/**
 * SABAY ANALYTICS — right-hand AI console.
 *
 * Two tabs, like the reference workspace: Chat (ask about the symbol on screen)
 * and Trade (the live read, framed as a card). Answers are composed from the
 * analysis payload and the live quote — every number in a reply can be traced to
 * the same bars the chart draws, and "no read" says so instead of guessing.
 */

import { useEffect, useRef, useState } from "react";
import { ArrowUp, ShieldQuestion, Sparkles } from "lucide-react";
import { cn } from "@/lib/utils";
import { fmtChange, fmtPrice, type LiveQuote } from "@/lib/market";
import type { AiRead, EconEvent, Reasoning } from "@/lib/analysis-types";

type Message = { id: string; role: "ai" | "you"; text: string; meta?: string };

const SUGGESTIONS = ["Analyze this chart", "Best setups now", "Market outlook", "Risk check"];

function until(ts: number, now: number) {
  const minutes = Math.round((ts - now) / 60_000);
  if (minutes <= 0) return "released";
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  return hours < 24 ? `${hours}h ${minutes % 60}m` : `${Math.floor(hours / 24)}d`;
}

export function AiConsole({
  symbol,
  label,
  timeframe,
  digits,
  quote,
  reasoning,
  events,
  now,
  busy,
  risk,
  focus = 0,
  aiRead = null,
  aiBusy = false,
  onAnalyze,
}: {
  symbol: string;
  label: string;
  timeframe: string;
  digits: number;
  quote: LiveQuote | undefined;
  reasoning: Reasoning | null;
  events: EconEvent[];
  now: number;
  busy: boolean;
  risk: string;
  focus?: number;
  aiRead?: AiRead | null;
  aiBusy?: boolean;
  onAnalyze: () => Promise<Reasoning | null>;
}) {
  const [tab, setTab] = useState<"chat" | "trade">("chat");
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const [thinking, setThinking] = useState(false);
  const scroller = useRef<HTMLDivElement>(null);
  const composer = useRef<HTMLTextAreaElement>(null);

  const decision = reasoning?.decision;
  const noTrade = !decision || decision.direction === "NO TRADE";
  const nextEvent = now ? events.filter((event) => event.ts > now).sort((a, b) => a.ts - b.ts)[0] : undefined;

  useEffect(() => {
    scroller.current?.scrollTo({ top: scroller.current.scrollHeight, behavior: "smooth" });
  }, [messages.length, busy, thinking]);

  useEffect(() => {
    if (focus) composer.current?.focus();
  }, [focus]);

  /* The reply is a real model turn: the backend builds the prompt from this
     exact read and quote, so every number in the answer is the desk's own. */
  async function askModel(question: string): Promise<{ text: string; meta: string }> {
    try {
      const response = await fetch("/api/desk/markets/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question, symbol, timeframe, risk }),
      });
      const body = await response.json();
      if (!body?.ok) throw new Error(body?.error?.message ?? "the model did not answer");
      const data = body.data as {
        answer: string;
        engine: string;
        model: string | null;
        provider: string | null;
        elapsed_ms: number;
        error?: string;
      };
      const meta =
        data.engine === "llm"
          ? `${data.provider} · ${data.model} · ${data.elapsed_ms}ms`
          : "deterministic fallback · model providers unavailable";
      const clean = data.answer.replace(/\*\*/g, "").replace(/`/g, "").replace(/^\s*[-*]\s+/gm, "· ").trim();
      return { text: clean, meta };
    } catch (cause) {
      return {
        text: cause instanceof Error ? cause.message : "The model request failed.",
        meta: "request failed",
      };
    }
  }

  async function send(text: string) {
    const clean = text.trim();
    if (!clean || thinking) return;
    setMessages((prev) => [...prev, { id: `you-${Date.now()}`, role: "you", text: clean }]);
    setDraft("");
    setThinking(true);
    try {
      const reply = await askModel(clean);
      setMessages((prev) => [...prev, { id: `ai-${Date.now()}`, role: "ai", text: reply.text, meta: reply.meta }]);
    } finally {
      setThinking(false);
    }
  }

  return (
    <aside className="flex w-[300px] shrink-0 flex-col border-l border-white/[0.07] bg-[#0A0E15]">
      <div className="flex items-center gap-1 border-b border-white/[0.07] px-2.5 py-2">
        {(["chat", "trade"] as const).map((option) => (
          <button
            key={option}
            type="button"
            onClick={() => setTab(option)}
            className={cn(
              "rounded px-2 py-[3px] font-mono text-[12px] tracking-[0.1em] uppercase transition-colors",
              tab === option ? "bg-white/[0.09] text-[#f1e5cd]" : "text-[#7d8b9c] hover:text-[#cfdae6]",
            )}
          >
            {option === "chat" ? "Chat" : "Trade"}
          </button>
        ))}
        <span className="ml-auto flex items-center gap-1 font-mono text-[11px] tracking-[0.08em] text-[#0ecb81] uppercase">
          <span className={cn("h-1.5 w-1.5 rounded-full", quote ? "bg-[#0ecb81]" : "bg-[#f6465d]")} />
          {quote ? "Online" : "Feed offline"}
        </span>
      </div>

      <div className="flex items-center gap-1 border-b border-white/[0.06] px-2.5 py-1.5">
        <span className="font-mono text-[11px] tracking-[0.12em] text-[#8b9aac] uppercase">Context</span>
        <span className="rounded border border-white/[0.08] px-1 font-mono text-[11px] text-[#dbe5ef]">{symbol}</span>
        <span className="rounded border border-white/[0.08] px-1 font-mono text-[11px] text-[#dbe5ef]">{timeframe}</span>
        <span className="ml-auto flex items-center gap-1 font-mono text-[11px] text-[#7d8b9c]">
          <span className="h-1 w-1 rounded-full bg-[#e3af35]" />
          Watching
        </span>
      </div>

      {tab === "chat" ? (
        <>
          <div ref={scroller} className="min-h-0 flex-1 space-y-2 overflow-y-auto px-2.5 py-2.5">
            <div className="rounded-md border border-white/[0.07] bg-[#101013] p-2">
              <p className="flex items-center gap-1.5 font-mono text-[11px] text-[#e9eff6]">
                <Sparkles className="h-3 w-3 text-[#e3af35]" />
                Hey, I&apos;m SABAY AI — ask me anything about {symbol} or the market.
              </p>
              <p className="mt-1 font-mono text-[11px] leading-relaxed text-[#a1a1aa]">
                {quote ? `Spot ${fmtPrice(quote.price, digits)} (${fmtChange(quote.change_pct)}).` : "Waiting for a quote."}{" "}
                {nextEvent ? `Next release: ${nextEvent.country} ${nextEvent.short || nextEvent.title} in ${until(nextEvent.ts, now)}.` : ""}
              </p>
            </div>

            <AiReadCard read={aiRead} busy={aiBusy} digits={digits} />

            {messages.map((message) => (
              <div
                key={message.id}
                className={cn(
                  "rounded-md border p-2 font-mono text-[11px] leading-relaxed",
                  message.role === "ai"
                    ? "border-white/[0.07] bg-[#181d26] text-[#c2cfdd]"
                    : "ml-6 border-[#e3af35]/25 bg-[#e3af35]/[0.07] text-[#e9dcc0]",
                )}
              >
                {message.text}
                {message.meta ? (
                  <span className="mt-1 block font-mono text-[11px] tracking-[0.06em] text-[#414d5c]">{message.meta}</span>
                ) : null}
              </div>
            ))}

            {thinking || busy ? (
              <p className="flex items-center gap-1.5 font-mono text-[11px] text-[#a1a1aa]">
                <span className="h-1.5 w-1.5 rounded-full bg-current" /> {thinking ? "asking the model…" : "reading the bars…"}
              </p>
            ) : null}
          </div>

          <div className="flex flex-wrap gap-1 border-t border-white/[0.06] px-2.5 py-2">
            {SUGGESTIONS.map((suggestion) => (
              <button
                key={suggestion}
                type="button"
                onClick={() => void send(suggestion)}
                className="rounded-full border border-white/[0.09] px-1.5 py-[2px] font-mono text-[11px] text-[#a1a1aa] transition-colors hover:border-[#e3af35]/40 hover:text-[#e9dcc0]"
              >
                {suggestion}
              </button>
            ))}
          </div>

          <form
            onSubmit={(event) => {
              event.preventDefault();
              void send(draft);
            }}
            className="flex items-end gap-1.5 border-t border-white/[0.06] p-2"
          >
            <textarea
              ref={composer}
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey) {
                  event.preventDefault();
                  void send(draft);
                }
              }}
              rows={2}
              placeholder={`Ask about ${symbol}, a level or your alerts…`}
              className="min-h-[42px] flex-1 resize-none rounded border border-white/[0.08] bg-[#101013] px-2 py-1.5 font-mono text-[11px] leading-relaxed text-[#dbe5ef] placeholder:text-[#8b9aac] focus:outline-none"
            />
            <button
              type="submit"
              aria-label="Send"
              className="grid h-7 w-7 place-items-center rounded-full bg-[#0ecb81] text-[#0c2a1e] transition-transform hover:scale-105"
            >
              <ArrowUp className="h-3.5 w-3.5" />
            </button>
          </form>
        </>
      ) : (
        <div className="min-h-0 flex-1 overflow-y-auto p-2.5">
          {reasoning ? (
            <div className="space-y-2">
              <div className="rounded-md border border-white/[0.08] bg-[#101013] p-2">
                <div className="flex items-baseline justify-between">
                  <span className="font-mono text-[11px] tracking-[0.12em] text-[#8b9aac] uppercase">Decision</span>
                  <span className="font-mono text-[11px] text-[#a1a1aa]">{decision!.confidence}%</span>
                </div>
                <p
                  className={cn(
                    "font-display text-[20px] font-extrabold tracking-[-0.02em]",
                    noTrade ? "text-[#a1a1aa]" : decision!.direction === "BUY" ? "text-[#0ecb81]" : "text-[#f6465d]",
                  )}
                >
                  {decision!.direction}
                </p>
                {!noTrade ? (
                  <div className="mt-1 grid grid-cols-2 gap-1">
                    {[
                      ["Entry", decision!.entry, "#e6edf6"],
                      ["Stop", decision!.stop, "var(--bear)"],
                      ["TP 1", decision!.tp1, "var(--bull)"],
                      ["TP 2", decision!.tp2, "var(--bull)"],
                    ].map(([key, value, colour]) => (
                      <div key={key as string} className="rounded border border-white/[0.06] px-1.5 py-1">
                        <p className="font-mono text-[11px] tracking-[0.1em] text-[#8b9aac] uppercase">{key}</p>
                        <p className="font-mono text-[11px] tabular-nums" style={{ color: colour as string }}>
                          {fmtPrice(value as number, digits)}
                        </p>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="mt-1 font-mono text-[11px] leading-relaxed text-[#7d8b9c]">
                    No card. Evidence did not clear the threshold on this bar.
                  </p>
                )}
              </div>

              <div className="rounded-md border border-white/[0.07] bg-[#101013] p-2">
                <p className="font-mono text-[11px] tracking-[0.12em] text-[#8b9aac] uppercase">Why</p>
                <ul className="mt-1 space-y-1">
                  {reasoning.main_reasons.slice(0, 3).map((reason) => (
                    <li key={reason} className="font-mono text-[11px] leading-relaxed text-[#c2cfdd]">
                      · {reason}
                    </li>
                  ))}
                </ul>
              </div>

              <div className="rounded-md border border-white/[0.07] bg-[#101013] p-2">
                <p className="flex items-center gap-1 font-mono text-[11px] tracking-[0.12em] text-[#8b9aac] uppercase">
                  <ShieldQuestion className="h-2.5 w-2.5" /> Invalidation
                </p>
                <ul className="mt-1 space-y-1">
                  {reasoning.invalidation.slice(0, 3).map((rule) => (
                    <li key={rule} className="font-mono text-[11px] leading-relaxed text-[#a1a1aa]">
                      · {rule}
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          ) : (
            <p className="grid h-40 place-items-center px-4 text-center font-mono text-[11px] leading-relaxed text-[#a1a1aa]">
              Press Analyze and the card lands here: direction, entry, stop, targets.
            </p>
          )}
        </div>
      )}

      <div className="border-t border-white/[0.06] px-2.5 py-1.5">
        <p className="font-mono text-[11px] leading-relaxed tracking-[0.04em] text-[#414d5c]">
          {reasoning ? `${reasoning.sources.engine} · ${reasoning.bars} closed bars` : "waiting for a read"} · analysis, not advice
        </p>
      </div>
    </aside>
  );
}

/**
 * The LLM desk read. It shows what the model actually said plus the provenance:
 * which provider answered, how many engines ran, and how old each headline is.
 * A fallback is labelled as a fallback — never dressed up as a model answer.
 */
function AiReadCard({ read, busy, digits }: { read: AiRead | null; busy: boolean; digits: number }) {
  if (busy && !read) {
    return (
      <div className="rounded-md border border-[#e3af35]/25 bg-[#e3af35]/[0.05] p-2">
        <p className="flex items-center gap-1.5 font-mono text-[11px] text-[#e9dcc0]">
          <span className="h-1.5 w-1.5 rounded-full bg-current" /> reading engines, macro and headlines…
        </p>
      </div>
    );
  }
  if (!read) return null;
  if (!read.available) {
    return (
      <div className="rounded-md border border-white/[0.07] bg-[#101013] p-2">
        <p className="font-mono text-[11px] text-[#a1a1aa]">AI read unavailable: {read.reason ?? "no bars"}</p>
      </div>
    );
  }

  const llm = read.engine === "llm";
  const tone = read.side === "BUY" ? "var(--bull)" : read.side === "SELL" ? "var(--bear)" : "#a1a1aa";
  return (
    <div className="rounded-md border border-[#e3af35]/25 bg-[#e3af35]/[0.05] p-2">
      <div className="flex items-center gap-1.5">
        <Sparkles className="h-3 w-3 text-[#e3af35]" />
        <span className="font-mono text-[11px] tracking-[0.12em] text-[#e3af35] uppercase">AI read</span>
        <span className="ml-auto font-mono text-[11px] text-[#a1a1aa]">
          {llm ? `${read.provider} · ${read.elapsed_ms}ms` : "fallback · deterministic"}
        </span>
      </div>

      <div className="mt-1 flex items-baseline gap-2">
        <span className="font-display text-[16px] font-extrabold" style={{ color: tone }}>
          {read.side === "NO_TRADE" || read.side === "NO_SETUP" ? "NO SETUP" : read.side}
        </span>
        <span className="font-mono text-[11px] text-[#a1a1aa]">
          {Math.round(read.confidence * 100)}% · {read.context.engines_run} engines · {read.context.news.count} headlines
        </span>
      </div>

      <p className="mt-1 font-mono text-[11px] leading-relaxed text-[#dbe5ef]">{read.thesis}</p>

      {read.levels ? (
        <div className="mt-1 grid grid-cols-4 gap-1">
          {([
            ["entry", read.levels.entry, "#e6edf6"],
            ["stop", read.levels.stop, "var(--bear)"],
            ["tp1", read.levels.tp1, "var(--bull)"],
            ["tp2", read.levels.tp2, "var(--bull)"],
          ] as [string, number, string][]).map(([key, value, colour]) => (
            <div key={key} className="rounded border border-white/[0.06] px-1 py-[2px]">
              <p className="font-mono text-[11px] tracking-[0.1em] text-[#8b9aac] uppercase">{key}</p>
              <p className="font-mono text-[11px] tabular-nums" style={{ color: colour }}>
                {fmtPrice(value, digits)}
              </p>
            </div>
          ))}
        </div>
      ) : null}

      {read.news_read ? (
        <div className="mt-1.5">
          <p className="font-mono text-[11px] tracking-[0.12em] text-[#8b9aac] uppercase">News</p>
          <p className="font-mono text-[11px] leading-relaxed text-[#a1a1aa]">{read.news_read}</p>
          <ul className="mt-1 space-y-[1px]">
            {read.context.news.items.slice(0, 3).map((item) => (
              <li key={item.title} className="font-mono text-[11px] leading-relaxed text-[#6d7b8b]">
                · {item.title.length > 74 ? `${item.title.slice(0, 74)}…` : item.title}{" "}
                <span className="text-[#414d5c]">
                  [{item.source}, {item.age_minutes}m]
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {read.macro_read ? (
        <div className="mt-1.5">
          <p className="font-mono text-[11px] tracking-[0.12em] text-[#8b9aac] uppercase">Macro</p>
          <p className="font-mono text-[11px] leading-relaxed text-[#a1a1aa]">{read.macro_read}</p>
        </div>
      ) : null}

      {read.risks.length ? (
        <ul className="mt-1 space-y-[1px]">
          {read.risks.slice(0, 2).map((risk) => (
            <li key={risk} className="font-mono text-[11px] leading-relaxed text-[#6d7b8b]">
              ! {risk}
            </li>
          ))}
        </ul>
      ) : null}

      {read.gate ? (
        <p className="mt-1 rounded border border-[#f0b96f]/25 bg-[#f0b96f]/[0.06] px-1 py-[2px] font-mono text-[11px] leading-relaxed text-[#e6c795]">
          gate: {read.gate}
        </p>
      ) : null}
      {read.error ? (
        <p className="mt-1 font-mono text-[11px] leading-relaxed text-[#8a6f6f]">model: {read.error}</p>
      ) : null}
    </div>
  );
}
