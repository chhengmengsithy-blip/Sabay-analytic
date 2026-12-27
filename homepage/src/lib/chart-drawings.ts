/**
 * Drawings the AI chat asks the chart to render.
 *
 * The backend parses the model's `[DRAWINGS]` block into these plain objects
 * (prices in instrument units, times in epoch milliseconds) and returns them
 * alongside the chat answer. The chart turns them into SVG geometry on every
 * viewport change, so they stay glued to price while panning or zooming.
 */

export type ChartDrawingPoint = {
  /** Epoch milliseconds. Omit to anchor at the visible edge / current bar. */
  time?: number | null;
  price: number;
};

export type ChartDrawingType =
  | "hline"
  | "liq"
  | "bos"
  | "choch"
  | "mss"
  | "trendline"
  | "ray"
  | "fvg"
  | "ob"
  | "rect"
  | "zone"
  | "fib"
  | "label"
  | "position";

export type ChartDrawing = {
  id?: string;
  type: ChartDrawingType;
  price?: number;
  /** Label drawings use a top-level time (epoch ms) instead of start/end. */
  time?: number | null;
  start?: ChartDrawingPoint;
  end?: ChartDrawingPoint;
  label?: string;
  text?: string;
  color?: string;
  extend?: boolean;
  /** AI position tool: side plus trade levels (tp1..tp5 optional). */
  side?: "LONG" | "SHORT";
  entry?: number;
  stop?: number;
  tp1?: number;
  tp2?: number;
  tp3?: number;
  tp4?: number;
  tp5?: number;
};

const COLOR_TOKENS: Record<string, string> = {
  bull: "var(--bull)",
  green: "var(--bull)",
  buy: "var(--bull)",
  bear: "var(--bear)",
  red: "var(--bear)",
  sell: "var(--bear)",
  accent: "var(--accent)",
  gold: "var(--accent)",
  yellow: "var(--accent)",
  orange: "var(--accent)",
  info: "var(--info)",
  blue: "var(--info)",
  warn: "var(--warn)",
  muted: "var(--text-4)",
  neutral: "var(--text-4)",
  white: "var(--text-2)",
};

/** Map a model-supplied color token to the desk's theme variable. */
export function drawingColor(token?: string): string {
  if (!token) return "var(--accent)";
  return COLOR_TOKENS[token.trim().toLowerCase()] ?? "var(--accent)";
}

/** Stable identity for a drawing so React keys and dedupe work across replies. */
export function drawingKey(drawing: ChartDrawing, index: number): string {
  const anchor =
    drawing.type === "position"
      ? `${drawing.side ?? ""}:${drawing.entry ?? ""}:${drawing.stop ?? ""}:${drawing.tp1 ?? ""}`
      : `${drawing.price ?? drawing.start?.price ?? ""}:${drawing.end?.price ?? ""}`;
  return drawing.id ?? `${drawing.type}:${anchor}:${drawing.label ?? drawing.text ?? ""}:${index}`;
}
