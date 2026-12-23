/**
 * Desk constants — display metadata only.
 *
 * Nothing here is market data: no prices, no cards, no history. Symbols carry
 * the label and the tick size so the UI can format numbers the way each market
 * quotes them; every number that is shown comes from the API.
 */

export type Verdict = "TRADE NOW" | "PLAN";
export type CardKind = "TRADE_NOW" | "PLAN" | "RESTING" | "ANALYZER";
export type Direction = "BUY" | "SELL";
export type PlanState = "ARMED" | "LIVE" | "STILL" | "USED_UP" | "CANCELLED" | "EXPIRED" | "REPLACED";

export type Candle = { o: number; h: number; l: number; c: number };

/** The shape the desk screens render, mapped from the API card by `card-mapper`. */
export type Card = {
  id: string;
  symbol: string;
  timeframe: string;
  kind: CardKind;
  direction: Direction;
  entry: number;
  entryZone?: [number, number];
  stop: number;
  tp1: number;
  tp2: number;
  rr: number;
  validUntil: string;
  cancelIf: string;
  alertAt: number;
  fresh: boolean;
  factors: { met: number; total: number };
  conviction: "High" | "Standard" | "Caution";
  cautions: string[];
  session: string;
  playbook: string;
  ageSeconds: number;
  structure: string;
  smartMoney: string;
  reasoning: string;
};

export const SYMBOLS = [
  { id: "XAUUSD", label: "Gold", digits: 2, pip: 0.1, session: "London" },
  { id: "BTCUSDT", label: "Bitcoin", digits: 2, pip: 1, session: "24/7" },
  { id: "ETHUSDT", label: "Ethereum", digits: 2, pip: 0.1, session: "24/7" },
  { id: "EURUSD", label: "Euro", digits: 5, pip: 0.0001, session: "London" },
  { id: "GBPUSD", label: "Sterling", digits: 5, pip: 0.0001, session: "New York" },
  { id: "NAS100", label: "Nasdaq 100", digits: 1, pip: 1, session: "New York" },
  { id: "USO", label: "US Crude", digits: 2, pip: 0.01, session: "New York" },
] as const;

export const TIMEFRAMES = ["5m", "15m", "30m", "1h", "4h"] as const;

/** Fallback only: the terminal loads the real strategy list from /strategies. */
export const PLAYBOOKS = ["Auto (AI picks best)"] as const;
export const AUTO_PLAYBOOK = "Auto (AI picks best)";

export type StrategyRow = {
  id: string;
  name: string;
  category: string;
  summary: string;
  min_bars: number;
  tags: string[];
};
export const RISKS = ["Low", "Medium", "High"] as const;
export const MODES = ["Scalping", "Intraday", "Swing"] as const;

export type ScanSettings = {
  playbook: string;
  risk: (typeof RISKS)[number];
  mode: (typeof MODES)[number];
  target: "Auto range" | "Fixed pips";
};

export const DEFAULT_SETTINGS: ScanSettings = {
  playbook: AUTO_PLAYBOOK,
  risk: "Medium",
  mode: "Intraday",
  target: "Auto range",
};
