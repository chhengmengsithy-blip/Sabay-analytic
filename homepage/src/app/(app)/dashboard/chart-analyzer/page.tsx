"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { ImageUp, Layers, Loader2, ScanEye, ThumbsDown, ThumbsUp, Upload, X } from "lucide-react";

import { ActionError, Async, errorMessage } from "@/components/app/async";
import { AnalyzerRun } from "@/components/app/analyzer/analyzer-run";
import { AnalyzerSummary } from "@/components/app/analyzer/analyzer-summary";
import {
  AgentsBoard,
  CandidatesCard,
  CounterCard,
  HtfCard,
  MarketCard,
  StructureCard,
  VisionCard,
} from "@/components/app/analyzer/analyzer-detail";
import { Reveal } from "@/components/app/reveal";
import { Badge, Field, PageHead, Panel, SectionTitle, Select } from "@/components/app/ui";
import { deskApi } from "@/lib/desk-api";
import type { ChartRead } from "@/lib/desk-api";
import { useApi } from "@/lib/use-api";
import { cn } from "@/lib/utils";

const SYMBOLS = ["XAUUSD", "BTCUSDT", "ETHUSDT", "EURUSD", "GBPUSD", "NAS100", "USO"];
const TIMEFRAMES = ["5m", "15m", "30m", "1h", "4h", "1d"];
const PLATFORMS = ["MT5", "MT4", "TradingView", "other"];
const MIME: Record<string, "image/png" | "image/jpeg" | "image/webp"> = {
  png: "image/png",
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  webp: "image/webp",
};

type Picked = {
  name: string;
  size: number;
  mime: "image/png" | "image/jpeg" | "image/webp";
  base64: string;
  preview: string;
};

type RunState = {
  jobId: string;
  steps: Array<{ key: string; label: string }>;
  done: Array<{ key: string; label: string; at: number; detail: Record<string, unknown> }>;
  stage: string;
  stageLabel: string;
  elapsedMs: number;
};

const POLL_MS = 900;

export default function ChartAnalyzerPage() {
  const me = useApi(() => deskApi.me(), []);
  const input = useRef<HTMLInputElement | null>(null);
  const pollTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [symbol, setSymbol] = useState("XAUUSD");
  const [timeframe, setTimeframe] = useState("15m");
  const [platform, setPlatform] = useState("MT5");
  const [file, setFile] = useState<Picked | null>(null);
  const [dragging, setDragging] = useState(false);
  const [result, setResult] = useState<ChartRead | null>(null);
  const [run, setRun] = useState<RunState | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [resultTab, setResultTab] = useState<"read" | "agents" | "evidence" | "market">("read");
  const [completedJobId, setCompletedJobId] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<"up" | "down" | null>(null);
  const [feedbackNote, setFeedbackNote] = useState("");
  const [feedbackBusy, setFeedbackBusy] = useState(false);
  const [feedbackDone, setFeedbackDone] = useState(false);
  // Mirrors `busy` for callbacks that outlive a render (file drop, pick).
  const busyRef = useRef(false);
  useEffect(() => {
    busyRef.current = busy;
  }, [busy]);

  useEffect(
    () => () => {
      if (pollTimer.current) clearTimeout(pollTimer.current);
    },
    [],
  );

  // The status endpoint is polled under a second apart; tick the elapsed clock
  // locally in between so the timer never freezes while a stage is busy.
  const hasRun = Boolean(run);
  useEffect(() => {
    if (!busy || !hasRun) return;
    const id = window.setInterval(() => {
      setRun((previous) => (previous ? { ...previous, elapsedMs: previous.elapsedMs + 250 } : previous));
    }, 250);
    return () => window.clearInterval(id);
  }, [busy, hasRun]);

  const pick = useCallback(async (selected: File) => {
    if (busyRef.current) return;
    setError(null);
    const extension = selected.name.split(".").pop()?.toLowerCase() ?? "";
    const mime = MIME[extension];
    if (!mime) {
      setError("Use a PNG, JPG or WEBP screenshot.");
      setFile(null);
      return;
    }
    if (selected.size > 6 * 1024 * 1024) {
      setError("The screenshot is larger than 6 MB.");
      setFile(null);
      return;
    }
    const dataUrl = await new Promise<string>((resolve) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result ?? ""));
      reader.onerror = () => resolve("");
      reader.readAsDataURL(selected);
    });
    if (!dataUrl) {
      setError("The file could not be read.");
      return;
    }
    setFile({ name: selected.name, size: selected.size, mime, base64: dataUrl.split(",")[1] ?? "", preview: dataUrl });
  }, []);

  const poll = useCallback(
    (jobId: string) => {
      const tick = async () => {
        try {
          const status = await deskApi.chartAnalyzeStatus(jobId);
          setRun((previous) => ({
            jobId,
            steps: status.steps_planned,
            done: status.steps,
            stage: status.stage,
            stageLabel: status.stage_label,
            elapsedMs: Math.max(status.elapsed_ms, previous?.elapsedMs ?? 0),
          }));
          if (status.status === "done") {
            setResult(status.result);
            setResultTab("read");
            setCompletedJobId(jobId);
            setBusy(false);
            setRun(null);
            me.reload();
            return;
          }
          if (status.status === "failed") {
            setError(status.error ?? "The read failed.");
            setBusy(false);
            setRun(null);
            return;
          }
          pollTimer.current = setTimeout(tick, POLL_MS);
        } catch (cause) {
          setError(errorMessage(cause));
          setBusy(false);
          setRun(null);
        }
      };
      pollTimer.current = setTimeout(tick, POLL_MS);
    },
    [me],
  );

  async function submitFeedback(rating: "up" | "down") {
    if (!completedJobId || feedbackBusy) return;
    setFeedbackBusy(true);
    try {
      await deskApi.chartAnalyzeFeedback(completedJobId, rating, feedbackNote.trim());
      setFeedback(rating);
      setFeedbackDone(true);
    } catch (cause) {
      setError(errorMessage(cause));
    } finally {
      setFeedbackBusy(false);
    }
  }

  async function analyze() {
    if (!file || busy) return;
    setBusy(true);
    setError(null);
    setResult(null);
    setResultTab("read");
    setCompletedJobId(null);
    setFeedback(null);
    setFeedbackNote("");
    setFeedbackDone(false);
    setRun({
      jobId: "",
      steps: [
        { key: "upload", label: "Screenshot received" },
        { key: "vision", label: "Vision model reads the chart" },
        { key: "candles", label: "Candles transcribed" },
        { key: "agents", label: "Six agents analyse" },
        { key: "htf", label: "Higher timeframe confirms" },
        { key: "signal", label: "Signal built and gated" },
        { key: "verdict", label: "Verdict" },
      ],
      done: [],
      stage: "upload",
      stageLabel: "Starting the read",
      elapsedMs: 0,
    });
    try {
      const started = await deskApi.chartAnalyzeStart({
        symbol,
        timeframe,
        filename: file.name,
        size_bytes: file.size,
        platform,
        image_base64: file.base64,
        image_mime: file.mime,
      });
      setRun((previous) => (previous ? { ...previous, jobId: started.job_id, steps: started.steps } : previous));
      poll(started.job_id);
    } catch (cause) {
      setError(errorMessage(cause));
      setBusy(false);
      setRun(null);
    }
  }

  const reading = result?.image.read ? result.image.reading : null;
  const final = result?.agents?.final ?? null;
  const htf = result?.htf ?? null;

  // The desk signal is the engine's plan; when the engine refuses, a priced
  // decision from the agents is still a real plan and is shown as such. Both are
  // labelled, and neither is invented here.
  const priced = final && (final.decision === "BUY" || final.decision === "SELL");
  // A priced decision from the agents is a real plan too, so it is shown when the
  // engine has none. Its order type follows the same rule: on the price = now,
  // away from it = a limit waiting for the pullback.
  const livePrice = result?.image.live_price ?? null;
  const agentSignal =
    priced && final && livePrice && final.entry
      ? (() => {
          const pct = ((final.entry as number) - livePrice) / livePrice * 100;
          const side = final.decision as "BUY" | "SELL";
          // A BUY above price is a buy stop; a SELL below price is a sell stop.
          // Neither is a limit signal, so neither is shown.
          if (side === "BUY" ? pct > 0.05 : pct < -0.05) return null;
          return {
            direction: side,
            entry: final.entry as number,
            stop: final.stop as number,
            tp1: final.tp1 as number,
            tp2: final.tp2 as number,
            tp3: final.tp3 ?? null,
            tp4: final.tp4 ?? null,
            tp5: final.tp5 ?? null,
            rr_tp1: final.rr_tp1,
            rr_tp2: final.rr_tp2,
            rr_tp3: final.rr_tp3 ?? null,
            rr_tp4: final.rr_tp4 ?? null,
            rr_tp5: final.rr_tp5 ?? null,
            source: "six agents",
            reasoning: final.technical_summary ?? null,
            order_type: (Math.abs(pct) <= 0.05 ? "MARKET" : "LIMIT") as "MARKET" | "LIMIT",
            entry_vs_price_pct: Number(pct.toFixed(4)),
          };
        })()
      : null;
  // A withheld signal must stay withheld: the agents' card is only a fallback when the
  // analyzer gave no verdict at all, never a second opinion on a refused setup.
  const shownSignal = result?.signal ?? (result?.signal_withheld ? null : agentSignal);

  return (
    <div className="space-y-4">
      <PageHead
        eyebrow="Chart analyzer"
        title="Read a chart screenshot"
        sub="Drop a chart screenshot. The desk reads the candles, checks the higher timeframe, and returns one clear plan with every level and caveat visible."
        right={
          <div className="flex flex-wrap items-center justify-end gap-2">
            <span
              title={[result?.analyzer_version ?? result?.engine_version, result?.analyzer_label ?? result?.engine_label].filter(Boolean).join(" · ") || "Chart Analyzer v26"}
            >
              <Badge tone="gold">{result?.analyzer_label ?? result?.engine_label ?? "Chart Analyzer v26"}</Badge>
            </span>
            <Async query={me}>
              {(data) => (
                <Badge tone={data.usage.analyzer.limit === 0 ? "bear" : "gold"}>
                  {data.usage.analyzer.limit === 0 ? "not on this plan" : `${data.usage.analyzer.left} reads left`}
                </Badge>
              )}
            </Async>
          </div>
        }
      />

      <ActionError message={error} />

      <div className="grid gap-4 lg:grid-cols-[minmax(280px,320px)_1fr]">
        {/* ── input ─────────────────────────────────────────────────── */}
        <Reveal>
        <div className="space-y-3">
          <Panel>
            <SectionTitle right={<ImageUp className="h-3.5 w-3.5 text-[var(--accent)]" />}>Screenshot</SectionTitle>

            <div
              onDragOver={(event) => {
                event.preventDefault();
                if (!busy) setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={(event) => {
                event.preventDefault();
                setDragging(false);
                if (busy) return;
                const dropped = event.dataTransfer.files?.[0];
                if (dropped) void pick(dropped);
              }}
              onClick={() => {
                if (!busy) input.current?.click();
              }}
              aria-disabled={busy}
              className={cn(
                "analyzer-drop group relative overflow-hidden rounded-xl border border-dashed transition-colors",
                busy
                  ? "cursor-progress border-[var(--d3-jade)]/25 bg-[var(--d3-surface-2)] opacity-60"
                  : "cursor-pointer",
                !busy && dragging
                  ? "border-[var(--d3-jade)]/60 bg-[var(--d3-jade-soft)]"
                  : !busy && file
                    ? "border-[var(--d3-line)] bg-[var(--d3-surface-2)]"
                    : !busy
                      ? "border-[var(--d3-line-2)] bg-[var(--d3-surface-2)] hover:border-[var(--d3-line-2)]"
                      : "",
              )}
            >
              {file ? (
                <div className="flex items-stretch gap-2.5 p-2.5">
                  <div className="h-[74px] w-[112px] shrink-0 overflow-hidden rounded-lg border border-[var(--d3-line)]">
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img src={file.preview} alt="The screenshot to analyse" className="h-full w-full object-cover" />
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-[14px] text-[var(--d3-text)]">{file.name}</p>
                    <p className="mt-0.5 font-mono text-[12px] text-[var(--d3-text-3)]">
                      {(file.size / 1024).toFixed(0)} KB · {file.mime.replace("image/", "").toUpperCase()}
                    </p>
                    <p className="mt-1.5 inline-flex items-center gap-1.5 font-mono text-[11.5px] whitespace-nowrap text-[var(--d3-jade)]">
                      <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-[var(--d3-jade)]" /> ready to read
                    </p>
                  </div>
                  <button
                    type="button"
                    aria-label="Remove the screenshot"
                    onClick={(event) => {
                      event.stopPropagation();
                      if (busy) return;
                      setFile(null);
                      setResult(null);
                      setRun(null);
                    }}
                    className="self-start rounded p-1 text-[var(--d3-text-3)] hover:bg-[color-mix(in_srgb,var(--d3-text)_6%,transparent)] hover:text-[var(--d3-text)]"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                </div>
              ) : (
                <div className="flex flex-col items-center gap-1.5 px-4 py-7 text-center">
                  <Upload className={cn("h-5 w-5", dragging ? "text-[var(--d3-jade)]" : "text-[var(--d3-text-3)]")} />
                  <p className="text-[14px] text-[var(--d3-text-2)]">Drop a chart screenshot here</p>
                  <p className="font-mono text-[12px] text-[var(--d3-text-3)]">PNG · JPG · WEBP · ≤ 6 MB · never stored</p>
                </div>
              )}
            </div>
            <input
              ref={input}
              type="file"
              // Visually hidden but still a control: without a name a screen
              // reader announces it as an unlabelled file picker.
              aria-label="Upload a chart screenshot"
              accept="image/png,image/jpeg,image/webp"
              onChange={(event) => {
                const chosen = event.target.files?.[0];
                if (chosen) void pick(chosen);
                event.target.value = "";
              }}
              className="hidden"
            />

            <div className="mt-3 grid grid-cols-2 gap-2">
              <Field label="Symbol">
                <Select ariaLabel="Symbol" value={symbol} onChange={setSymbol} options={SYMBOLS} disabled={busy} />
              </Field>
              <Field label="Timeframe">
                <Select ariaLabel="Timeframe" value={timeframe} onChange={setTimeframe} options={TIMEFRAMES} disabled={busy} />
              </Field>
            </div>
            <Field label="Platform">
              <Select ariaLabel="Platform" value={platform} onChange={setPlatform} options={PLATFORMS} disabled={busy} />
            </Field>

            <button
              type="button"
              onClick={analyze}
              disabled={busy || !file}
              aria-busy={busy}
              className={cn(
                "relative mt-1 inline-flex w-full items-center justify-center gap-2 overflow-hidden rounded-lg px-3 py-2.5 text-[14px] font-semibold transition-colors",
                busy
                  ? "cursor-progress border border-[var(--d3-jade)]/30 bg-[var(--d3-jade-soft)] text-[var(--d3-jade)]"
                  : "bg-[var(--ink-solid)] text-[var(--ink-solid-on)] hover:bg-white disabled:opacity-40",
              )}
            >
              {busy ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin text-[var(--d3-jade)]" />
                  Reading chart…
                </>
              ) : (
                <>
                  <ScanEye className="h-4 w-4" />
                  Analyze chart
                </>
              )}
            </button>
            <p className="mt-1.5 text-[12px] leading-relaxed text-[var(--d3-text-3)]">
              {busy
                ? "Working through the screenshot — the live steps update as each stage reports."
                : !file
                  ? "Add a chart screenshot above to enable Analyze."
                  : "The picture decides the symbol and timeframe; your picks only fill a gap when it shows neither."}
            </p>
          </Panel>

          <Panel>
            <SectionTitle right={<Layers className="h-3.5 w-3.5 text-[var(--d3-text-3)]" />}>How the read works</SectionTitle>
            <ol className="space-y-2.5 text-[12.5px] leading-relaxed text-[var(--d3-text-2)]">
              {[
                "Reads the visible candles and labels from the screen.",
                "Five analysts plus a final decision, each naming what it could not see.",
                "Checks the higher timeframe and scores the four candidate orders.",
                "Publishes one priced plan, labelled by gate strength and audited.",
              ].map((line, index) => (
                <li key={line} className="flex gap-2.5">
                  <span className="mt-[1px] grid h-4 w-4 shrink-0 place-items-center rounded-full bg-[color-mix(in_srgb,var(--d3-text)_6%,transparent)] font-mono text-[11px] text-[var(--d3-text-2)]">
                    {index + 1}
                  </span>
                  <span>{line}</span>
                </li>
              ))}
            </ol>
          </Panel>
        </div>
        </Reveal>

        {/* ── output ────────────────────────────────────────────────── */}
        <div className="min-w-0 space-y-3">
          {run ? (
            <AnalyzerRun
              steps={run.steps}
              done={run.done}
              stage={run.stage}
              stageLabel={run.stageLabel}
              elapsedMs={run.elapsedMs}
              thumbnail={file?.preview}
            />
          ) : null}

          {result ? (
            <div className="space-y-4">
              <section className="d3-card overflow-hidden">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-[var(--d3-line)] px-4 py-3 sm:px-5">
                  <div className="min-w-0">
                    <p className="font-mono text-[11px] tracking-[0.16em] text-[var(--accent)] uppercase">Result</p>
                    <p className="mt-0.5 text-[14px] font-medium text-[var(--d3-text)]">
                      {result.symbol} · {result.timeframe}
                    </p>
                  </div>
                  <div className="ml-auto flex flex-wrap items-center gap-1.5">
                    {result.image.read ? (
                      <Badge tone="jade">read by {result.image.provider}</Badge>
                    ) : (
                      <Badge tone="info">live bars</Badge>
                    )}
                    <span className="font-mono text-[11px] text-[var(--d3-text-2)]">
                      {result.image.candles_read
                        ? `${result.image.candles_read} candles transcribed`
                        : result.snapshot?.bars
                          ? `${result.snapshot.bars} live bars`
                          : "live series"}
                    </span>
                    {completedJobId ? (
                      feedbackDone ? (
                        <span className="font-mono text-[10.5px] text-[var(--d3-jade)]">
                          {feedback === "up" ? "Thanks — marked helpful" : "Thanks — noted"}
                        </span>
                      ) : (
                        <div className="flex items-center gap-1">
                          <input
                            value={feedbackNote}
                            onChange={(event) => setFeedbackNote(event.target.value)}
                            placeholder="Optional note"
                            aria-label="Feedback note"
                            maxLength={400}
                            className="h-6 w-[120px] rounded-md border border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-1.5 text-[10.5px] text-[var(--d3-text-2)] outline-none placeholder:text-[var(--d3-text-3)]"
                          />
                          <button
                            type="button"
                            disabled={feedbackBusy}
                            onClick={() => void submitFeedback("up")}
                            aria-label="This read was helpful"
                            title="This read was helpful"
                            className="grid h-6 w-6 place-items-center rounded-md border border-[var(--d3-line)] text-[var(--d3-text-3)] transition-colors hover:border-[var(--d3-jade)]/50 hover:text-[var(--d3-jade)] disabled:opacity-40"
                          >
                            <ThumbsUp className="h-3 w-3" />
                          </button>
                          <button
                            type="button"
                            disabled={feedbackBusy}
                            onClick={() => void submitFeedback("down")}
                            aria-label="This read was not helpful"
                            title="This read was not helpful"
                            className="grid h-6 w-6 place-items-center rounded-md border border-[var(--d3-line)] text-[var(--d3-text-3)] transition-colors hover:border-[var(--bear)]/50 hover:text-[var(--bear)] disabled:opacity-40"
                          >
                            <ThumbsDown className="h-3 w-3" />
                          </button>
                        </div>
                      )
                    ) : null}
                  </div>
                </div>
                <div className="p-3.5 sm:p-5">
                  <AnalyzerSummary
                    signal={shownSignal as Parameters<typeof AnalyzerSummary>[0]["signal"]}
                    decision={final?.decision ?? result.card?.kind}
                    confidence={final?.confidence ?? null}
                    withheld={result.signal_withheld}
                    noSetupReason={final?.no_setup_reason ?? null}
                  />
                </div>
              </section>

              <div className="flex gap-1 overflow-x-auto border-b border-[var(--d3-line)] pb-px" role="tablist" aria-label="Analyzer result sections">
                {([
                  ["read", "Candidates"],
                  ["agents", "Agents"],
                  ["evidence", "Evidence"],
                  ["market", "Market & data"],
                ] as const).map(([key, label]) => (
                  <button
                    key={key}
                    type="button"
                    role="tab"
                    aria-selected={resultTab === key}
                    onClick={() => setResultTab(key)}
                    className={cn(
                      "shrink-0 border-b-2 px-3 py-2 font-mono text-[11px] tracking-[0.1em] uppercase transition-colors",
                      resultTab === key
                        ? "border-[var(--accent)] text-[var(--d3-text)]"
                        : "border-transparent text-[var(--d3-text-2)] hover:text-[var(--d3-text)]",
                    )}
                  >
                    {label}
                  </button>
                ))}
              </div>

              {resultTab === "read" ? <CandidatesCard candidates={result.candidates} /> : null}
              {resultTab === "agents" ? <AgentsBoard agents={result.agents} /> : null}
              {resultTab === "evidence" ? (
                <div className="grid gap-3 xl:grid-cols-2">
                  <StructureCard sections={result.sections} />
                  <HtfCard htf={result.htf} />
                  <CounterCard counter={result.counter} />
                  <VisionCard
                    image={result.image}
                    visionCross={result.vision_cross}
                    symbol={result.symbol}
                    timeframe={result.timeframe}
                  />
                </div>
              ) : null}
              {resultTab === "market" ? (
                <MarketCard
                  snapshot={result.snapshot}
                  dataQuality={result.data_quality}
                  stages={result.stages}
                  checked={result.checked}
                  usage={result.usage}
                  evidenceSummary={result.evidence_summary}
                />
              ) : null}
            </div>
          ) : !run ? (
            <section className="relative flex min-h-[340px] flex-col items-center justify-center overflow-hidden rounded-2xl border border-dashed border-[var(--d3-line)] bg-[var(--d3-surface-2)] px-6 py-10 text-center">
              <div
                aria-hidden
                className="pointer-events-none absolute inset-x-10 top-0 h-px bg-gradient-to-r from-transparent via-[color-mix(in_srgb,var(--accent)_45%,transparent)] to-transparent"
              />
              <span className="relative grid h-14 w-14 place-items-center rounded-2xl border border-[color-mix(in_srgb,var(--accent)_22%,transparent)] bg-[var(--accent-soft)] text-[var(--accent)]">
                <span aria-hidden className="absolute inset-[-7px] rounded-[20px] border border-[color-mix(in_srgb,var(--accent)_12%,transparent)]" />
                <ScanEye className="h-6 w-6" strokeWidth={1.8} />
              </span>
              <h2 className="mt-4 text-[18px] font-semibold tracking-[-0.015em] text-[var(--d3-text)]">
                Your chart read appears here
              </h2>
              <p className="mt-1.5 max-w-sm text-[13px] leading-relaxed text-[var(--d3-text-3)]">
                Drop a screenshot and press Analyze. You will get one verdict, the full TP1–TP5 ladder,
                the agent notes and the evidence behind every level.
              </p>
              <div className="mt-5 grid w-full max-w-md grid-cols-3 gap-px overflow-hidden rounded-xl border border-[var(--d3-line)] bg-[var(--d3-line)]">
                {[
                  ["1", "Upload", "Screenshot or drag & drop"],
                  ["2", "Read", "Vision + six agents"],
                  ["3", "Review", "Levels, evidence, caveats"],
                ].map(([step, label, note]) => (
                  <div key={step} className="bg-[var(--d3-surface-2)] px-3 py-3 text-left">
                    <span className="font-mono text-[11px] text-[var(--accent)]">{step}</span>
                    <p className="mt-1 text-[12.5px] font-medium text-[var(--d3-text)]">{label}</p>
                    <p className="mt-0.5 text-[11px] leading-snug text-[var(--d3-text-3)]">{note}</p>
                  </div>
                ))}
              </div>
            </section>
          ) : null}
        </div>
      </div>
    </div>
  );
}
