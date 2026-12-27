"use client";

/**
 * TradingView Lightweight Charts v5, loaded inside the effect.
 *
 * Why the runtime import: the page is prerendered on the server, so a top-level
 * `import "lightweight-charts"` would execute the library during SSR. Importing it
 * inside `useEffect` keeps the module server-clean without needing next/dynamic
 * (which also forces a second network round-trip for the chunk).
 *
 * v5 specifics used here:
 *  - chart.addSeries(CandlestickSeries, options)
 *  - markers are a primitive: createSeriesMarkers(series, markers)
 *  - time is a UTCTimestamp in seconds
 *  - chart.remove() on teardown
 */

import { useEffect, useRef, useState } from "react";
import type {
  CandlestickData,
  IChartApi,
  IPriceLine,
  ISeriesApi,
  ISeriesMarkersPluginApi,
  SeriesMarker,
  Time,
  UTCTimestamp,
} from "lightweight-charts";
import { cn } from "@/lib/utils";
import { chartTheme, watchTheme, type ChartTheme } from "@/lib/chart-theme";
import { drawingColor, type ChartDrawing } from "@/lib/chart-drawings";

export type Candle = { t: number; o: number; h: number; l: number; c: number; is_closed?: boolean };
export type ChartMarker = {
  t: number;
  side: "BUY" | "SELL";
  price?: number;
  /** Text drawn next to the arrow, e.g. "LONG" / "SHORT" / "BUY". */
  label?: string;
  /** A flat note (e.g. "NO TRADE"): amber circle, no direction colour. */
  neutral?: boolean;
};
export type ChartLevel = { price: number; label: string; tone: "entry" | "stop" | "tp" | "spot" | "long" | "short" };
export type ChartEvent = { t: number; text: string; impact: string };

/** A drawable ICT/SMC zone (order block, FVG, breaker, mitigation). */
export type ChartZone = {
  id: string;
  group: string;
  kind: string;
  direction: string;
  low: number;
  high: number;
  from_ms: number | null;
  to_ms: number | null;
  label: string;
  strength?: number | null;
  invalidated?: boolean;
};

/** A horizontal reference line from the annotation API (sweep, dealing range, PDH…). */
export type ChartZoneLine = {
  id: string;
  kind: string;
  price: number;
  at_ms?: number | null;
  label: string;
  side?: string | null;
};

export type CandleChartProps = {
  /** Closed bars only; the bar still forming goes in `forming`. */
  candles: Candle[];
  /** The bar that is still forming. Drawn, but never treated as a closed bar. */
  forming?: Candle | null;
  digits: number;
  markers?: ChartMarker[];
  levels?: ChartLevel[];
  events?: ChartEvent[];
  loading?: boolean;
  height?: number;
  fill?: boolean;
  /**
   * Identity of this dataset (symbol + timeframe + provider). When it changes the
   * chart reloads and fits the view once; while it stays the same, live updates
   * are applied incrementally so the user's zoom and scroll are never reset.
   */
  seriesKey?: string;
  /** ICT/SMC zones from `/charts/annotations`. Drawn as boxes behind the candles. */
  zones?: ChartZone[];
  /** Horizontal ICT reference lines (sweeps, dealing range, previous levels). */
  zoneLines?: ChartZoneLine[];
  /** Drawings the AI chat made on request (trendlines, zones, fib, labels). */
  drawings?: ChartDrawing[];
  /** A drawn trade: green band to the target, red band to the stop, with tags. */
  position?: ChartPosition | null;
  /**
   * The quiet SABAY/ANALYTICS watermark under the candles. Turn it off when the
   * pane is carrying structure geometry — a 92px word competes with the one
   * thing the reader is trying to see.
   */
  watermark?: boolean;
  className?: string;
  empty?: string;
};

/** Boxes/lines in pixels, recomputed whenever the viewport moves. */
type OverlayRect = { id: string; x: number; y: number; w: number; h: number; fill: string; stroke: string; label: string };
type OverlayRuler = { id: string; y: number; color: string; label: string; dashed: boolean };
/** A line between two chart points (trendline / fib level), in pixels. */
type OverlayLine = {
  id: string;
  x1: number;
  y1: number;
  x2: number;
  y2: number;
  color: string;
  dashed?: boolean;
  label?: string;
};
/** A right-edge price tag, the way the TradingView position tool labels levels. */
type OverlayTag = { id: string; x: number; y: number; text: string; color: string; bg: string; right?: boolean };

/**
 * A trade drawn on the chart, not a list of lines.
 *
 * The profit band (entry → TP) and the risk band (entry → SL) are filled exactly
 * as the TradingView position tool fills them, so the geometry says long or short
 * before any label is read: on a long the green box sits above the entry and the
 * red one below, on a short it is the other way round.
 */
export type ChartPosition = {
  side: "LONG" | "SHORT";
  entry: number;
  stop: number;
  tp1: number;
  tp2?: number | null;
  tp3?: number | null;
  tp4?: number | null;
  tp5?: number | null;
  digits?: number;
  /** When the read was taken: the box starts there, not at the left edge. */
  from_ms?: number | null;
  /** MARKET fills at the price; LIMIT rests at the entry until price comes to it. */
  order_type?: "MARKET" | "LIMIT" | null;
  /** The engine's entry band for a resting limit, when it armed one. */
  entry_band?: [number, number] | null;
  /** Last traded price: lets a limit entry say how far away the fill still is. */
  spot?: number | null;
};

/**
 * Palette per zone group.
 *
 * Tokens, not literals: the overlay sits on the chart in both themes, and a fixed
 * pastel that reads on night disappears on paper. `color-mix` gives the fill and
 * stroke their alpha while the hue stays semantic:
 *
 *   order block    -> demand (bull) / supply (bear)
 *   fair value gap -> one imbalance hue; direction is shown by weight alone,
 *                     because a gap is the same imbalance whichever way it faces
 */
function zoneColours(group: string, direction: string): { fill: string; stroke: string } {
  const bull = direction.includes("bull");
  const bear = direction.includes("bear");
  const tone = (token: string, strength: number) =>
    `color-mix(in srgb, var(${token}) ${Math.round(strength * 100)}%, transparent)`;

  switch (group) {
    case "order_block":
      return bull
        ? { fill: tone("--bull", 0.16), stroke: tone("--bull", 0.78) }
        : { fill: tone("--bear", 0.16), stroke: tone("--bear", 0.78) };
    case "fvg":
      return bull
        ? { fill: tone("--info", 0.16), stroke: tone("--info", 0.72) }
        : { fill: tone("--info", 0.08), stroke: tone("--info", 0.42) };
    case "inverse_fvg":
      return { fill: tone("--text-5", 0.12), stroke: tone("--text-5", 0.55) };
    case "breaker":
      return { fill: tone("--warn", 0.14), stroke: tone("--warn", 0.7) };
    case "mitigation":
      return { fill: tone("--info", 0.12), stroke: tone("--info", 0.6) };
    default:
      return bear
        ? { fill: tone("--bear", 0.14), stroke: tone("--bear", 0.65) }
        : { fill: tone("--bull", 0.14), stroke: tone("--bull", 0.65) };
  }
}

/** LineStyle values, inlined so no runtime import is needed for the enum. */
/**
 * Stable empty defaults. A fresh `[]` default is a new identity on every render,
 * which re-runs the paint effect and re-sets overlay state — an infinite loop
 * that froze any page rendering the chart without zone props.
 */
const NO_ZONES: ChartZone[] = [];
const NO_ZONE_LINES: ChartZoneLine[] = [];
const NO_DRAWINGS: ChartDrawing[] = [];
const NO_MARKERS: ChartMarker[] = [];
const NO_LEVELS: ChartLevel[] = [];
const NO_EVENTS: ChartEvent[] = [];

const LINE = { solid: 0, dotted: 1, dashed: 2 } as const;

/* ── Pine-style BUY / SELL labels ─────────────────────────────────────────
 *
 * lightweight-charts' marker shapes cannot draw a pointer tail, so the labels
 * are painted by a series primitive on the chart's own canvas:
 *
 *   BUY  = green plate under the bar, small triangle pointing UP at the low
 *   SELL = red plate above the bar, small triangle pointing DOWN at the high
 *
 * The primitive stores time + anchor price only and resolves both to pixels
 * every frame through the chart's time scale and the series' price scale, so
 * the labels stay glued to their candles through zoom, scroll, resize and a
 * timeframe change. No HTML overlay, no second chart, no marker plugin.
 */

type SignalLabel = { time: Time; anchor: number; side: "BUY" | "SELL" };

const LABEL = {
  // Plate fills come from the chart theme (see chart-theme.ts); these are the
  // text colour and geometry, which do not change with the theme.
  text: "#ffffff",
  height: 15,
  padX: 5,
  radius: 3,
  // the tail is taller than it is wide, so its direction is unmistakable, and
  // it stops 1px off the wick: attached to the candle, not floating near it
  pointer: 7,
  tailHalf: 4,
  gap: 1,
  fontSize: 10,
};

/**
 * Which border the tail leaves from.
 *
 * true  — BUY plate sits below the low and its tail leaves the TOP border
 *         pointing UP at the bar; SELL plate sits above the high and its tail
 *         leaves the BOTTOM border pointing DOWN at the bar. This is the
 *         classic Pine `label_up` / `label_down` look, with the pointer facing
 *         the candle it belongs to.
 * false — the mirror image: the tail points away from the bar.
 *
 * One constant, one line, no other change needed.
 */
const POINTER_FACES_CANDLE = true;

/**
 * One path for the whole label: the rounded plate and its tail in a single
 * outline.
 *
 * Drawing the tail as a second triangle left a hairline seam where the two
 * antialiased edges met, and on a dark chart that seam reads as a gap between
 * the pointer and its bubble. A Pine label is one filled shape, so this is too.
 */
function bubblePath(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  r: number,
  tailHalf: number,
  tailLen: number,
  tailDown: boolean,
) {
  const radius = Math.max(0, Math.min(r, w / 2, h / 2));
  const cx = x + w / 2;
  const bottom = y + h;

  ctx.beginPath();

  if (tailDown) {
    ctx.moveTo(x + radius, y);
    ctx.lineTo(x + w - radius, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + radius);
    ctx.lineTo(x + w, bottom - radius);
    ctx.quadraticCurveTo(x + w, bottom, x + w - radius, bottom);
    ctx.lineTo(cx + tailHalf, bottom);
    ctx.lineTo(cx, bottom + tailLen);
    ctx.lineTo(cx - tailHalf, bottom);
    ctx.lineTo(x + radius, bottom);
    ctx.quadraticCurveTo(x, bottom, x, bottom - radius);
    ctx.lineTo(x, y + radius);
    ctx.quadraticCurveTo(x, y, x + radius, y);
  } else {
    ctx.moveTo(x + radius, y);
    ctx.lineTo(cx - tailHalf, y);
    ctx.lineTo(cx, y - tailLen);
    ctx.lineTo(cx + tailHalf, y);
    ctx.lineTo(x + w - radius, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + radius);
    ctx.lineTo(x + w, bottom - radius);
    ctx.quadraticCurveTo(x + w, bottom, x + w - radius, bottom);
    ctx.lineTo(x + radius, bottom);
    ctx.quadraticCurveTo(x, bottom, x, bottom - radius);
    ctx.lineTo(x, y + radius);
    ctx.quadraticCurveTo(x, y, x + radius, y);
  }

  ctx.closePath();
}

/**
 * Keep price tags readable when the levels are close together.
 *
 * A tag plate is ~13 px tall. On a tight instrument (USO at 77–79) entry, stop,
 * TP1, TP2 and the side landed within a couple of pixels of each other and the
 * plates stacked into an unreadable smear — the levels existed, but nobody could
 * read them. This pushes colliding plates apart while preserving their order, so
 * the vertical position still means "above" or "below".
 */
function spreadTags(tags: OverlayTag[], minGap = 10): OverlayTag[] {
  if (tags.length < 2) return tags;
  const sorted = [...tags].sort((a, b) => a.y - b.y);
  for (let index = 1; index < sorted.length; index += 1) {
    const previous = sorted[index - 1];
    const current = sorted[index];
    const gap = current.y - previous.y;
    if (gap < minGap) current.y = previous.y + minGap;
  }
  return sorted;
}

function drawSignalLabels(
  target: { useBitmapCoordinateSpace: (cb: (scope: any) => void) => void },
  chart: IChartApi,
  series: ISeriesApi<"Candlestick">,
  labels: readonly SignalLabel[],
  theme: ChartTheme,
) {
  if (labels.length === 0) return;
  const timeScale = chart.timeScale();

  target.useBitmapCoordinateSpace((scope: any) => {
    const ctx: CanvasRenderingContext2D = scope.context;
    const hr: number = scope.horizontalPixelRatio;
    const vr: number = scope.verticalPixelRatio;
    const paneWidth: number = scope.bitmapSize.width;
    const paneHeight: number = scope.bitmapSize.height;
    // keep the plates inside the plot: the right price scale is not chart area,
    // so a label near the newest bar must never bleed onto it
    const axisWidth = chart.priceScale("right").width() * hr;
    const plotRight = paneWidth - axisWidth;

    ctx.save();
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.font = `700 ${LABEL.fontSize * vr}px Inter, ui-sans-serif, system-ui, sans-serif`;

    // Every signal must be visible. A plate that lands on a neighbour is nudged
    // into the next free vertical lane (alternating up/down) instead of being
    // dropped; only a stacked pile beyond eight lanes overlaps at the base spot.
    const drawn: { left: number; top: number; right: number; bottom: number }[] = [];

    for (const label of labels) {
      const xMedia = timeScale.timeToCoordinate(label.time);
      const yMedia = series.priceToCoordinate(label.anchor);
      if (xMedia === null || yMedia === null) continue;

      const x = xMedia * hr;
      const y = yMedia * vr;
      const isBuy = label.side === "BUY";
      const text = isBuy ? "BUY" : "SELL";
      const colour = isBuy ? theme.labelBuyFill : theme.labelSellFill;

      const w = ctx.measureText(text).width + LABEL.padX * 2 * hr;
      const h = LABEL.height * vr;
      const radius = LABEL.radius * Math.min(hr, vr);
      const pointer = LABEL.pointer * Math.min(hr, vr);
      const tailHalf = LABEL.tailHalf * Math.min(hr, vr);
      const gap = LABEL.gap * vr;
      // clamp horizontally: a label on the last bar stays in the plot instead of
      // sliding under the price axis. The tail is drawn from the same clamped
      // centre, otherwise a clamped plate and its pointer come apart.
      const centreX = Math.min(Math.max(x, 2 * hr + w / 2), plotRight - w / 2 - 2 * hr);
      const left = centreX - w / 2;

      if (left + w < 0 || left > plotRight) continue;

      // BUY hangs below the low, SELL sits above the high. `pointer` of clear
      // air plus the tail itself keeps the plate off the wick.
      const standoff = gap + pointer;
      const top = isBuy ? y + standoff : y - standoff - h;

      // with POINTER_FACES_CANDLE on: BUY tail leaves the top border and points
      // up, SELL tail leaves the bottom border and points down
      const tailDown = isBuy !== POINTER_FACES_CANDLE;

      // Keep the whole shape — plate plus tail — inside the pane. The plate is
      // clamped into the band that leaves room for the tail on its own side, so
      // a label on the last bar or against the top edge is nudged instead of
      // losing its pointer to the crop.
      const margin = 2 * vr;
      const tailAbove = !tailDown;
      const minTop = tailAbove ? margin + pointer : margin;
      const maxTop = tailAbove ? paneHeight - margin - h : paneHeight - margin - h - pointer;
      const clampTop = (value: number) => Math.min(Math.max(value, minTop), Math.max(minTop, maxTop));
      const baseTop = clampTop(top);
      const collides = (candidateTop: number) =>
        drawn.some(
          (other) =>
            left < other.right - 2 &&
            left + w > other.left + 2 &&
            candidateTop < other.bottom - 2 &&
            candidateTop + h > other.top + 2,
        );
      let plateTop = baseTop;
      if (collides(plateTop)) {
        const step = h + 3 * vr;
        const directions = isBuy ? [1, -1] : [-1, 1];
        let found = false;
        for (let lane = 1; lane <= 8 && !found; lane += 1) {
          for (const direction of directions) {
            const candidate = clampTop(baseTop + direction * lane * step);
            if (Math.abs(candidate - baseTop) < 0.5) continue;
            if (!collides(candidate)) {
              plateTop = candidate;
              found = true;
              break;
            }
          }
        }
      }
      drawn.push({ left, top: plateTop, right: left + w, bottom: plateTop + h });

      ctx.fillStyle = colour;
      bubblePath(ctx, left, plateTop, w, h, radius, tailHalf, pointer, tailDown);
      ctx.fill();

      ctx.fillStyle = theme.labelText;
      ctx.fillText(text, centreX, plateTop + h / 2 + 0.5 * vr);
    }

    ctx.restore();
  });
}
/**
 * Level styling, resolved per theme.
 *
 * The library parses colours itself, so these cannot be `var(--token)` strings:
 * they are read from the theme via `chartTheme()` and re-applied on a switch.
 */
function levelStyle(tone: ChartLevel["tone"], theme: ChartTheme): { color: string; style: number } {
  switch (tone) {
    case "entry":
      return { color: theme.levelEntry, style: LINE.dashed };
    case "stop":
      return { color: theme.levelStop, style: LINE.solid };
    case "tp":
      return { color: theme.levelTarget, style: LINE.dashed };
    case "spot":
      return { color: theme.levelSpot, style: LINE.dotted };
    case "long":
      return { color: theme.levelLong, style: LINE.dashed };
    case "short":
      return { color: theme.levelShort, style: LINE.dashed };
    default:
      return { color: theme.levelSpot, style: LINE.dotted };
  }
}

/** Chart options that depend on the palette, as one object. */
function themedOptions(theme: ChartTheme) {
  return {
    layout: { textColor: theme.text },
    grid: {
      vertLines: { color: theme.gridVert },
      horzLines: { color: theme.gridHorz },
    },
    rightPriceScale: { borderColor: theme.border },
    timeScale: { borderColor: theme.border },
    crosshair: {
      vertLine: { color: theme.crosshair, labelBackgroundColor: theme.crosshairLabelBg },
      horzLine: { color: theme.crosshairHorz, labelBackgroundColor: theme.crosshairLabelBg },
    },
  };
}

export function CandleChart({
  candles,
  forming = null,
  digits,
  markers = NO_MARKERS,
  levels = NO_LEVELS,
  events = NO_EVENTS,
  seriesKey,
  zones = NO_ZONES,
  zoneLines = NO_ZONE_LINES,
  drawings = NO_DRAWINGS,
  position = null,
  watermark = true,
  loading = false,
  height = 340,
  fill = false,
  className,
  empty = "No candles yet.",
}: CandleChartProps) {
  const holder = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const markerRef = useRef<ISeriesMarkersPluginApi<Time> | null>(null);
  const labelsRef = useRef<SignalLabel[]>([]);
  const labelUpdateRef = useRef<(() => void) | null>(null);
  const linesRef = useRef<IPriceLine[]>([]);
  const readyRef = useRef(false);
  // The palette the canvas was last painted with. Canvas consumers (labels,
  // price lines, watermark) read it synchronously, so it lives in a ref rather
  // than React state.
  const chartRefThemeRef = useRef<ChartTheme>(chartTheme());
  const watermarkRef = useRef<unknown>(null);
  // Read once when the chart is created; the effect must not re-run on a flip.
  const watermarkWanted = useRef(watermark);
  watermarkWanted.current = watermark;
  // What is already on the canvas, so a poll can patch one bar instead of
  // redrawing the series — a full setData used to reset zoom/scroll every tick.
  const renderedRef = useRef<Map<number, string>>(new Map());
  const identityRef = useRef<string | null>(null);
  // ICT/SMC overlay: pixel geometry is recomputed from the chart's own scales on
  // every viewport change, so boxes stay glued to price while panning or zooming.
  const [overlay, setOverlay] = useState<{
    rects: OverlayRect[];
    rulers: OverlayRuler[];
    lines: OverlayLine[];
    tags: OverlayTag[];
  }>({
    rects: [],
    rulers: [],
    lines: [],
    tags: [],
  });
  const zonesRef = useRef<ChartZone[]>([]);
  const zoneLinesRef = useRef<ChartZoneLine[]>([]);
  const drawingsRef = useRef<ChartDrawing[]>([]);
  const barTimesRef = useRef<number[]>([]);
  const positionRef = useRef<ChartPosition | null>(null);
  const overlayDrawRef = useRef<(() => void) | null>(null);
  zonesRef.current = zones;
  zoneLinesRef.current = zoneLines;
  drawingsRef.current = drawings;
  positionRef.current = position;

  // Create the chart once, when the library lands.
  useEffect(() => {
    const el = holder.current;
    if (!el) return;
    let disposed = false;
    let cleanup: (() => void) | undefined;

    void (async () => {
      const lwc = await import("lightweight-charts");
      if (disposed || !el) return;

      const theme = chartTheme();
      const chart = lwc.createChart(el, {
        autoSize: true,
        layout: {
          background: { color: "transparent" },
          textColor: theme.text,
          fontFamily: "ui-monospace, SFMono-Regular, monospace",
          fontSize: 11,
          attributionLogo: false,
        },
        grid: {
          vertLines: { color: theme.gridVert },
          horzLines: { color: theme.gridHorz },
        },
        rightPriceScale: { borderColor: theme.border, scaleMargins: { top: 0.16, bottom: 0.14 } },
        // fixLeftEdge/fixRightEdge pinned the viewport to the last bar, which is
        // exactly what made the chart impossible to drag: fixRightEdge forces the
        // maximum right offset to 0. Both off, with a right offset to pan into.
        timeScale: {
          borderColor: theme.border,
          timeVisible: true,
          secondsVisible: false,
          rightOffset: 24,
          fixLeftEdge: false,
          fixRightEdge: false,
          shiftVisibleRangeOnNewBar: true,
          allowShiftVisibleRangeOnWhitespaceReplacement: true,
        },
        // Dragging the plot, the wheel and a trackpad all move the chart.
        handleScroll: {
          mouseWheel: true,
          pressedMouseMove: true,
          horzTouchDrag: true,
          vertTouchDrag: true,
        },
        handleScale: {
          axisPressedMouseMove: true,
          mouseWheel: true,
          pinch: true,
        },
        kineticScroll: { mouse: true, touch: true },
        crosshair: {
          vertLine: {
            color: theme.crosshair,
            width: 1,
            style: LINE.dotted,
            labelBackgroundColor: theme.crosshairLabelBg,
          },
          horzLine: {
            color: theme.crosshairHorz,
            width: 1,
            style: LINE.dotted,
            labelBackgroundColor: theme.crosshairLabelBg,
          },
        },
      });

      const series = chart.addSeries(lwc.CandlestickSeries, {
        upColor: theme.up,
        downColor: theme.down,
        borderVisible: false,
        wickUpColor: theme.wickUp,
        wickDownColor: theme.wickDown,
        priceFormat: { type: "price", precision: digits, minMove: Number(`0.${"0".repeat(Math.max(0, digits - 1))}1`) },
      });

      chartRef.current = chart;
      renderedRef.current.clear();
      identityRef.current = null;

      // Instrumentation, not decoration: the visible logical range is exactly what
      // a viewport reset would destroy, so it is observable from the DOM for QA.
      const reportView = (range: { from: number; to: number } | null) => {
        if (!holder.current || !range) return;
        holder.current.dataset.view = `${range.from.toFixed(2)}:${range.to.toFixed(2)}`;
      };
      chart.timeScale().subscribeVisibleLogicalRangeChange(reportView);

      // ── ICT/SMC overlay geometry ──────────────────────────────────────
      // Coordinates come from the chart's own scales: priceToCoordinate for the
      // price range of a zone, timeToCoordinate for its age. Nothing is cached in
      // price space, so panning, zooming and resizing all stay correct.
      const drawOverlay = () => {
        const ts = chart.timeScale();
        const plotWidth = ts.width();
        if (plotWidth <= 0) return;

        // Time → x: exact bar timestamp when possible, otherwise the nearest
        // bar the chart has (the model may round a timestamp by a little).
        const xAt = (ms?: number | null): number | null => {
          if (ms == null || !Number.isFinite(ms)) return null;
          const raw = Math.floor(ms / 1000) as UTCTimestamp;
          let x = ts.timeToCoordinate(raw);
          if (x === null) {
            const times = barTimesRef.current;
            if (times.length) {
              let best = times[0];
              let bestDiff = Math.abs(best - raw);
              for (const t of times) {
                const diff = Math.abs(t - raw);
                if (diff < bestDiff) {
                  bestDiff = diff;
                  best = t;
                }
              }
              x = ts.timeToCoordinate(best as UTCTimestamp);
            }
          }
          return x;
        };

        const rects: OverlayRect[] = [];
        for (const zone of zonesRef.current) {
          const yHigh = series.priceToCoordinate(zone.high);
          const yLow = series.priceToCoordinate(zone.low);
          if (yHigh === null || yLow === null) continue;
          const xFrom = zone.from_ms ? ts.timeToCoordinate((Math.floor(zone.from_ms / 1000) as UTCTimestamp)) : null;
          const xTo = zone.to_ms ? ts.timeToCoordinate((Math.floor(zone.to_ms / 1000) as UTCTimestamp)) : null;
          const left = Math.max(0, Math.min(plotWidth, xFrom ?? 0));
          const right = Math.max(0, Math.min(plotWidth, xTo ?? plotWidth));
          const top = Math.min(yHigh, yLow);
          const height = Math.max(2, Math.abs(yLow - yHigh));
          if (right - left < 2) continue;
          const colour = zoneColours(zone.group, zone.direction);
          rects.push({
            id: zone.id,
            x: left,
            y: top,
            w: right - left,
            h: height,
            fill: colour.fill,
            stroke: colour.stroke,
            label: zone.label,
          });
        }

        const rulers: OverlayRuler[] = [];
        const lines: OverlayLine[] = [];
        for (const line of zoneLinesRef.current) {
          const y = series.priceToCoordinate(line.price);
          if (y === null) continue;
          // A BOS is a continuation, a CHoCH is a reversal — they are not the
          // same line. The side the break went carries the market colour and the
          // label says which one it is.
          const bull = (line.side ?? "").toLowerCase().startsWith("bull");
          let color = "var(--text-5)";
          if (line.kind === "sweep") color = "var(--warn)";
          else if (line.kind === "bos") color = bull ? "var(--bull)" : "var(--bear)";
          else if (line.kind === "choch") color = bull ? "var(--info)" : "var(--accent)";
          rulers.push({
            id: line.id,
            y,
            color,
            label: line.label,
            dashed: line.kind !== "sweep",
          });
        }
        // ── the trade, drawn the way the position tool draws it ──────────
        // Two bands and four tags. The bands are geometry, so the side is
        // legible without reading a single label: green above the entry is a
        // long, green below it is a short.
        const tags: OverlayTag[] = [];
        const pos = positionRef.current;
        if (pos && Number.isFinite(pos.entry) && Number.isFinite(pos.stop)) {
          const isLimit = pos.order_type === "LIMIT";
          const yOf = (price: number) => series.priceToCoordinate(price);
          const yEntry = yOf(pos.entry);
          const yStop = yOf(pos.stop);
          const targets = [
            { n: 1, value: pos.tp1 },
            { n: 2, value: pos.tp2 },
            { n: 3, value: pos.tp3 },
            { n: 4, value: pos.tp4 },
            { n: 5, value: pos.tp5 },
          ]
            .filter((item): item is { n: number; value: number } => item.value != null && Number.isFinite(item.value))
            .map((item) => ({ ...item, y: yOf(item.value) }));
          const furthest = targets.length ? targets[targets.length - 1] : null;
          const yReward = furthest?.y ?? (yEntry as number);
          // Same formatting as the card and the ticket, so the tag and the plan
          // never read as two different prices.
          const fmt = (value: number) =>
            value.toLocaleString("en-US", {
              minimumFractionDigits: pos.digits ?? 2,
              maximumFractionDigits: pos.digits ?? 2,
            });
          if (yEntry !== null && yStop !== null) {
            const startX = pos.from_ms
              ? Math.max(0, Math.min(plotWidth, ts.timeToCoordinate((Math.floor(pos.from_ms / 1000) as UTCTimestamp)) ?? 0))
              : 0;
            const right = plotWidth;
            const width = Math.max(2, right - startX);
            const bull = "var(--bull)";
            const bear = "var(--bear)";

            // risk band (entry → stop) and reward band (entry → furthest target)
            rects.push({
              id: "pos-reward",
              x: startX,
              y: Math.min(yEntry, yReward),
              w: width,
              h: Math.max(2, Math.abs(yReward - yEntry)),
              fill: `color-mix(in srgb, ${bull} 12%, transparent)`,
              stroke: `color-mix(in srgb, ${bull} 45%, transparent)`,
              label: "",
            });
            rects.push({
              id: "pos-risk",
              x: startX,
              y: Math.min(yEntry, yStop),
              w: width,
              h: Math.max(2, Math.abs(yStop - yEntry)),
              fill: `color-mix(in srgb, ${bear} 12%, transparent)`,
              stroke: `color-mix(in srgb, ${bear} 45%, transparent)`,
              label: "",
            });

            // A resting limit: the entry band the engine armed (when present) is
            // shaded, the entry rule stays dashed (price has not arrived yet) and
            // the tag carries how far the limit still is from the last price.
            if (isLimit && pos.entry_band && Number.isFinite(pos.entry_band[0]) && Number.isFinite(pos.entry_band[1])) {
              const yBandA = yOf(pos.entry_band[0]);
              const yBandB = yOf(pos.entry_band[1]);
              if (yBandA !== null && yBandB !== null && Math.abs(yBandA - yBandB) >= 2) {
                rects.push({
                  id: "pos-limit-zone",
                  x: startX,
                  y: Math.min(yBandA, yBandB),
                  w: width,
                  h: Math.max(2, Math.abs(yBandA - yBandB)),
                  fill: "color-mix(in srgb, var(--accent) 9%, transparent)",
                  stroke: "color-mix(in srgb, var(--accent) 45%, transparent)",
                  label: "LIMIT ZONE",
                });
              }
            }

            // entry is the boundary the trade lives on: solid when filled at the
            // market, dashed while a limit still waits for price to come to it.
            rulers.push({
              id: "pos-entry",
              y: yEntry,
              color: "var(--accent)",
              label: "",
              dashed: isLimit,
            });
            rulers.push({ id: "pos-stop", y: yStop, color: bear, label: "", dashed: true });
            const tagBg = "color-mix(in srgb, var(--surface-1) 64%, transparent)";
            let entryText = `ENTRY ${fmt(pos.entry)}`;
            if (isLimit) {
              const spot = typeof pos.spot === "number" && Number.isFinite(pos.spot) && pos.spot > 0 ? pos.spot : null;
              const away = spot !== null ? (Math.abs(pos.entry - spot) / spot) * 100 : null;
              const band =
                pos.entry_band && pos.entry_band[0] !== pos.entry_band[1]
                  ? `${fmt(Math.min(pos.entry_band[0], pos.entry_band[1]))}–${fmt(Math.max(pos.entry_band[0], pos.entry_band[1]))}`
                  : null;
              entryText = band
                ? `LIMIT ${band}`
                : `LIMIT ${fmt(pos.entry)}${away !== null && away >= 0.005 ? ` · ${away.toFixed(2)}% away` : ""}`;
            }
            tags.push({
              id: "t-entry",
              x: right,
              y: yEntry,
              text: entryText,
              color: "var(--accent)",
              bg: isLimit ? "color-mix(in srgb, var(--accent) 18%, var(--surface-1))" : tagBg,
              right: true,
            });
            tags.push({ id: "t-stop", x: right, y: yStop, text: `SL ${fmt(pos.stop)}`, color: bear, bg: tagBg, right: true });
            for (const target of targets) {
              if (target.y === null) continue;
              rulers.push({ id: `pos-tp${target.n}`, y: target.y, color: bull, label: "", dashed: true });
              tags.push({
                id: `t-tp${target.n}`,
                x: right,
                y: target.y,
                text: `TP${target.n} ${fmt(target.value)}`,
                color: bull,
                bg: tagBg,
                right: true,
              });
            }

            // The side rides above the topmost tag on the scale edge. It used to
            // sit at the left of the band, where the plan card covers it — a label
            // nobody can see is worse than no label.
            const topY = Math.min(
              yEntry,
              yStop,
              yReward,
              ...targets.map((target) => target.y ?? yReward),
            );
            tags.push({
              id: "t-side",
              x: right,
              // Clear of the SL plate (13 px tall); at -8 it was drawn underneath it.
              y: topY - 22,
              text: pos.side,
              color: pos.side === "LONG" ? bull : bear,
              bg: pos.side === "LONG"
                ? "color-mix(in srgb, var(--bull) 22%, transparent)"
                : "color-mix(in srgb, var(--bear) 22%, transparent)",
              right: true,
            });
          }
        }

        // ── AI drawings: what the user asked the assistant to draw ────────
        const yOfPrice = (price?: number | null): number | null =>
          typeof price === "number" && Number.isFinite(price) ? series.priceToCoordinate(price) : null;
        const xOfTime = (ms: number | null | undefined, fallback: number): number => {
          const x = xAt(ms);
          return x === null ? fallback : Math.max(0, Math.min(plotWidth, x));
        };
        const isNum = (value: unknown): value is number =>
          typeof value === "number" && Number.isFinite(value);
        const fmt = (value: number) =>
          value.toLocaleString("en-US", {
            minimumFractionDigits: digits,
            maximumFractionDigits: digits,
          });
        const tagBg = "color-mix(in srgb, var(--surface-1) 64%, transparent)";
        const bull = "var(--bull)";
        const bear = "var(--bear)";

        for (let index = 0; index < drawingsRef.current.length; index += 1) {
          const drawing = drawingsRef.current[index];
          const id = `ai-draw-${index}-${drawing.type}`;
          const color = drawingColor(drawing.color);
          const label = (drawing.label || drawing.text || "").trim().slice(0, 48);

          if (
            drawing.type === "hline" ||
            drawing.type === "liq" ||
            drawing.type === "bos" ||
            drawing.type === "choch" ||
            drawing.type === "mss"
          ) {
            // BOS/CHoCH/MSS with two anchored timestamps are structure lines
            // connecting candle-to-candle. Render them as diagonal segments so
            // the break is visible between the two bars instead of a flat ruler.
            if (
              (drawing.type === "bos" || drawing.type === "choch" || drawing.type === "mss") &&
              drawing.start?.time != null &&
              drawing.end?.time != null &&
              drawing.start.time !== drawing.end.time
            ) {
              const y1 = yOfPrice(drawing.start.price);
              const y2 = yOfPrice(drawing.end.price);
              if (y1 !== null && y2 !== null) {
                const x1 = xOfTime(drawing.start.time, 0);
                const x2 = xOfTime(drawing.end.time, plotWidth);
                lines.push({
                  id,
                  x1,
                  y1,
                  x2,
                  y2,
                  color,
                  dashed: true,
                  label,
                });
              }
              continue;
            }
            const y = yOfPrice(drawing.price ?? drawing.start?.price);
            if (y !== null) {
              rulers.push({
                id,
                y,
                color,
                label,
                // LIQ reads like a sweep: solid, while structure shifts are dashed.
                dashed: drawing.type !== "hline" && drawing.type !== "liq",
              });
            }
            continue;
          }

          if (drawing.type === "label") {
            const y = yOfPrice(drawing.price ?? drawing.start?.price);
            if (y === null) continue;
            const x = xOfTime(drawing.time ?? drawing.start?.time, plotWidth - 12);
            const text = label || "Note";
            const plate = text.length * 4.9 + 10;
            tags.push({
              id,
              x: Math.max(plate, Math.min(plotWidth - 2, x)),
              y,
              text,
              color,
              bg: tagBg,
              right: true,
            });
            continue;
          }

          if (drawing.type === "position") {
            if (
              (drawing.side !== "LONG" && drawing.side !== "SHORT") ||
              !isNum(drawing.entry) ||
              !isNum(drawing.stop)
            ) {
              continue;
            }
            const yEntry = yOfPrice(drawing.entry);
            const yStop = yOfPrice(drawing.stop);
            if (yEntry === null || yStop === null) continue;
            const targets = [
              { n: 1, value: drawing.tp1 },
              { n: 2, value: drawing.tp2 },
              { n: 3, value: drawing.tp3 },
              { n: 4, value: drawing.tp4 },
              { n: 5, value: drawing.tp5 },
            ]
              .filter((item): item is { n: number; value: number } => isNum(item.value))
              .map((item) => ({ ...item, y: yOfPrice(item.value) }))
              .filter((item): item is { n: number; value: number; y: number } => item.y !== null);
            const furthest = targets.length ? targets[targets.length - 1] : null;
            const yReward = furthest?.y ?? yEntry;

            // Profit band to the furthest target, risk band to the stop — same
            // language as the desk's own position tool.
            rects.push({
              id: `${id}-reward`,
              x: 0,
              y: Math.min(yEntry, yReward),
              w: plotWidth,
              h: Math.max(2, Math.abs(yReward - yEntry)),
              fill: `color-mix(in srgb, ${bull} 12%, transparent)`,
              stroke: `color-mix(in srgb, ${bull} 45%, transparent)`,
              label: "",
            });
            rects.push({
              id: `${id}-risk`,
              x: 0,
              y: Math.min(yEntry, yStop),
              w: plotWidth,
              h: Math.max(2, Math.abs(yStop - yEntry)),
              fill: `color-mix(in srgb, ${bear} 12%, transparent)`,
              stroke: `color-mix(in srgb, ${bear} 45%, transparent)`,
              label: "",
            });
            rulers.push({ id: `${id}-entry`, y: yEntry, color: "var(--accent)", label: "", dashed: false });
            rulers.push({ id: `${id}-stop`, y: yStop, color: bear, label: "", dashed: true });
            tags.push({
              id: `${id}-t-entry`,
              x: plotWidth,
              y: yEntry,
              text: `ENTRY ${fmt(drawing.entry)}`,
              color: "var(--accent)",
              bg: tagBg,
              right: true,
            });
            tags.push({
              id: `${id}-t-stop`,
              x: plotWidth,
              y: yStop,
              text: `SL ${fmt(drawing.stop)}`,
              color: bear,
              bg: tagBg,
              right: true,
            });
            for (const target of targets) {
              rulers.push({ id: `${id}-tp${target.n}`, y: target.y, color: bull, label: "", dashed: true });
              tags.push({
                id: `${id}-t-tp${target.n}`,
                x: plotWidth,
                y: target.y,
                text: `TP${target.n} ${fmt(target.value)}`,
                color: bull,
                bg: tagBg,
                right: true,
              });
            }
            const topY = Math.min(
              yEntry,
              yStop,
              yReward,
              ...targets.map((target) => target.y),
            );
            tags.push({
              id: `${id}-t-side`,
              x: plotWidth,
              y: topY - 22,
              text: drawing.side,
              color: drawing.side === "LONG" ? bull : bear,
              bg:
                drawing.side === "LONG"
                  ? "color-mix(in srgb, var(--bull) 22%, transparent)"
                  : "color-mix(in srgb, var(--bear) 22%, transparent)",
              right: true,
            });
            continue;
          }

          const start = drawing.start;
          const end = drawing.end;
          if (!start || !end) continue;
          const y1 = yOfPrice(start.price);
          const y2 = yOfPrice(end.price);
          if (y1 === null || y2 === null) continue;

          if (
            drawing.type === "rect" ||
            drawing.type === "zone" ||
            drawing.type === "fvg" ||
            drawing.type === "ob"
          ) {
            // A freshly formed zone can carry the same start/end timestamp.
            // Extend it to the right edge so it is a zone, not an invisible
            // zero-width rectangle.
            const sameTime =
              start.time != null &&
              end.time != null &&
              Math.abs(end.time - start.time) < 1000;
            const x1 = xOfTime(start.time, 0);
            const x2 = xOfTime(sameTime ? null : end.time, plotWidth);
            let left = Math.min(x1, x2);
            let right = Math.max(x1, x2);
            if (right - left < 2) {
              if (right + 24 <= plotWidth) right += 24;
              else left = Math.max(0, right - 24);
            }
            if (right - left < 2) continue;
            rects.push({
              id,
              x: left,
              y: Math.min(y1, y2),
              w: right - left,
              h: Math.max(2, Math.abs(y2 - y1)),
              fill: `color-mix(in srgb, ${color} 12%, transparent)`,
              stroke: `color-mix(in srgb, ${color} 55%, transparent)`,
              label,
            });
            continue;
          }

          if (drawing.type === "fib") {
            const x1 = xOfTime(start.time, 0);
            const x2 = xOfTime(end.time, plotWidth);
            const left = Math.min(x1, x2);
            const right = Math.max(x1, x2);
            const levels = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1];
            for (const level of levels) {
              const price = end.price + (start.price - end.price) * level;
              const y = yOfPrice(price);
              if (y === null) continue;
              const pct = `${(level * 100).toFixed(1).replace(/\.0$/, "")}%`;
              lines.push({
                id: `${id}-${level}`,
                x1: left,
                y1: y,
                x2: right,
                y2: y,
                color,
                dashed: level !== 0 && level !== 1,
                label: label ? `${label} ${pct}` : pct,
              });
            }
            lines.push({ id: `${id}-anchor`, x1, y1, x2, y2, color, dashed: true });
            continue;
          }

          // trendline / ray
          let x1 = xOfTime(start.time, 0);
          let x2 = xOfTime(end.time, plotWidth);
          let yy2 = y2;
          if ((drawing.type === "ray" || drawing.extend === true) && x2 !== x1) {
            const slope = (y2 - y1) / (x2 - x1);
            x2 = plotWidth;
            yy2 = y1 + slope * (x2 - x1);
          }
          lines.push({ id, x1, y1, x2, y2: yy2, color, dashed: false, label });
        }

        setOverlay({ rects, rulers, lines, tags: spreadTags(tags) });
      };
      overlayDrawRef.current = drawOverlay;
      chart.timeScale().subscribeVisibleLogicalRangeChange(drawOverlay);
      drawOverlay();
      // A quiet watermark under the candles: the desk's name, not a logo that can
      // be mistaken for data. Skipped on the structure chart.
      try {
        const pane = chart.panes()[0];
        if (pane && watermarkWanted.current) {
          watermarkRef.current = lwc.createTextWatermark(pane, {
            horzAlign: "center",
            vertAlign: "center",
            lines: [
              { text: "SABAY", color: theme.watermark, fontSize: 92, fontStyle: "bold" },
              { text: "ANALYTICS", color: theme.watermarkSub, fontSize: 20 },
            ],
          });
        }
      } catch {
        // A watermark is decoration: if a future version moves the API, the chart
        // still works without it.
      }

      seriesRef.current = series;
      markerRef.current = lwc.createSeriesMarkers(series, []);

      // The labels live on the chart's own canvas, so they cannot drift from
      // their candles the way a DOM overlay does.
      const labelView = {
        zOrder: () => "top" as const,
        renderer: () => ({
          draw: (target: { useBitmapCoordinateSpace: (cb: (scope: any) => void) => void }) =>
            drawSignalLabels(target, chart, series, labelsRef.current, chartRefThemeRef.current),
        }),
      };
      const labelViews = [labelView];
      const labelPrimitive = {
        attached: (params: any) => {
          labelUpdateRef.current = params.requestUpdate;
        },
        detached: () => {
          labelUpdateRef.current = null;
        },
        paneViews: () => labelViews,
      };
      series.attachPrimitive(labelPrimitive as never);

      readyRef.current = true;

      // First paint for whatever data already arrived while the chunk loaded.
      paintRef.current?.();

      // Recolour in place when the theme flips: the chart keeps its data, its
      // viewport and its pan/zoom state, only the palette changes.
      const stopWatching = watchTheme((next) => {
        chart.applyOptions(themedOptions(next));
        series.applyOptions({
          upColor: next.up,
          downColor: next.down,
          wickUpColor: next.wickUp,
          wickDownColor: next.wickDown,
        });
        chartRefThemeRef.current = next;
        // Price lines carry their own colour, so they are rebuilt.
        paintRef.current?.();
        labelUpdateRef.current?.();
      });

      cleanup = () => {
        readyRef.current = false;
        labelUpdateRef.current = null;
        markerRef.current = null;
        seriesRef.current = null;
        chartRef.current = null;
        stopWatching();
        chart.remove();
      };
    })();

    return () => {
      disposed = true;
      cleanup?.();
    };
  }, [digits]);

  // Paint data whenever it changes (also used for the first paint above).
  const paintRef = useRef<(() => void) | null>(null);
  paintRef.current = () => {
    const series = seriesRef.current;
    const chart = chartRef.current;
    if (!series || !chart) return;

    const seen = new Set<number>();
    const data: CandlestickData<UTCTimestamp>[] = [];
    for (const candle of candles) {
      const time = Math.floor(candle.t / 1000) as UTCTimestamp;
      if (seen.has(time)) continue;
      seen.add(time);
      data.push({ time, open: candle.o, high: candle.h, low: candle.l, close: candle.c });
    }
    data.sort((a, b) => Number(a.time) - Number(b.time));
    barTimesRef.current = data.map((bar) => Number(bar.time));

    const identity = seriesKey ?? "";
    const rendered = renderedRef.current;
    const firstPaint = identityRef.current !== identity || rendered.size === 0;

    if (data.length === 0) {
      series.setData([]);
      rendered.clear();
      identityRef.current = identity;
      return;
    }

    const reload = () => {
      series.setData(data);
      rendered.clear();
      for (const bar of data) rendered.set(Number(bar.time), `${bar.open}|${bar.high}|${bar.low}|${bar.close}`);
    };

    if (firstPaint) {
      reload();
      chart.timeScale().fitContent();
      identityRef.current = identity;
    } else {
      // History genuinely replaced (new window, different provider) → full load,
      // still without touching the viewport.
      const firstRendered = rendered.keys().next().value as number | undefined;
      const lastRendered = [...rendered.keys()].reduce((max, time) => (time > max ? time : max), -Infinity);
      const replaced =
        firstRendered !== undefined &&
        (Number(data[0].time) !== firstRendered || data.length < rendered.size - 2);
      // A bar older than anything the series already holds cannot be patched in:
      // the chart library rejects it outright ("Cannot update oldest data"). That
      // happens whenever the window slides or a timeframe switch races an older
      // stream, so such a batch is applied as a full replace instead of throwing.
      const staleOlder =
        firstRendered !== undefined && lastRendered > firstRendered && Number(data[0].time) < firstRendered;

      if (replaced || staleOlder) {
        reload();
      } else {
        // Incremental: patch only the bars that actually changed, and append new
        // ones. The visible range is left exactly where the user put it.
        for (const bar of data) {
          const time = Number(bar.time);
          const signature = `${bar.open}|${bar.high}|${bar.low}|${bar.close}`;
          if (rendered.get(time) === signature) continue;
          if (time < lastRendered) {
            reload();
            break;
          }
          series.update(bar);
          rendered.set(time, signature);
        }
      }
    }

    // The forming bar is drawn last and kept out of `seen`: it changes on every
    // tick and must never be mistaken for a closed bar.
    if (forming) {
      const time = Math.floor(forming.t / 1000) as UTCTimestamp;
      const signature = `${forming.o}|${forming.h}|${forming.l}|${forming.c}`;
      const lastDrawn = [...rendered.keys()].reduce((max, t) => (t > max ? t : max), -Infinity);
      // A forming bar from a timeframe we have already left is not this series'
      // data: drawing it would either append a foreign bar or make the library
      // throw, so it is dropped until the new stream catches up.
      if (Number(time) >= lastDrawn && rendered.get(Number(time)) !== signature) {
        series.update({ time, open: forming.o, high: forming.h, low: forming.l, close: forming.c });
        rendered.set(Number(time), signature);
      }
    }

    // BUY / SELL are Pine-style plates on the canvas. The marker keeps only
    // its time, side and the wick it hangs from; pixel positions are resolved
    // every frame, so nothing goes stale when the viewport moves.
    const barByTime = new Map<number, CandlestickData<UTCTimestamp>>();
    for (const bar of data) barByTime.set(Number(bar.time), bar);

    const labels: SignalLabel[] = [];
    const nativeMarkers: SeriesMarker<Time>[] = [];

    for (const marker of markers) {
      const time = Math.floor(marker.t / 1000) as UTCTimestamp;
      if (!seen.has(time)) continue;

      if (marker.neutral) {
        nativeMarkers.push({
          time,
          position: "aboveBar",
          color: "#e0b25e",
          shape: "circle",
          text: marker.label ?? "",
        });
        continue;
      }

      const bar = barByTime.get(time);
      const anchor = marker.price ?? (marker.side === "BUY" ? bar?.low : bar?.high);
      if (!Number.isFinite(anchor)) continue;
      labels.push({ time, anchor: anchor as number, side: marker.side });
    }

    labelsRef.current = labels;
    // instrumentation for QA: how many labels are mounted on this canvas
    if (holder.current) holder.current.dataset.labels = String(labels.length);
    labelUpdateRef.current?.();
    markerRef.current?.setMarkers(nativeMarkers);

    linesRef.current.forEach((line) => series.removePriceLine(line));
    linesRef.current = levels
      .filter((level) => Number.isFinite(level.price) && level.price > 0)
      .map((level) => {
        const style = levelStyle(level.tone, chartRefThemeRef.current);
        return series.createPriceLine({
          price: level.price,
          color: style.color,
          lineWidth: 1,
          lineStyle: style.style,
          axisLabelVisible: level.tone !== "spot",
          title: level.label,
        });
      });

    // Zones are positioned by price and time, not by bar index, so they must be
    // re-measured after the series receives new bars.
    overlayDrawRef.current?.();
  };

  useEffect(() => {
    paintRef.current?.();
  }, [candles, forming, markers, levels, events, seriesKey, zones, zoneLines, position]);

  // The drawn trade is geometry, not series data, so a new read has to re-measure
  // the overlay itself: nothing about the viewport moved for the subscription to
  // fire, and the bands would otherwise wait for the user to pan.
  useEffect(() => {
    overlayDrawRef.current?.();
  }, [position, zones, zoneLines, drawings]);

  return (
    <div className={cn("relative rounded-lg border border-[var(--line-1)] bg-[var(--surface-1)]", className)}>
      <div ref={holder} style={fill ? { height: "100%" } : { height }} aria-label="Price chart" />
      {overlay.rects.length > 0 ||
      overlay.rulers.length > 0 ||
      overlay.lines.length > 0 ||
      overlay.tags.length > 0 ? (
        <svg
          className="pointer-events-none absolute inset-0"
          width="100%"
          height="100%"
          aria-hidden="true"
          data-zones={overlay.rects.length}
          data-position-tags={overlay.tags.length}
          data-drawings={overlay.lines.length}
        >
          <defs>
            <filter id="ai-draw-glow" x="-20%" y="-20%" width="140%" height="140%">
              <feGaussianBlur stdDeviation="1.6" result="blur" />
              <feMerge>
                <feMergeNode in="blur" />
                <feMergeNode in="SourceGraphic" />
              </feMerge>
            </filter>
          </defs>
          {overlay.rects.map((rect) => (
            <g key={rect.id}>
              <rect
                x={rect.x}
                y={rect.y}
                width={rect.w}
                height={rect.h}
                rx={3}
                fill={rect.fill}
                stroke={rect.stroke}
                strokeWidth={1.1}
              />
              {rect.w > 46 ? (
                <text
                  x={rect.x + 5}
                  y={rect.y + 11}
                  fontSize={9}
                  fill={rect.stroke}
                  fontFamily="ui-monospace, monospace"
                  style={{ paintOrder: "stroke" }}
                  stroke="var(--surface-1)"
                  strokeWidth={3}
                  strokeLinejoin="round"
                >
                  {rect.label}
                </text>
              ) : null}
            </g>
          ))}
          {overlay.rulers.map((ruler) => (
            <g key={ruler.id}>
              <line
                x1={0}
                x2="100%"
                y1={ruler.y}
                y2={ruler.y}
                stroke={ruler.color}
                strokeWidth={1.1}
                strokeOpacity={0.85}
                strokeDasharray={ruler.dashed ? "4 4" : undefined}
              />
              {ruler.label ? (
                <text
                  x={5}
                  y={ruler.y - 3.5}
                  fontSize={9}
                  fill={ruler.color}
                  fontFamily="ui-monospace, monospace"
                  style={{ paintOrder: "stroke" }}
                  stroke="var(--surface-1)"
                  strokeWidth={3}
                  strokeLinejoin="round"
                >
                  {ruler.label}
                </text>
              ) : null}
            </g>
          ))}
          {overlay.lines.map((line) => {
            const isFib = line.id.includes("-fib");
            return (
              <g key={line.id}>
                <line
                  x1={line.x1}
                  y1={line.y1}
                  x2={line.x2}
                  y2={line.y2}
                  stroke={line.color}
                  strokeWidth={1.6}
                  strokeLinecap="round"
                  strokeDasharray={line.dashed ? "5 4" : undefined}
                  filter={isFib ? undefined : "url(#ai-draw-glow)"}
                />
                {!isFib ? (
                  <>
                    <circle cx={line.x1} cy={line.y1} r={2.1} fill={line.color} />
                    <circle cx={line.x2} cy={line.y2} r={2.1} fill={line.color} />
                  </>
                ) : null}
                {line.label ? (
                  <text
                    x={Math.min(line.x1, line.x2) + 5}
                    y={Math.min(line.y1, line.y2) - 4}
                    fontSize={9}
                    fill={line.color}
                    fontFamily="ui-monospace, monospace"
                    style={{ paintOrder: "stroke" }}
                    stroke="var(--surface-1)"
                    strokeWidth={3}
                    strokeLinejoin="round"
                  >
                    {line.label}
                  </text>
                ) : null}
              </g>
            );
          })}
          {/* Price tags with a plate behind them, the way the position tool does
              it: a number on the bare candles is unreadable over wicks. */}
          {overlay.tags.map((tag) => {
            // Thinner plates (10 px tall, 8 px mono) so the chart labels sit
            // under the candles instead of competing with the slim position card.
            const width = tag.text.length * 4.9 + 6;
            const left = tag.right ? tag.x - width : tag.x;
            return (
              <g key={tag.id}>
                <rect x={left} y={tag.y - 7} width={width} height={10} rx={3} fill={tag.bg} stroke={tag.color} strokeWidth={0.7} />
                <text
                  x={left + width / 2}
                  y={tag.y + 0.5}
                  fontSize={8}
                  fill={tag.color}
                  textAnchor="middle"
                  fontFamily="ui-monospace, monospace"
                >
                  {tag.text}
                </text>
              </g>
            );
          })}
        </svg>
      ) : null}
      {loading && candles.length === 0 ? (
        <div className="absolute inset-0 flex items-center justify-center bg-[var(--surface-1)]/50">
          <span className="font-mono text-[13px] tracking-[0.14em] text-[var(--text-4)] uppercase">Loading candles…</span>
        </div>
      ) : null}
      {!loading && candles.length === 0 ? (
        <div className="absolute inset-0 flex items-center justify-center">
          <span className="font-mono text-[13px] tracking-[0.14em] text-[var(--text-5)] uppercase">{empty}</span>
        </div>
      ) : null}
    </div>
  );
}
