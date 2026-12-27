"use client";

/**
 * Chart AI — the compact right sidebar of the terminal.
 *
 * A general-purpose assistant (locked to Groq qwen3.8-27b) that can answer any
 * question, like ChatGPT. It is also chart-aware: each message carries the live
 * symbol/timeframe snapshot so chart questions use the real numbers on screen.
 * Follow-ups share one backend thread, so the conversation keeps its context.
 */

import { useEffect, useRef, useState } from "react";
import { ArrowUp, RotateCcw, Sparkles } from "lucide-react";
import { cn } from "@/lib/utils";
import { deskApi } from "@/lib/desk-api";
import type { ChartDrawing } from "@/lib/chart-drawings";

type Msg = { id: string; role: "user" | "ai"; text: string; note?: string | null };
type ChatModel = { provider: string; provider_label: string; model: string; default: boolean };
const modelKey = (provider: string, model: string) => `${provider}::${model}`;

/** Tiny safe markdown: bold, inline code and bullet lines from the model reply. */
function RichText({ text }: { text: string }) {
  return (
    <>
      {text.split("\n").map((raw, lineIndex) => {
        const bullet = /^\s*[-•*]\s+/.test(raw);
        const content = bullet ? raw.replace(/^\s*[-•*]\s+/, "") : raw;
        const parts = content.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
        const body = parts.map((part, index) => {
          if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
            return (
              <strong key={index} className="font-semibold text-[var(--d3-text)]">
                {part.slice(2, -2)}
              </strong>
            );
          }
          if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
            return (
              <code
                key={index}
                className="rounded bg-[var(--d3-surface)] px-1 font-mono text-[10.5px] text-[var(--d3-text)]"
              >
                {part.slice(1, -1)}
              </code>
            );
          }
          return <span key={index}>{part}</span>;
        });
        return (
          <span key={lineIndex} className={bullet ? "flex gap-1" : "block"}>
            {bullet ? (
              <span aria-hidden className="shrink-0 text-[var(--accent)]">
                •
              </span>
            ) : null}
            <span className={bullet ? "min-w-0 flex-1" : undefined}>{body}</span>
          </span>
        );
      })}
    </>
  );
}

const PROMPTS: { label: string; ask: string }[] = [
  { label: "Analyze chart", ask: "Analyze this chart: full ICT/SMC read and draw the key levels, structure and zones" },
  { label: "Explain setup", ask: "Explain this setup like a trading mentor" },
  { label: "Why no trade?", ask: "Why no trade?" },
  {
    label: "Draw ICT setup",
    ask: "Draw the ICT setup on this chart: LIQ, BOS, CHoCH, MSS, FVG and OB zones",
  },
  {
    label: "Draw long",
    ask: "Draw a long position setup on this chart with entry, stop loss and targets",
  },
  {
    label: "Draw short",
    ask: "Draw a short position setup on this chart with entry, stop loss and targets",
  },
  { label: "Key levels", ask: "Draw the key support and resistance levels on this chart" },
  { label: "Fib retracement", ask: "Draw the fibonacci retracement on this chart" },
  { label: "Trendlines", ask: "Draw the trendlines and channel on this chart" },
  { label: "Premium/discount", ask: "Draw the range with premium and discount zones" },
  { label: "Market structure", ask: "Map out and draw the current market structure: BOS, CHoCH and trends" },
  { label: "Invalidation", ask: "What would invalidate it?" },
];

export function ChartAi({
  symbol,
  timeframe,
  snapshot,
  ready,
  resetKey,
  onDrawings,
}: {
  symbol: string;
  timeframe: string;
  snapshot: Record<string, unknown>;
  ready: boolean;
  /** Changing symbol/timeframe/read starts a fresh conversation. */
  resetKey: string;
  /** Drawings the assistant returned for this ask, rendered on the chart. */
  onDrawings?: (drawings: ChartDrawing[]) => void;
}) {
  const [messages, setMessages] = useState<Msg[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Backend conversation id: lets follow-up questions carry their context.
  const [threadId, setThreadId] = useState<string | null>(null);
  const [models, setModels] = useState<ChatModel[]>([]);
  const [picked, setPicked] = useState<string>("");
  const listRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  // Bumped on reset and on every send: a reply that arrives after the trader
  // switched symbol or pressed Analyze must not land in the new conversation.
  const seqRef = useRef(0);

  useEffect(() => {
    seqRef.current += 1;
    setMessages([]);
    setThreadId(null);
    setError(null);
    setBusy(false);
  }, [resetKey]);

  useEffect(() => {
    let alive = true;
    deskApi
      .chatModels()
      .then((data) => {
        if (!alive) return;
        const list = data.models ?? [];
        setModels(list);
        const fallback = list.find((row) => row.default) ?? list[0];
        setPicked((current) => current || (fallback ? modelKey(fallback.provider, fallback.model) : ""));
      })
      .catch(() => {
        // The picker is optional: the desk still answers with its default model.
      });
    return () => {
      alive = false;
    };
  }, []);

  const selected = models.find((row) => modelKey(row.provider, row.model) === picked) ?? null;

  useEffect(() => {
    listRef.current?.scrollTo({ top: listRef.current.scrollHeight, behavior: "smooth" });
  }, [messages, busy]);

  async function send(question: string) {
    const text = question.trim();
    if (!text || busy) return;
    const seq = ++seqRef.current;
    setError(null);
    setDraft("");
    setMessages((prev) => [...prev, { id: `u${Date.now()}`, role: "user", text }]);
    setBusy(true);
    try {
      const reply = await deskApi.ask(text, false, {
        symbol,
        timeframe,
        snapshot,
        threadId,
        provider: selected?.provider ?? null,
        model: selected?.model ?? null,
      });
      if (seq !== seqRef.current) return;
      if (reply.thread_id) setThreadId(reply.thread_id);
      const drawn = Array.isArray(reply.drawings) ? reply.drawings : [];
      if (drawn.length) onDrawings?.(drawn);
      const drawnNote = drawn.length ? ` · drew ${drawn.length} on chart` : "";
      setMessages((prev) => [
        ...prev,
        {
          id: `a${Date.now()}`,
          role: "ai",
          text: reply.answer,
          note: (reply.model
            ? `${reply.provider ?? "desk"} · ${reply.model}`
            : reply.source === "rules"
              ? reply.fallback_reason
                ? `desk rules · ${reply.fallback_reason}`
                : "desk rules"
              : "") + drawnNote || null,
        },
      ]);
    } catch (err) {
      if (seq !== seqRef.current) return;
      setError(err instanceof Error ? err.message : "The assistant did not answer.");
    } finally {
      if (seq === seqRef.current) {
        setBusy(false);
        inputRef.current?.focus();
      }
    }
  }

  return (
    <aside className="app-enter relative flex min-h-0 w-full flex-col overflow-hidden border-t border-[var(--d3-line)] bg-[var(--d3-surface)] max-md:order-[8] md:h-full md:w-[262px] md:shrink-0 md:border-t-0 md:border-l lg:w-[272px] xl:w-[284px] 2xl:w-[294px]">
      {/* ── header ───────────────────────────────────────────── */}
      <header className="relative overflow-hidden border-b border-[var(--d3-line)] px-3 pt-2.5 pb-2.5">
        <span
          aria-hidden
          className="pointer-events-none absolute -top-12 -right-8 h-24 w-24 rounded-full"
          style={{
            background:
              "radial-gradient(circle, color-mix(in srgb, var(--accent) 24%, transparent), transparent 70%)",
          }}
        />
        <div className="relative flex items-center gap-2">
          <span
            className="grid h-7 w-7 shrink-0 place-items-center rounded-[9px] text-[#1a1408]"
            style={{
              background: "linear-gradient(140deg, #ffe6a8, var(--accent))",
              boxShadow: "0 6px 14px -8px var(--accent)",
            }}
            aria-hidden
          >
            <Sparkles className="h-[13px] w-[13px]" strokeWidth={2.1} />
          </span>
          <div className="min-w-0 flex-1">
            <h2 className="font-display text-[12.5px] leading-none font-semibold tracking-[-0.005em] text-[var(--d3-text)]">
              AI Chat
            </h2>
            <p className="mt-1 truncate font-mono text-[10px] leading-none tracking-[0.1em] text-[var(--d3-text-3)] uppercase">
              {symbol} · {timeframe} ·{" "}
              <span style={{ color: ready ? "var(--d3-jade)" : "var(--accent)" }}>
                {ready ? "chart aware" : "general"}
              </span>
            </p>
          </div>
          {models.length > 1 ? (
            <select
              value={picked}
              onChange={(event) => setPicked(event.target.value)}
              aria-label="Choose the AI chat model"
              title="Choose the AI chat model"
              className="h-6 max-w-[104px] shrink-0 truncate rounded-md border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-1 font-mono text-[9.5px] tracking-[0.04em] text-[var(--d3-text-3)] outline-none transition-colors hover:border-[var(--d3-line-2)] hover:text-[var(--d3-text)]"
            >
              {models.map((row) => (
                <option key={modelKey(row.provider, row.model)} value={modelKey(row.provider, row.model)}>
                  {row.provider_label} · {row.model}
                </option>
              ))}
            </select>
          ) : null}
          {messages.length ? (
            <button
              type="button"
              onClick={() => {
                setMessages([]);
                setThreadId(null);
                setError(null);
              }}
              aria-label="Start a new conversation"
              className="grid h-6 w-6 shrink-0 place-items-center rounded-md border border-[var(--d3-line)] text-[var(--d3-text-3)] transition-colors hover:border-[var(--d3-line-2)] hover:text-[var(--d3-text)]"
            >
              <RotateCcw className="h-[11px] w-[11px]" />
            </button>
          ) : null}
        </div>
      </header>

      {/* ── thread ───────────────────────────────────────────── */}
      <div ref={listRef} className="deck-scroll min-h-0 flex-1 overflow-y-auto px-3 py-2.5">
        {messages.length === 0 && !busy ? (
          <div>
            <p className="text-[11.5px] leading-[1.55] text-[var(--d3-text-3)]">
              Your trading mentor & analyst. Ask about ICT, SMC, price action, indicators, risk —
              or say &ldquo;draw the setup&rdquo; and I&apos;ll annotate the chart.
            </p>
            <div className="mt-2 grid grid-cols-2 gap-1.5">
              {PROMPTS.map((prompt) => (
                <button
                  key={prompt.label}
                  type="button"
                  onClick={() => void send(prompt.ask)}
                  title={prompt.ask}
                  className="group flex items-center gap-1.5 rounded-lg border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-2 py-1.5 text-left text-[11px] leading-tight font-medium text-[var(--d3-text-2)] transition-colors hover:border-[color-mix(in_srgb,var(--accent)_40%,transparent)] hover:text-[var(--d3-text)]"
                >
                  <span
                    aria-hidden
                    className="h-1 w-1 shrink-0 rounded-full bg-[var(--accent)] opacity-60 transition-opacity group-hover:opacity-100"
                  />
                  <span className="min-w-0 truncate">{prompt.label}</span>
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="space-y-2">
            {messages.map((message) =>
              message.role === "user" ? (
                <div key={message.id} className="flex justify-end">
                  <p
                    className="max-w-[90%] rounded-[12px] rounded-br-[3px] px-2.5 py-1.5 text-[11.5px] leading-[1.55] font-medium text-[var(--d3-text)]"
                    style={{
                      background: "color-mix(in srgb, var(--accent) 16%, var(--d3-surface-2))",
                      border: "1px solid color-mix(in srgb, var(--accent) 28%, transparent)",
                    }}
                  >
                    {message.text}
                  </p>
                </div>
              ) : (
                <div key={message.id} className="flex gap-1.5">
                  <span
                    className="mt-[2px] grid h-5 w-5 shrink-0 place-items-center rounded-md text-[#1a1408]"
                    style={{ background: "linear-gradient(140deg, #ffe6a8, var(--accent))" }}
                    aria-hidden
                  >
                    <Sparkles className="h-[10px] w-[10px]" strokeWidth={2.1} />
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="rounded-[12px] rounded-tl-[3px] border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-2.5 py-1.5">
                      <div className="text-[11.5px] leading-[1.55] whitespace-pre-wrap text-[var(--d3-text-2)]">
                        <RichText text={message.text} />
                      </div>
                    </div>
                    {message.note ? (
                      <p
                        title={message.note}
                        className="mt-0.5 truncate px-0.5 font-mono text-[9.5px] tracking-[0.06em] text-[var(--d3-text-3)] uppercase"
                      >
                        {message.note}
                      </p>
                    ) : null}
                  </div>
                </div>
              ),
            )}

            {busy ? (
              <div className="flex gap-1.5">
                <span
                  className="mt-[2px] grid h-5 w-5 shrink-0 place-items-center rounded-md text-[#1a1408]"
                  style={{ background: "linear-gradient(140deg, #ffe6a8, var(--accent))" }}
                  aria-hidden
                >
                  <Sparkles className="h-[10px] w-[10px] animate-pulse" strokeWidth={2.1} />
                </span>
                <div className="flex items-center gap-1 rounded-[12px] rounded-tl-[3px] border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-2.5 py-2">
                  {[0, 1, 2].map((dot) => (
                    <span
                      key={dot}
                      className="h-1 w-1 animate-bounce rounded-full bg-[var(--accent)]"
                      style={{ animationDelay: `${dot * 120}ms` }}
                    />
                  ))}
                </div>
              </div>
            ) : null}
          </div>
        )}

        {error ? (
          <p className="mt-2 rounded-lg border border-[color-mix(in_srgb,var(--bear)_30%,transparent)] bg-[var(--bear-soft)] px-2 py-1.5 text-[11px] leading-snug text-[var(--bear)]">
            {error}
          </p>
        ) : null}
      </div>

      {/* ── composer ─────────────────────────────────────────── */}
      <div className="border-t border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-2.5 py-2">
        <form
          onSubmit={(event) => {
            event.preventDefault();
            void send(draft);
          }}
          className={cn(
            "flex items-center gap-1.5 rounded-[11px] border border-[var(--d3-line)] bg-[var(--d3-surface)] px-2 py-1 transition-colors",
            "focus-within:border-[color-mix(in_srgb,var(--accent)_45%,transparent)]",
          )}
        >
          <input
            ref={inputRef}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            placeholder={`Ask or say "draw…" (${symbol} ${timeframe})`}
            aria-label="Message the AI assistant"
            maxLength={2000}
            className="min-w-0 flex-1 bg-transparent py-0.5 text-[11.5px] leading-snug text-[var(--d3-text)] outline-none placeholder:text-[var(--d3-text-3)]"
          />
          <button
            type="submit"
            disabled={busy || !draft.trim()}
            aria-label="Send question"
            className="grid h-6 w-6 shrink-0 place-items-center rounded-md text-[#1a1408] transition-transform hover:scale-[1.05] disabled:cursor-not-allowed disabled:opacity-40"
            style={{ background: "linear-gradient(140deg, #ffe6a8, var(--accent))" }}
          >
            <ArrowUp className="h-3 w-3" strokeWidth={2.5} />
          </button>
        </form>
        <p className="mt-1 px-0.5 font-mono text-[9.5px] tracking-[0.05em] text-[var(--d3-text-3)]">
          {selected ? `${selected.provider_label} ${selected.model}` : "Groq qwen3.8-27b"} · general chat · not advice
        </p>
      </div>
    </aside>
  );
}
