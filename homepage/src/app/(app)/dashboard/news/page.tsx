"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { Clock3, ExternalLink, Radio, RefreshCw } from "lucide-react";

import { Async } from "@/components/app/async";
import { LangToggle } from "@/components/app/lang-toggle";
import { LiveNewswire } from "@/components/app/news/desk-blocks";
import { Badge, Empty, PageHead, Panel, SectionTitle, Tabs } from "@/components/app/ui";
import { deskApi, type NewsFeed, type NewsRow } from "@/lib/desk-api";
import { useApi } from "@/lib/use-api";
import { useTranslate } from "@/lib/use-translate";
import { cn } from "@/lib/utils";

const TAGS = ["All", "War", "Macro", "Commodities", "Crypto", "FX", "Equities"];

/** The three views of the same wire: everything, the loud part, and the log. */
type Mode = "all" | "breaking" | "hot" | "wire";

const MODES: { id: Mode; label: string; hint: string }[] = [
  { id: "all", label: "All", hint: "every headline, newest first" },
  { id: "breaking", label: "Breaking", hint: "last 45 minutes, or flagged by the feed" },
  { id: "hot", label: "Hot", hint: "the headlines the feed flagged hot" },
  { id: "wire", label: "Live wire", hint: "timestamped log of the wire" },
];

const BREAKING_WINDOW_MS = 45 * 60_000;

function ageLabel(ms: number): string {
  const delta = Date.now() - ms;
  if (!Number.isFinite(delta) || delta < 0) return "just now";
  const minutes = Math.round(delta / 60_000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.round(hours / 24)}d ago`;
}

function stamp(ms: number): string {
  return new Date(ms).toLocaleTimeString("en-US", {
    timeZone: "Asia/Phnom_Penh",
    hour: "numeric",
    minute: "2-digit",
    hour12: true,
  });
}

/** Cambodia time, 12-hour — the desk's own clock. */
function nowKh(): string {
  return new Date().toLocaleTimeString("en-US", {
    timeZone: "Asia/Phnom_Penh",
    hour: "numeric",
    minute: "2-digit",
    second: "2-digit",
    hour12: true,
  });
}

export default function NewsPage() {
  const [tag, setTag] = useState("All");
  const [mode, setMode] = useState<Mode>("all");
  // 15 s, not 60: a headline that lands now must appear now. The API refreshes its
  // own RSS cache every 45 s, so this poll always has something new to read.
  const news = useApi(() => deskApi.news(60, tag), [tag], { pollMs: 15_000 });
  const { lang, setLang, tr, ensure, busy, error: trError, provider } = useTranslate();
  const [, setTick] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => setTick((value) => value + 1), 1000);
    return () => clearInterval(timer);
  }, []);

  // Khmer is translated once per headline: the feed polls every 15 s and the same
  // sentence must not be sent to a model again.
  const headlines = useMemo(() => news.data?.items ?? [], [news.data]);
  useEffect(() => {
    if (lang !== "km") return;
    void ensure(headlines.flatMap((item) => [item.headline_en, item.summary ?? ""]));
  }, [lang, ensure, headlines]);

  // Which headlines arrived since the previous poll, for the wire's NEW marker.
  // The first poll only seeds the set: a page load is not news.
  const seen = useRef<Set<string> | null>(null);
  const [fresh, setFresh] = useState<Set<string>>(new Set());
  useEffect(() => {
    if (!news.data) return;
    const ids = news.data.items.map((item: NewsRow) => item.id);
    if (seen.current === null) {
      seen.current = new Set(ids);
      return;
    }
    const arrived = ids.filter((id) => !seen.current?.has(id));
    for (const id of ids) seen.current.add(id);
    if (arrived.length) setFresh(new Set(arrived));
  }, [news.data]);
  useEffect(() => {
    if (!fresh.size) return;
    const timer = setTimeout(() => setFresh(new Set()), 60_000);
    return () => clearTimeout(timer);
  }, [fresh]);

  // One list, three cuts of it — no second copy of the same headlines on the page.
  const counts = useMemo(() => {
    const breaking = headlines.filter(
      (item) => Date.now() - item.published_at < BREAKING_WINDOW_MS || item.hot,
    ).length;
    const hot = headlines.filter((item) => item.hot).length;
    return { all: headlines.length, breaking, hot, wire: headlines.length };
  }, [headlines]);

  const visible = useMemo(() => {
    if (mode === "breaking") {
      return headlines
        .filter((item) => Date.now() - item.published_at < BREAKING_WINDOW_MS || item.hot)
        .sort((a, b) => b.published_at - a.published_at);
    }
    if (mode === "hot") {
      return headlines.filter((item) => item.hot).sort((a, b) => b.published_at - a.published_at);
    }
    if (mode === "wire") {
      return [...headlines].sort((a, b) => b.published_at - a.published_at);
    }
    return headlines;
  }, [headlines, mode]);

  const emptyCopy =
    mode === "breaking"
      ? "Nothing has broken in the last 45 minutes — the wire is quiet, which is not the same as a slow desk."
      : mode === "hot"
        ? "The feed has not flagged anything hot in this window."
        : "No headlines in this topic right now.";

  return (
    <div className="space-y-5">
      <PageHead
        eyebrow="News"
        title="What moved, and when"
        sub="Live headlines from public newsroom feeds, each with its publisher, its own publication time and a link to the article. The desk writes nothing. Khmer is a translation shown under the original, never instead of it."
        right={
          <>
            <Badge tone="gold">
              <Clock3 className="h-3 w-3" /> {nowKh()} Cambodia
            </Badge>
            <button
              type="button"
              onClick={news.reload}
              className="inline-flex min-h-6 items-center gap-1.5 rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.14%,transparent)] px-2.5 py-1.5 font-mono text-[12px] tracking-[0.1em] text-[var(--d3-text-2)] uppercase hover:border-[#f0b90b]/40"
            >
              <RefreshCw className={cn("h-3 w-3", news.loading && "animate-spin")} /> refresh
            </button>
          </>
        }
      />

      {/* The one toolbar: how the wire is cut, then the topic. Both are filters on
          the same list, so they sit on the same line instead of stacking panels. */}
      <div className="flex flex-wrap items-center gap-2">
        <Radio className={cn("h-3.5 w-3.5", mode === "wire" ? "animate-pulse text-[var(--d3-jade)]" : "text-[var(--d3-text-3)]")} />
        <div className="flex items-center rounded-lg border border-[color-mix(in_srgb,var(--d3-text)_0.12%,transparent)] bg-[color-mix(in_srgb,var(--d3-text)_0.03%,transparent)] p-0.5" role="group" aria-label="News view">
          {MODES.map((option) => {
            const active = mode === option.id;
            const tone =
              option.id === "breaking"
                ? active
                  ? "bg-[#f6465d]/15 text-[#f78a92]"
                  : "text-[var(--d3-text-3)] hover:text-[#f78a92]"
                : option.id === "hot"
                  ? active
                    ? "bg-[#ff9f43]/15 text-[#f5cd8e]"
                    : "text-[var(--d3-text-3)] hover:text-[#f5cd8e]"
                  : active
                    ? "bg-[#f0b90b]/15 text-[var(--accent)]"
                    : "text-[var(--d3-text-3)] hover:text-[var(--d3-text-2)]";
            return (
              <button
                key={option.id}
                type="button"
                onClick={() => setMode(option.id)}
                aria-pressed={active}
                title={option.hint}
                className={cn(
                  "flex items-center gap-1.5 rounded-md px-2 py-[3px] font-mono text-[12px] tracking-[0.08em] uppercase transition-colors",
                  tone,
                )}
              >
                {option.id === "breaking" ? (
                  <span aria-hidden className="relative flex h-1.5 w-1.5">
                    <span className={cn("absolute inline-flex h-full w-full rounded-full bg-[#f6465d]", active && "animate-ping opacity-60")} />
                    <span className="relative inline-flex h-1.5 w-1.5 rounded-full bg-[#f6465d]" />
                  </span>
                ) : null}
                {option.label}
                <span className="tabular-nums opacity-70">{counts[option.id]}</span>
              </button>
            );
          })}
        </div>
        <span className="mx-1 h-4 w-px bg-[#f2f5f9]/10" />
        <Tabs tabs={TAGS} active={tag} onChange={setTag} />
        <span className="mx-1 h-4 w-px bg-[#f2f5f9]/10" />
        <LangToggle lang={lang} onChange={setLang} busy={busy} provider={provider} error={trError} />
      </div>

      <Async query={news}>
        {(data: NewsFeed) => (
          <>
            <FeedLine data={data} />

            {mode === "wire" ? (
              <Panel className="!p-0">
                <div className="p-3">
                  <LiveNewswire
                    items={visible}
                    fresh={fresh}
                    khmer={lang === "km" ? (text: string) => tr(text) ?? null : undefined}
                  />
                </div>
              </Panel>
            ) : (
              <Panel className="!p-0">
                {visible.length === 0 ? (
                  <div className="p-6">
                    <Empty>
                      {data.available
                        ? emptyCopy
                        : data.error ?? "Newsroom feeds are unavailable — nothing is shown rather than a remembered headline."}
                    </Empty>
                  </div>
                ) : (
                  <ul className="divide-y divide-[color-mix(in_srgb,var(--d3-text)_0.08%,transparent)]">
                    {visible.map((item) => {
                      const breaking = Date.now() - item.published_at < BREAKING_WINDOW_MS;
                      // One accent per row, by urgency: coral = breaking,
                      // amber = hot, quiet edge otherwise. The edge is inline
                      // because the list's border shorthand wins over a
                      // border-l-* utility.
                      const hot = Boolean(item.hot);
                      const edge = breaking ? "rgba(246,70,93,0.8)" : hot ? "rgba(255,159,67,0.7)" : "rgba(255,255,255,0.14)";
                      return (
                        <li
                          key={item.id}
                          className={cn(
                            "border-l-2 px-5 py-3.5 transition-colors hover:bg-[color-mix(in_srgb,var(--d3-text)_0.03%,transparent)]",
                            breaking && "bg-[#f6465d]/[0.04]",
                          )}
                          style={{ borderLeftColor: edge }}
                        >
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="rounded-full border border-white/[0.09] bg-white/[0.03] px-2 py-[2px] font-mono text-[10px] tracking-[0.1em] text-[var(--d3-text-2)] uppercase">
                              {item.tag}
                            </span>
                            {mode === "breaking" && breaking ? <Badge tone="bear">breaking</Badge> : null}
                            {item.hot ? <Badge tone="warn">last hour</Badge> : null}
                            <span className="font-mono text-[12px] text-[var(--d3-text-2)]">{item.source}</span>
                            <span className="font-mono text-[12px] text-[var(--d3-text-3)]" title={stamp(item.published_at)}>
                              {ageLabel(item.published_at)}
                            </span>
                          </div>
                          <a
                            href={item.url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="group mt-1.5 flex items-start gap-1.5 text-[15px] leading-snug text-[var(--d3-text)] hover:text-[var(--accent)]"
                          >
                            <span>{item.headline_en}</span>
                            <ExternalLink className="mt-[3px] h-3 w-3 shrink-0 text-[#a8ac9e] group-hover:text-[var(--accent)]" />
                          </a>
                          {lang === "km" ? (
                            <p lang="km" className="km-text mt-1 text-[15px] text-[#e9ede5]">
                              {tr(item.headline_en) ?? (
                                <span className="font-mono text-[12px] text-[var(--d3-text-3)]">translating…</span>
                              )}
                            </p>
                          ) : null}
                          {item.summary ? (
                            <p lang={lang === "km" ? "km" : undefined} className={lang === "km" ? "km-text mt-1 line-clamp-2 text-[14px] text-[var(--d3-text-3)]" : "mt-1 line-clamp-2 text-[14px] leading-relaxed text-[var(--d3-text-3)]"}>
                              {lang === "km" ? (tr(item.summary) ?? item.summary) : item.summary}
                            </p>
                          ) : null}
                          {item.headline_kh ? (
                            <p className="mt-1 text-[14px] leading-relaxed text-[var(--d3-text-2)]">{item.headline_kh}</p>
                          ) : null}
                        </li>
                      );
                    })}
                  </ul>
                )}
              </Panel>
            )}

            <p className="text-[13px] text-[var(--d3-text-3)]">
              {data.fetched_at
                ? `Fetched ${stamp(data.fetched_at)} · refreshes every ${data.refreshes_every_seconds}s`
                : `Refreshes every ${data.refreshes_every_seconds}s`}
              {data.stale ? " · serving the last good copy, the feeds are not answering" : ""}
              {data.feeds_failed && data.feeds_failed.length > 0
                ? ` · ${data.feeds_failed.length} feed(s) not answering`
                : ""}
            </p>
          </>
        )}
      </Async>

      <Panel>
        <SectionTitle>Where these come from</SectionTitle>
        <p className="text-[14px] leading-relaxed text-[var(--d3-text-2)]">
          Yahoo Finance instrument feeds, MarketWatch and Google News topic searches (including war and geopolitical
          coverage) — all public, no key. A headline is dropped when it has no parseable publication time or does not
          mention the topic or instrument it was fetched for, so an item can
          never claim to be &ldquo;now&rdquo; without a timestamp. Headlines are context, not signals: the desk never opens a
          trade because of a headline, and a blackout window pauses entries around major releases.
        </p>
      </Panel>
    </div>
  );
}

function FeedLine({ data }: { data: NewsFeed }) {
  const counts = data.counts ?? {};
  const total = Object.values(counts).reduce((sum, value) => sum + value, 0);
  return (
    <div className="flex flex-wrap items-center gap-2">
      <span
        className={cn(
          "rounded-full border px-2 py-[2px] font-mono text-[12px] tracking-[0.1em] uppercase",
          data.available
            ? data.stale
              ? "border-[#ff9f43]/35 bg-[#ff9f43]/10 text-[var(--warn)]"
              : "border-[#0ecb81]/35 bg-[#0ecb81]/10 text-[var(--d3-jade)]"
            : "border-[#f6465d]/35 bg-[#f6465d]/10 text-[var(--d3-coral)]",
        )}
      >
        {data.available ? (data.stale ? "stale snapshot" : "live feeds") : "unavailable"}
      </span>
      {total > 0 ? (
        <span className="font-mono text-[12px] text-[var(--d3-text-3)]">
          {total} headlines · {Object.entries(counts)
            .filter(([, value]) => value > 0)
            .map(([key, value]) => `${key} ${value}`)
            .join(" · ")}
        </span>
      ) : null}
    </div>
  );
}
