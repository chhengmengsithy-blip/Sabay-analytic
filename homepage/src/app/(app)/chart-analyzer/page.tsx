"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Camera, ImageUp, Layers, ScanEye, Upload, X } from "lucide-react";

import { ActionError, Async, errorMessage } from "@/components/app/async";
import { AnalyzerRun } from "@/components/app/analyzer/analyzer-run";
import { VerdictCard } from "@/components/app/analyzer/analyzer-verdict";
import { Reveal } from "@/components/app/reveal";
import { Badge, Field, PageHead, Panel, SectionTitle, Select } from "@/components/app/ui";
import { deskApi } from "@/lib/desk-api";
import type { ChartRead } from "@/lib/desk-api";
import { useApi } from "@/lib/use-api";
import { cn, formatPrice } from "@/lib/utils";

const SYMBOLS = ["XAUUSD", "BTCUSDT", "ETHUSDT", "EURUSD", "GBPUSD", "NAS100", "USO"];
const TIMEFRAMES = ["5m", "15m", "1h", "4h", "1d"];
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

  useEffect(
    () => () => {
      if (pollTimer.current) clearTimeout(pollTimer.current);
    },
    [],
  );

  const pick = useCallback(async (selected: File) => {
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
            elapsedMs: status.elapsed_ms,
            ...(previous && previous.jobId === jobId ? {} : {}),
          }));
          if (status.status === "done") {
            setResult(status.result);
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

  async function analyze() {
    if (!file || busy) return;
    setBusy(true);
    setError(null);
    setResult(null);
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
          return {
            direction: final.decision as "BUY" | "SELL",
            entry: final.entry as number,
            stop: final.stop as number,
            tp1: final.tp1 as number,
            tp2: final.tp2 as number,
            rr_tp1: final.rr_tp1,
            rr_tp2: final.rr_tp2,
            source: "six agents",
            reasoning: final.technical_summary ?? null,
            order_type: (Math.abs(pct) <= 0.05 ? "MARKET" : "LIMIT") as "MARKET" | "LIMIT",
            entry_vs_price_pct: Number(pct.toFixed(4)),
          };
        })()
      : null;
  const shownSignal = result?.signal ?? agentSignal;

  return (
    <div className="space-y-4">
      <PageHead
        eyebrow="Chart analyzer"
        title="Read a chart screenshot"
        sub="The candles are transcribed from the picture, six agents analyse them, and the desk publishes one plan with a stop inside its band. The higher timeframe is checked before the verdict is shown."
        right={
          <Async query={me}>
            {(data) => (
              <Badge tone={data.usage.analyzer.limit === 0 ? "bear" : "gold"}>
                {data.usage.analyzer.limit === 0 ? "not on this plan" : `${data.usage.analyzer.left} reads left`}
              </Badge>
            )}
          </Async>
        }
      />

      <ActionError message={error} />

      <div className="grid gap-4 lg:grid-cols-[minmax(300px,340px)_1fr]">
        {/* ── input ─────────────────────────────────────────────────── */}
        <Reveal>
        <div className="space-y-3">
          <Panel>
            <SectionTitle right={<ImageUp className="h-3.5 w-3.5 text-[#eec163]" />}>Screenshot</SectionTitle>

            <div
              onDragOver={(event) => {
                event.preventDefault();
                setDragging(true);
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={(event) => {
                event.preventDefault();
                setDragging(false);
                const dropped = event.dataTransfer.files?.[0];
                if (dropped) void pick(dropped);
              }}
              onClick={() => input.current?.click()}
              className={cn(
                "group relative cursor-pointer overflow-hidden rounded-xl border border-dashed transition-colors",
                dragging
                  ? "border-[#2fbc92]/60 bg-[#2fbc92]/[0.06]"
                  : file
                    ? "border-[#fafafa]/[0.14] bg-[#151a22]"
                    : "border-[#fafafa]/[0.16] bg-[#151a22] hover:border-[#fafafa]/[0.28]",
              )}
            >
              {file ? (
                <div className="flex items-stretch gap-2.5 p-2.5">
                  <div className="h-[74px] w-[112px] shrink-0 overflow-hidden rounded-lg border border-[#fafafa]/[0.12]">
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img src={file.preview} alt="The screenshot to analyse" className="h-full w-full object-cover" />
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-[14px] text-[#fafafa]">{file.name}</p>
                    <p className="mt-0.5 font-mono text-[12px] text-[#71717a]">
                      {(file.size / 1024).toFixed(0)} KB · {file.mime.replace("image/", "").toUpperCase()}
                    </p>
                    <p className="mt-1.5 inline-flex items-center gap-1 font-mono text-[12px] text-[#2fbc92]">
                      <Camera className="h-2.5 w-2.5" /> ready to read
                    </p>
                  </div>
                  <button
                    type="button"
                    aria-label="Remove the screenshot"
                    onClick={(event) => {
                      event.stopPropagation();
                      setFile(null);
                      setResult(null);
                      setRun(null);
                    }}
                    className="self-start rounded p-1 text-[#71717a] hover:bg-[#fafafa]/[0.06] hover:text-[#fafafa]"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                </div>
              ) : (
                <div className="flex flex-col items-center gap-1.5 px-4 py-7 text-center">
                  <Upload className={cn("h-5 w-5", dragging ? "text-[#2fbc92]" : "text-[#71717a]")} />
                  <p className="text-[14px] text-[#b3bbaf]">Drop a chart screenshot here</p>
                  <p className="font-mono text-[12px] text-[#5C6055]">PNG · JPG · WEBP · up to 6 MB · never stored</p>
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
                <Select ariaLabel="Symbol" value={symbol} onChange={setSymbol} options={SYMBOLS} />
              </Field>
              <Field label="Timeframe">
                <Select ariaLabel="Timeframe" value={timeframe} onChange={setTimeframe} options={TIMEFRAMES} />
              </Field>
            </div>
            <Field label="Platform">
              <Select ariaLabel="Platform" value={platform} onChange={setPlatform} options={PLATFORMS} />
            </Field>

            <button
              type="button"
              onClick={analyze}
              disabled={busy || !file}
              className={cn(
                "mt-1 inline-flex w-full items-center justify-center gap-2 rounded-lg px-3 py-2.5 text-[14px] font-semibold transition-colors",
                busy
                  ? "cursor-progress bg-[#fafafa]/[0.10] text-[#b3bbaf]"
                  : "bg-[var(--ink-solid)] text-[var(--ink-solid-on)] hover:bg-white disabled:opacity-40",
              )}
            >
              <ScanEye className={cn("h-4 w-4", busy && "animate-pulse")} />
              {busy ? "Reading…" : "Analyze chart"}
            </button>
            <p className="mt-1.5 text-[12px] leading-relaxed text-[#71717a]">
              The picture decides the symbol and timeframe; your picks only fill a gap when it shows neither.
            </p>
          </Panel>

          <Panel>
            <SectionTitle right={<Layers className="h-3.5 w-3.5 text-[#71717a]" />}>What the desk does</SectionTitle>
            <ol className="space-y-2 text-[13px] leading-relaxed text-[#9aa6b5]">
              {[
                "Reads the visible candles, not just the labels.",
                "Five analysts plus a final decision, each naming what it could not see.",
                "The next higher timeframe confirms or contradicts the plan.",
                "One plan, stop inside the desk band, reward:risk gated.",
              ].map((line, index) => (
                <li key={line} className="flex gap-2">
                  <span className="mt-[1px] grid h-4 w-4 shrink-0 place-items-center rounded-full border border-[#fafafa]/[0.16] font-mono text-[11px] text-[#b3bbaf]">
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
        <div className="space-y-3">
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
            <>
              <Reveal delay={100}>
              <Panel className="!p-0">
                <div className="flex flex-wrap items-center gap-2 border-b border-[#fafafa]/[0.08] px-3 py-2">
                  <span className="font-mono text-[12px] tracking-[0.12em] text-[#71717a] uppercase">Verdict</span>
                  <span className="font-mono text-[12px] text-[#b3bbaf]">
                    {result.symbol} · {result.timeframe}
                  </span>
                  {result.image.read ? (
                    <Badge tone="jade">read by {result.image.provider}</Badge>
                  ) : (
                    <Badge tone="neutral">live bars</Badge>
                  )}
                  <span className="ml-auto font-mono text-[12px] text-[#5C6055]">
                    {result.image.candles_read ? `${result.image.candles_read} candles` : "no candles"} ·{" "}
                    {result.image.analysis_source ?? "engine"}
                  </span>
                </div>

                <div className="p-3">
                  <VerdictCard
                    signal={shownSignal}
                    htf={htf}
                    decision={final?.decision ?? result.card?.kind}
                    confidence={final?.confidence ?? null}
                    withheld={result.signal_withheld}
                    noSetupReason={final?.no_setup_reason ?? null}
                    agentsDecision={final?.decision ?? null}
                    agentsReason={final?.no_setup_reason ?? null}
                  />
                  {/* The four candidates, side by side. The trader sees what was
                      rejected and why, not only the answer the desk kept. */}
                  {result.candidates ? (
                    <div className="mt-3 rounded-xl border border-[#eef1f8]/[0.08] bg-[#eef1f8]/[0.02] p-2.5">
                      <div className="flex items-center justify-between gap-2">
                        <p className="font-mono text-[10px] tracking-[0.14em] text-[#7f8a9d] uppercase">
                          four candidates
                        </p>
                        <Badge tone={result.candidates.status === "SIGNAL" ? "jade" : "warn"}>
                          {result.candidates.status === "SIGNAL"
                            ? (result.candidates.signal_type ?? "signal").replace("_", " ")
                            : "waiting"}
                        </Badge>
                      </div>
                      <ul className="mt-1.5 space-y-1">
                        {result.candidates.candidates.map((row) => (
                          <li
                            key={row.kind}
                            className={cn(
                              "flex flex-wrap items-baseline gap-x-2 gap-y-0.5 rounded-md px-2 py-1",
                              row.kind === result.candidates!.signal_type
                                ? "bg-[#35c79a]/[0.07]"
                                : row.eligible
                                  ? "bg-[#eef1f8]/[0.03]"
                                  : "opacity-70",
                            )}
                          >
                            <span
                              className={cn(
                                "w-[74px] shrink-0 font-mono text-[11px] tracking-[0.06em] uppercase",
                                row.eligible ? "text-[#c3cbc0]" : "text-[#7f8a9d]",
                              )}
                            >
                              {row.kind.replace("_", " ")}
                            </span>
                            <span className="font-mono text-[11px] tabular-nums text-[#99a4b5]">
                              {row.entry === null ? "—" : formatPrice(row.entry, result.symbol === "XAUUSD" ? 2 : 2)}
                              {row.rr !== null ? ` · ${row.rr}R` : ""}
                              {row.distance_atr !== null ? ` · ${row.distance_atr} ATR` : ""}
                            </span>
                            <span className="ml-auto font-mono text-[10px] text-[#7f8a9d]">
                              {row.eligible
                                ? `score ${row.score.toFixed(1)}`
                                : (row.blockers[0] ?? "not available")}
                            </span>
                          </li>
                        ))}
                      </ul>
                      <p className="mt-1 font-mono text-[11px] leading-relaxed text-[#7f8a9d]">
                        {result.candidates.note}
                      </p>
                    </div>
                  ) : null}
                </div>
              </Panel>

              <Panel>
                <SectionTitle right={<ScanEye className="h-3.5 w-3.5 text-[#71717a]" />}>Run</SectionTitle>
                <div className="space-y-1">
                  {result.stages.map((stage) => (
                    <div
                      key={stage.name}
                      className="flex items-center justify-between rounded-md bg-[#fafafa]/[0.025] px-2.5 py-1.5"
                    >
                      <span className="text-[13px] text-[#b3bbaf]">{stage.name}</span>
                      <span className="font-mono text-[12px] text-[#2fbc92]">{stage.status}</span>
                    </div>
                  ))}
                </div>
                <p className="mt-2 font-mono text-[12px] text-[#71717a]">
                  {result.checked}
                  {result.usage ? ` · credits left ${result.usage.credits.left}` : ""}
                </p>
              </Panel>
              </Reveal>
            </>
          ) : !run ? (
            <Panel>
              <SectionTitle>No read yet</SectionTitle>
              <p className="text-[14px] leading-relaxed text-[#9aa6b5]">
                Drop a screenshot on the left and press Analyze. The steps on this side fill in as the desk actually
                works through them, so you can see where a slow read is spending its time.
              </p>
            </Panel>
          ) : null}
        </div>
      </div>
    </div>
  );
}
