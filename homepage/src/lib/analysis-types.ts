/** Shapes returned by /api/desk/markets/analysis and /calendar. */

export type Evidence = {
  label: string;
  state: string;
  value?: string;
  vote?: number;
  timeframe?: string;
  note?: string;
};

export type MtfEvidence = Evidence & { timeframe: string };

export type EconEvent = {
  id: string;
  title: string;
  short: string;
  country: string;
  impact: "High" | "Medium" | "Low" | string;
  ts: number;
  date: string;
  forecast?: string;
  previous?: string;
  actual?: string;
  period?: string;
  unit?: string;
};

export type Decision = {
  /** NO_SETUP is what the desk publishes; NO_TRADE is the legacy spelling of it. */
  direction: "BUY" | "SELL" | "NO_SETUP" | "NO_TRADE";
  confidence: number;
  score: number;
  entry: number;
  stop: number;
  tp1: number;
  tp2: number;
  tp3?: number | null;
  tp4?: number | null;
  tp5?: number | null;
  rr: number;
  rr_tp1?: number;
  rr_tp2?: number;
  rr_tp3?: number;
  rr_tp4?: number;
  rr_tp5?: number;
  atr: number;
  /** MARKET takes it here, LIMIT rests at the zone, NONE means there is no card. */
  order_type?: "MARKET" | "LIMIT" | "NONE";
  /** The shared gate ladder's rung and its strength (same fields on the analyzer). */
  tier?: string | null;
  tier_label?: string | null;
  engine?: string | null;
  engine_version?: string | null;
  engine_label?: string | null;
  strength?: number | null;
  grade?: string | null;
  trade_ready?: boolean | null;
  warnings?: string[];
  quality?: "high" | "medium" | "low" | null;
  audit_refused?: boolean;
  entry_zone?: { kind: string; top: number; bottom: number } | null;
  /** The side the vote sum wanted, before the checklist had its say. */
  proposed?: "BUY" | "SELL";
};

/** One row of the confluence checklist a read has to clear. */
export type ConfluenceCheck = {
  name: string;
  met: boolean;
  detail: string;
  applicable?: boolean;
};

export type ConfluenceRead = {
  met: number;
  total: number;
  required: number;
  passed: boolean;
  checks: ConfluenceCheck[];
  failed: string[];
};

/** Arithmetic on the levels themselves — never on the prose around them. */
export type LevelAudit = {
  ok: boolean | null;
  checks: { name: string; ok: boolean; detail: string }[];
  failed: string[];
  rr_tp1?: number;
  skipped?: string;
};

export type StrategyRead = {
  id: string;
  name: string;
  category?: string;
  status: string;
  bias: "BUY" | "SELL" | null;
  evidence: { kind: string; statement: string; value: unknown }[];
  warnings?: string[];
  duration_ms?: number;
};

/** The desk's decision vocabulary. NO_TRADE is the legacy spelling of NO_SETUP and
 *  is still accepted on reads, so old stored signals keep rendering. */
export type DecisionSide = "BUY" | "SELL" | "NO_SETUP" | "NO_TRADE";

export const isNoSetup = (side: string | null | undefined): boolean =>
  side === "NO_SETUP" || side === "NO_TRADE" || side === "NO TRADE";

/** How the card engine would enter: market, resting limit, or plan only. */
export type ExecutionRead = {
  kind: "TRADE_NOW" | "RESTING" | "PLAN" | "REFUSED" | null;
  direction: string | null;
  entry: number | null;
  entry_zone: [number, number] | null;
  /** Full plan levels from the card engine. */
  stop?: number | null;
  tp1?: number | null;
  tp2?: number | null;
  tp3?: number | null;
  tp4?: number | null;
  tp5?: number | null;
  rr?: number | null;
  conviction?: string | null;
  label?: string | null;
};

export type Reasoning = {
  available: boolean;
  /** Market vs limit entry, decided by the card engine (absent on cold cache). */
  execution?: ExecutionRead | null;
  /** The strategy engine that ran with this read (absent for the auto read). */
  strategy?: StrategyRead | null;
  reason?: string;
  symbol: string;
  timeframe: string;
  digits: number;
  as_of: number;
  bars: number;
  decision: Decision;
  main_reasons: string[];
  technical: Evidence[];
  ict: {
    summary: Evidence[];
    raw: {
      bos: string;
      choch: string;
      fvgs: { kind: string; top: number; bottom: number; index: number }[];
      order_block: { kind: string; top: number; bottom: number; mitigated?: boolean; strength?: number; displacement_atr?: number } | null;
      liquidity_sweep: string;
      range_position: number;
      zone: string;
      swing_high: number | null;
      swing_low: number | null;
    };
  };
  mtf: MtfEvidence[];
  mtf_bias: string;
  /** The gated structural setup behind the card, or why there is none. */
  setup?: {
    available: boolean;
    reason: string | null;
    trigger: string | null;
    trigger_note: string | null;
    stop_atr: number | null;
    htf_trend: string | null;
    swing: number | null;
    kind: "TRADE_NOW" | "NO_SETUP";
  } | null;
  /** The timeframe above this one, and whether it agrees. */
  htf?: {
    available: boolean;
    timeframe: string;
    bias: string;
    decision?: string;
    agreement: "confirms" | "conflicts" | "neutral" | "unknown";
    rsi?: number;
    levels?: { resistance: number; support: number };
    summary?: string;
    reason?: string | null;
  };
  confluence?: ConfluenceRead;
  audit?: LevelAudit;
  freshness?: {
    available: boolean;
    age_minutes: number | null;
    age_bars: number | null;
    limit_minutes?: number;
    stale: boolean;
    market_closed?: boolean;
    note?: string | null;
    as_of?: number;
  };
  conflicts: string[];
  invalidation: string[];
  sources: { provider: string; timeframes: string[]; engine: string };
  computed_at: number;
  events?: { t: number; text: string; impact: string; currency?: string; title?: string }[];
};

/** The LLM desk read: engines + macro + news, gated by the backend. */
/** One specialist from the deep panel: a real model read of a narrower slice. */
export type PanelFinding = {
  role: string;
  status: string;
  direction: "bullish" | "bearish" | "neutral" | "unknown";
  confidence: number;
  summary: string;
  evidence_refs: string[];
  notes: string[];
};

/** The six-agent panel: five analysts, the final decision, and the risk gate. */
export type Panel = {
  mode: "panel";
  status: string;
  specialists: PanelFinding[];
  critique: PanelFinding | null;
  decision: {
    accepted: boolean;
    status: "accepted" | "rejected" | "no_trade";
    issues: { code: string; message: string; severity: string }[];
    evidence_checked: string[];
    missing_evidence: string[];
  } | null;
  proposal: {
    side: DecisionSide;
    entry: number | null;
    stop_loss: number | null;
    tp1: number | null;
    tp2: number | null;
    tp3?: number | null;
    tp4?: number | null;
    tp5?: number | null;
    confidence: number;
    rationale: string[];
    invalidation: string[];
    evidence_refs: string[];
  } | null;
  notes: string[];
};

export type AiRead = {
  available: boolean;
  reason?: string;
  /** "synthesis" is one model call; "panel" is the full six-agent run. */
  mode?: "synthesis" | "panel";
  panel?: Panel | null;
  engine: "llm" | "fallback";
  provider?: string | null;
  model?: string | null;
  side: DecisionSide;
  /**
   * The precise answer. The desk publishes five: BUY and SELL take the price,
   * BUY_LIMIT and SELL_LIMIT rest at a validated level, NO_SETUP is a result.
   */
  decision?: "BUY" | "SELL" | "BUY_LIMIT" | "SELL_LIMIT" | "NO_SETUP";
  /** MARKET, LIMIT or NONE — the same answer in order terms. */
  order_type?: "MARKET" | "LIMIT" | "NONE";
  /** Why there is no card, when the answer is NO_SETUP. */
  no_setup_reason?: string | null;
  /** The confirmations the desk is waiting for before it would publish. */
  awaiting?: string[];
  confidence: number;
  thesis: string;
  news_read: string;
  macro_read: string;
  risks: string[];
  invalidations: string[];
  evidence_refs: string[];
  levels: {
    entry: number;
    stop: number;
    tp1: number;
    tp2: number;
    tp3?: number | null;
    tp4?: number | null;
    tp5?: number | null;
    rr: number;
    /** MARKET takes it here; LIMIT rests at a level the model proposed and the desk validated. */
    order_type?: "MARKET" | "LIMIT" | "NONE";
    entry_source?: string;
    /** Why a proposed level was refused — the trader sees the refusal, not a silent swap. */
    entry_validation?: string[];
    source: string;
  } | null;
  gate?: string | null;
  error?: string | null;
  elapsed_ms: number;
  context: {
    bars: number;
    engines_run: number;
    engine_errors: Record<string, string>;
    macro: {
      fear_greed: { value: number | null; label: string | null; available: boolean };
      regime: { label: string | null; ema_gap_pct?: Record<string, number> };
      volatility: { atr_percent: number | null; state: string | null; range_position: number | null };
      upcoming: { title: string; country: string; in_minutes: number }[];
      calendar_available: boolean;
    };
    news: {
      available: boolean;
      count: number;
      stale: boolean;
      reason?: string | null;
      items: { title: string; source: string; age_minutes: number }[];
    };
  };
};

/** One model call ranking several timeframes that were each run through the engines. */
export type BestSetup = {
  available: boolean;
  engine: "llm" | "fallback";
  best: {
    timeframe: string;
    side: DecisionSide;
    confidence: number;
    why: string;
    runner_up?: string | null;
    risks?: string[];
    source: string;
    gate?: string | null;
  };
  llm: { engine: string; provider?: string; error?: string } | null;
  candidates: {
    timeframe: string;
    available: boolean;
    direction?: string;
    confidence?: number;
    score?: number;
    engines_run?: number;
    reasons?: string[];
  }[];
  elapsed_ms: number;
};

/** ---------------------------------------------------------------------------
 *  Six-agent analysis (POST /agents/analyze).
 *  Every field is produced by the backend agents; the UI never derives a
 *  direction, a level or a status of its own.
 * ------------------------------------------------------------------------- */

export type AgentReport = {
  agent: "technical" | "fundamental" | "sentiment" | "news" | "risk" | "final";
  name: string;
  status: "ok" | "unavailable" | "error";
  direction: "BULLISH" | "BEARISH" | "NEUTRAL";
  confidence: number;
  summary: string;
  missing: string[];
  error: string | null;
  elapsed_ms: number;
};

export type StrategyStatus =
  | "DETECTED"
  | "CONFIRMED"
  | "DEVELOPING"
  | "INVALIDATED"
  | "NO_SETUP"
  | "NOT_APPLICABLE"
  | "INSUFFICIENT_DATA";

export type StrategyRowReport = {
  id: string;
  name: string;
  category: string;
  status: StrategyStatus;
  direction: "BULLISH" | "BEARISH" | "NEUTRAL";
  timeframe: string;
  entry_conditions: string;
  confirmation_conditions: string;
  invalidation_conditions: string;
  evidence: string[];
  confidence: number;
  data_quality: string;
  note: string | null;
};

export type SixAgentTechnical = {
  agent: AgentReport;
  symbol: string;
  timeframe: string;
  bias: "BULLISH" | "BEARISH" | "NEUTRAL";
  higher_timeframe_bias: "BULLISH" | "BEARISH" | "NEUTRAL";
  lower_timeframe_bias: "BULLISH" | "BEARISH" | "NEUTRAL";
  trend: string;
  momentum: string;
  volatility: string;
  structure: string[];
  levels: string[];
  liquidity: string[];
  ict: string[];
  smc: string[];
  indicators: string[];
  price_action: string[];
  strategies: StrategyRowReport[];
  agreement: Record<string, string[]>;
  conflicts: string[];
  entry_areas: number[];
  invalidation_levels: number[];
  evidence: string[];
  contradictions: string[];
};

export type SixAgentRisk = {
  agent: AgentReport;
  status: "APPROVED" | "REJECTED" | "CONDITIONAL" | "NOT_EVALUATED";
  side: "BUY" | "SELL" | null;
  entry: number | null;
  stop: number | null;
  tp1: number | null;
  tp2: number | null;
  tp3?: number | null;
  tp4?: number | null;
  tp5?: number | null;
  rr_tp1: number | null;
  rr_tp2: number | null;
  rr_tp3?: number | null;
  rr_tp4?: number | null;
  rr_tp5?: number | null;
  entry_check: string;
  stop_check: string;
  tp1_check: string;
  tp2_check: string;
  tp3_check?: string;
  tp4_check?: string;
  tp5_check?: string;
  spread: number | null;
  spread_check: string;
  volatility_check: string;
  event_risk: string;
  sizing: Record<string, unknown> | null;
  rejection_reasons: string[];
  warnings: string[];
  missing: string[];
};

export type SixAgentFinal = {
  agent: AgentReport;
  decision: "BUY" | "SELL" | "BUY_LIMIT" | "SELL_LIMIT" | "NO_SETUP";
  direction: "BULLISH" | "BEARISH" | "NEUTRAL";
  symbol: string;
  asset: string;
  timeframe: string;
  entry: number | null;
  stop: number | null;
  tp1: number | null;
  tp2: number | null;
  tp3?: number | null;
  tp4?: number | null;
  tp5?: number | null;
  rr_tp1: number | null;
  rr_tp2: number | null;
  rr_tp3?: number | null;
  rr_tp4?: number | null;
  rr_tp5?: number | null;
  confidence: number;
  setup_type: string;
  supporting_strategies: string[];
  conflicting_strategies: string[];
  technical_summary: string;
  fundamental_summary: string;
  sentiment_summary: string;
  news_summary: string;
  risk_summary: string;
  evidence: string[];
  contradictions: string[];
  invalidation: string[];
  no_setup_reason: string | null;
  awaiting: string[];
  missing_agents: string[];
  created_at: string;
  market_data_at: string | null;
  validation: { requested?: string; gate?: string[] };
  models_used: string[];
};

export type SixAgentOutcome = {
  symbol: string;
  timeframe: string;
  status: "completed" | "partial" | "unavailable";
  technical: SixAgentTechnical;
  fundamental: {
    agent: AgentReport;
    bias: "BULLISH" | "BEARISH" | "NEUTRAL";
    macro_regime: string;
    drivers: string[];
    evidence: string[];
    contradictions: string[];
    expectations: string[];
    risks: string[];
    upcoming: Record<string, unknown>[];
    sources: string[];
    as_of: string | null;
  };
  sentiment: {
    agent: AgentReport;
    bias: "BULLISH" | "BEARISH" | "NEUTRAL";
    overall: string;
    institutional: string;
    retail: string;
    positioning: string[];
    flows: string[];
    crowded: string[];
    contrarian: string[];
    evidence: string[];
    contradictions: string[];
    sources: string[];
    as_of: string | null;
  };
  news: {
    agent: AgentReport;
    bias: "BULLISH" | "BEARISH" | "NEUTRAL";
    summary: string;
    events: {
      title: string;
      country: string;
      in_minutes: number;
      impact: string;
      forecast: string | null;
      previous: string | null;
    }[];
    bullish: string[];
    bearish: string[];
    impact: string;
    sources: string[];
    as_of: string | null;
  };
  risk: SixAgentRisk;
  final: SixAgentFinal;
  notes: string[];
};

/** One metered allowance as the API reports it. */
export type PlanQuota = {
  used: number;
  limit: number;
  left: number;
};

/** What this plan has left today, as `GET /usage` reports it. */
export type PlanUsage = {
  plan: string;
  unlimited: boolean;
  price: number;
  usage: {
    day: string;
    signals: PlanQuota;
    credits: PlanQuota;
    analyzer: PlanQuota;
    shots: { used: number; limit: number };
  };
  limits: {
    signals_per_day: number;
    credits_per_day: number;
    analyzer_per_day: number;
    analyzer_shots_per_day: number;
    alerts: number;
  };
};
