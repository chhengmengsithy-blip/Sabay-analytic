/**
 * Typed client for the Python desk API.
 *
 * The browser talks to `/api/desk/*` on the same origin; Next rewrites that to the
 * FastAPI service (`SPT_API_URL`, default http://127.0.0.1:8000/api/v1). Keeping
 * it same-origin means the HttpOnly session cookie just works — no token in JS.
 */

import type { ChartDrawing } from "@/lib/chart-drawings";

export type ApiEnvelope<T> = { ok: true; data: T } | { ok: false; error: { code: string; message: string; details?: unknown } };

export class DeskApiError extends Error {
  code: string;
  status: number;
  details?: unknown;
  constructor(code: string, message: string, status: number, details?: unknown) {
    super(message);
    this.code = code;
    this.status = status;
    this.details = details;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api/desk${path}`, {
      credentials: "same-origin",
      headers: { "content-type": "application/json", ...(init?.headers ?? {}) },
      cache: "no-store",
      ...init,
    });
  } catch {
    throw new DeskApiError("offline", "The desk API is not reachable.", 0);
  }

  let body: ApiEnvelope<T> | null = null;
  try {
    body = (await response.json()) as ApiEnvelope<T>;
  } catch {
    body = null;
  }

  if (!response.ok || !body || body.ok === false) {
    const error = body && body.ok === false ? body.error : undefined;
    // A 502/503/504 with no API envelope comes from the Next -> FastAPI proxy:
    // the backend is down or still waking up, not an API rejection.
    const proxyDown = !error && (response.status === 502 || response.status === 503 || response.status === 504);
    throw new DeskApiError(
      error?.code ?? (proxyDown ? "offline" : "internal"),
      error?.message ?? (proxyDown ? "The desk API is unreachable." : `Request failed (${response.status})`),
      response.status,
      error?.details,
    );
  }
  return body.data;
}

/* ── shapes (only what the UI reads) ───────────────────────────────── */

export type Usage = {
  day: string;
  signals: { used: number; limit: number; left: number };
  credits: { used: number; limit: number; left: number; bonus?: number };
  analyzer: { used: number; limit: number; left: number };
  shots: { used: number; limit: number };
};

export type PlanFeature = "terminal" | "chart_analyzer" | "signals" | "news" | "backtest";

export type Me = {
  user: {
    id: string;
    email: string;
    name: string;
    plan: string;
    email_verified: boolean;
    /** Account logo preset ("color/icon") or null for the initials disc. */
    avatar: string | null;
    /** Google profile photo of the identity last signed in with, if any. */
    google_picture: string | null;
    /** RT-06: the stored password fails the current policy — prompt an upgrade. */
    password_weak?: boolean;
    /** Sign-in needs an e-mail code as a second factor. */
    two_factor_enabled?: boolean;
    plan_expires_at?: number | null;
  };
  usage: Usage;
  plan: { id: string; features: PlanFeature[]; is_admin: boolean };
};

/** Login step one for a 2FA account: password accepted, code e-mailed. */
export type TwoFactorChallenge = {
  two_factor_required: true;
  email: string;
  delivery: string;
  sent: boolean;
  expires_in: number;
  debug_code?: string;
};

export type Profile = {
  user: {
    id: string;
    email: string;
    name: string;
    plan: string;
    is_admin: boolean;
    email_verified: boolean;
    password_weak?: boolean;
    two_factor_enabled?: boolean;
    avatar: string | null;
    google_picture: string | null;
    plan_expires_at?: number | null;
    member_since: number;
  };
  usage: Usage;
  limits: {
    signals_per_day: number;
    credits_per_day: number;
    analyzer_per_day: number;
    analyzer_shots_per_day: number;
    alerts: number;
    unlimited: boolean;
  };
  avatar_presets: { colors: string[]; icons: string[] };
};

export type Card = {
  id: string;
  symbol: string;
  timeframe: string;
  kind: "TRADE_NOW" | "PLAN" | "RESTING" | "REFUSED";
  direction: "BUY" | "SELL";
  entry: number;
  entry_zone: [number, number] | null;
  stop: number;
  tp1: number;
  tp2: number;
  tp3?: number | null;
  rr: number;
  factors: { met: number; total: number };
  conviction: string;
  cautions: string[];
  valid_until: number;
  valid_until_label: string;
  cancel_if: string;
  alert_at: number;
  session: string;
  playbook: string;
  structure: string;
  smart_money: string;
  reasoning: string;
  state: string;
  tier?: string | null;
  tier_label?: string | null;
  engine?: string | null;
  engine_version?: string | null;
  engine_label?: string | null;
  strength?: number | null;
  grade?: string | null;
  trade_ready?: boolean | null;
  warnings?: string[];
  exit_policy?: string | null;
  rechecks_left: number;
  rechecks_used?: number;
  cached: boolean;
  refused: boolean;
  refusal_reason: string | null;
  usage: Usage | null;
  source?: string;
  candle_ts?: number;
  created_at?: number;
  strategy_check?: string | null;
  lane_bench?: Record<string, unknown> | null;
};

export type CardAlert = {
  id: string;
  symbol: string;
  kind: string;
  level: number;
  state: string;
  card_id: string | null;
  created_at: number;
  fired_at: number | null;
};

export type CardEventRow = {
  kind: string;
  detail: string;
  at: number;
};

export type TrackRecord = {
  window: string;
  /** Instrument this record is scoped to, or "all" for the desk-wide record. */
  symbol?: string;
  /** Live published trades in this scope. */
  published?: number;
  /** Filled trades still running. */
  open?: number;
  closed_results: number;
  wins: number;
  losses: number;
  win_rate: number;
  total_r: number;
  expectancy_r: number;
  profit_factor: number | null;
  undecidable: number;
  unfilled: number;
  pending: number;
  avg_win_r: number;
  avg_loss_r: number;
  break_even_at_rr: { rr: number; needed_win_rate: number };
  break_even_actual: { avg_win_r: number; avg_loss_r: number; needed_win_rate: number };
  above_break_even: boolean;
  /** Cumulative R after each closed result, in close order. */
  equity: number[];
  /** Per-instrument totals over the same window. */
  by_symbol: Array<{ symbol: string; trades: number; wins: number; total_r: number; win_rate?: number }>;
  /** The headline is live published signals only; the demo fixture is reported apart. */
  live_only: boolean;
  demo: {
    closed_results: number;
    wins: number;
    losses: number;
    win_rate: number;
    total_r: number;
    expectancy_r: number;
  };
  /** Closed results of the plans recorded in the feed (not published trades). */
  plans: {
    closed_results: number;
    wins: number;
    losses: number;
    win_rate: number;
    total_r: number;
    expectancy_r: number;
  };
  /** Trades published through the gate ladder — the engine in use now. */
  since_gate: {
    closed_results: number;
    wins: number;
    losses: number;
    win_rate: number;
    total_r: number;
    expectancy_r: number;
  };
  rule: string;
  recent: Array<{
    id: string;
    symbol: string;
    timeframe: string;
    direction: string;
    entry: number;
    target: number;
    stop: number;
    state: string;
    r_multiple: number | null;
    opened_at: number;
    closed_at: number | null;
  }>;
  recent_closed?: Array<{
    id: string;
    symbol: string;
    timeframe: string;
    direction: string;
    entry: number;
    target: number;
    stop: number;
    state: string;
    r_multiple: number | null;
    opened_at: number;
    closed_at: number | null;
  }>;
};

export type SignalRow = {
  id: string;
  symbol: string;
  timeframe: string;
  /** TRADE_NOW = a published trade; PLAN / RESTING = a labelled plan in the feed. */
  kind?: string;
  direction: string;
  entry: number;
  target: number;
  stop: number;
  state: string;
  conviction: string;
  cautions: string[];
  playbook: string;
  filled: boolean;
  tp1?: number | null;
  rr_tp1?: number | null;
  rr_tp2?: number | null;
  rr_tp3?: number | null;
  r_multiple: number | null;
  opened_at: number;
  closed_at: number | null;
  /** "seed" is the shipped demo history, not a signal the desk published. */
  source?: string | null;
  order_type?: string | null;
  tp2?: number | null;
  tp3?: number | null;
  exit_policy?: string | null;
  tier?: string | null;
  tier_label?: string | null;
  engine?: string | null;
  engine_version?: string | null;
  engine_label?: string | null;
  strength?: number | null;
  grade?: string | null;
  trade_ready?: boolean | null;
  warnings?: string[];
};

export type TradeRow = {
  id: string;
  symbol: string;
  side: string;
  size: number;
  entry: number;
  stop: number;
  tp1: number | null;
  tp2: number | null;
  tp3?: number | null;
  state: string;
  origin: string;
  r_multiple: number | null;
  opened_at: number;
  closed_at: number | null;
  exit?: number | null;
  exit_price?: number | null;
  note: string | null;
};

export type JournalTrade = {
  id: string;
  side: string;
  state: string;
  entry: number;
  exit: number | null;
  stop: number;
  tp1: number | null;
  r_multiple: number | null;
  size: number;
  origin: string;
  opened_at: number;
  closed_at: number | null;
};

export type JournalRow = {
  id: string;
  trade_id: string | null;
  symbol: string;
  side: string;
  setup: string;
  body: string;
  timeframe?: string | null;
  rating?: number | null;
  tags?: string[];
  thesis?: string | null;
  review?: string | null;
  lesson?: string | null;
  created_at: number;
  updated_at?: number | null;
  trade?: JournalTrade | null;
};

export type JournalInput = {
  symbol: string;
  side: string;
  setup: string;
  body?: string;
  trade_id?: string | null;
  timeframe?: string | null;
  rating?: number | null;
  tags?: string[];
  thesis?: string | null;
  review?: string | null;
  lesson?: string | null;
};

export type Strategy = {
  id: string;
  name: string;
  category: string;
  summary: string;
  min_bars: number;
  tags: string[];
};

export type StrategyCatalog = {
  count: number;
  auto: { id: string; name: string };
  strategies: Strategy[];
  categories: string[];
};

export type NewsRow = {
  id: string;
  tag: string;
  headline_en: string;
  /** Only present when the publisher supplied it — never machine-translated. */
  headline_kh: string | null;
  summary: string;
  source: string;
  feed: string;
  url: string;
  lang: string;
  hot: boolean;
  published_at: number;
};

export type NewsFeed = {
  lang: string;
  available: boolean;
  stale: boolean;
  fetched_at: number | null;
  age_ms: number | null;
  source: string;
  feeds_failed?: string[];
  counts?: Record<string, number>;
  items: NewsRow[];
  error: string | null;
  refreshes_every_seconds: number;
};

export type NewsSignalRow = {
  id: string;
  name: string;
  short: string;
  country: string;
  impact: string;
  when_text: string;
  release_at: number;
  state: string;
  /** The desk publishes no directional lean for calendar events. */
  lean: string | null;
  factors: string;
  forecast: string;
  previous: string;
  actual: string | null;
  period: string;
  in_blackout: boolean;
  note: string;
};

export type NewsSignalFeed = {
  beta: boolean;
  source: string;
  available: boolean;
  stale: boolean;
  fetched_at: number | null;
  error: string | null;
  blackout: { before_minutes: number; after_minutes: number };
  events: NewsSignalRow[];
};

/** One headline and the instruments whose own keywords it mentions. */
export type NewsImpactItem = {
  id: string;
  title: string;
  source: string;
  age_minutes: number | null;
  url: string | null;
  symbols: string[];
  tone: "up" | "down" | "neutral";
};

export type NewsImpactFeed = {
  available: boolean;
  reason: string | null;
  stale: boolean;
  items: NewsImpactItem[];
  counts: Record<string, number>;
};

/** The gated model read over those headlines, per instrument. */
export type NewsStanceItem = {
  symbol: string;
  side: "BUY" | "SELL" | "WAIT";
  confidence: number;
  why: string;
};

export type NewsStance = {
  available: boolean;
  engine: "llm" | "keyword" | "none";
  provider?: string | null;
  model?: string | null;
  items: NewsStanceItem[];
  summary: string;
  reason?: string | null;
  elapsed_ms: number;
  headlines_read?: number;
};

/** One high-impact release and, when it is inside the window, the desk read. */
export type EventReadItem = {
  symbol: string;
  side: "BUY" | "SELL" | "WAIT";
  confidence: number;
  why: string;
};

export type EventRead = {
  engine: "llm" | "rule";
  provider?: string | null;
  model?: string | null;
  scenario: "hot" | "cold" | "consensus";
  summary: string;
  items: EventReadItem[];
  reason?: string | null;
  elapsed_ms: number;
  cached: boolean;
};

export type HighImpactEvent = {
  id: string;
  title: string;
  label: string;
  short: string;
  country: string;
  impact: "High";
  release_at: number;
  when_kh: string;
  /** `8:30 PM` in Cambodia time. */
  clock_kh: string;
  when_utc: string;
  day_kh: string;
  minutes: number;
  state: "scheduled" | "printing" | "released" | "missed";
  forecast: string;
  previous: string;
  actual: string;
  period: string;
  unit: string;
  symbols: string[];
  in_window: boolean;
  read: EventRead | null;
  /** True while the desk is still reading this release in the background. */
  reading: boolean;
};

export type HighImpactBoard = {
  available: boolean;
  stale: boolean;
  fetched_at: number | null;
  error: string | null;
  source: string;
  timezone: string;
  total_curated: number;
  events: HighImpactEvent[];
  next: HighImpactEvent | null;
  focus: HighImpactEvent | null;
  window: { before_minutes: number; after_minutes: number };
  computed_at: number;
};

export type BacktestResult = {
  rules: string;
  ruleset: string | { name: string; rules: string };
  costs?: {
    spread: number;
    slippage_per_fill: number;
    commission: number;
    commission_price_equiv?: number;
    friction_r_per_trade: number;
    friction_r_total: number;
    priced_into_r: boolean;
  };
  sample_sufficient?: boolean;
  by_side?: Record<string, { trades: number; win_rate: number | null; total_r: number; expectancy: number | null }>;
  caveats?: string[];
  symbol: string;
  timeframe: string;
  bars: number;
  rr: number;
  trades: number;
  wins: number;
  losses: number;
  win_rate: number;
  win_rate_visible: boolean;
  total_r: number;
  profit_factor: number | null;
  expectancy: number;
  max_drawdown: number;
  avg_bars_held: number;
  equity: number[];
  per_symbol: Array<{ symbol: string; trades: number; wins: number; total_r: number }>;
  bars_available?: number;
  window_limited?: boolean;
  window_note?: string | null;
  note?: string;
};

export type StrategySummary = {
  id: string;
  name: string;
  family: string | null;
  family_name: string | null;
  detector: string | null;
};

/** A replay of one catalog strategy: the desk's real layer, not a preset rule set. */
export type StrategyBacktestResult = {
  strategy: { id: string; name: string; family: string | null; family_name: string | null };
  symbol: string;
  timeframe: string;
  bars: number;
  bars_available: number;
  samples: number;
  setups: number;
  no_setup: number;
  trades: number;
  wins: number;
  losses: number;
  win_rate: number | null;
  win_rate_visible: boolean;
  total_r: number;
  expectancy: number | null;
  max_drawdown: number;
  avg_r: number | null;
  equity: number[];
  directional?: number;
  outcomes?: {
    tp1_rate: number | null;
    tp2_rate: number | null;
    tp1_then_be_rate?: number | null;
    sl_rate?: number | null;
    timed_out_rate?: number | null;
    stop_rate?: number | null;
  };
  by_session?: Record<string, { trades: number; win_rate: number | null; total_r: number; expectancy: number | null }>;
  costs?: {
    spread: number;
    slippage_per_fill: number;
    commission: number;
    friction_r_per_trade: number;
    friction_r_total: number;
    priced_into_r: boolean;
  };
  data_source?: {
    provider?: string | null;
    provider_symbol?: string | null;
    complete?: boolean;
    source?: string;
  };
  caveats?: string[];
  recent: Array<{
    at: number;
    side: string;
    entry: number;
    stop: number;
    target: number;
    r: number | null;
    state: string;
    status?: string;
    confidence?: number;
    friction_r?: number;
    gross_r?: number;
  }>;
  note: string;
  version: string;
  generated_at: number;
};

export type AdminCreditRequest = {
  id: string;
  amount: number;
  reason: string;
  status: "pending" | "approved" | "denied";
  admin_note: string | null;
  granted_amount: number | null;
  created_at: number;
  decided_at: number | null;
  user: {
    id: string;
    name: string;
    email: string;
    plan: string;
    avatar?: string | null;
    last_ip?: string | null;
    last_seen_at?: number | null;
  };
  usage: {
    signals: number;
    signals_limit: number;
    analyzer: number;
    analyzer_limit: number;
    credits: number;
    credits_limit: number;
    credits_bonus: number;
  };
};

/* ── endpoints used by the UI ─────────────────────────────────────── */

export const deskApi = {
  health: () => request<{ status: string; version: string; uptime_seconds: number }>("/health"),
  meta: () => request<Record<string, unknown>>("/meta"),
  me: () => request<Me>("/me"),
  profile: () => request<Profile>("/profile"),
  patchProfile: (patch: { name?: string; avatar?: string | null }) =>
    request<Profile>("/profile", { method: "PATCH", body: JSON.stringify(patch) }),
  /** Public Turnstile config (off without keys): whether /login renders the widget. */
  turnstile: () => request<{ configured: boolean; site_key: string }>("/auth/turnstile"),
  login: (email: string, password: string, website = "", turnstileToken = "") =>
    request<{ user: Me["user"]; usage: Usage } | TwoFactorChallenge>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password, website, turnstile_token: turnstileToken }),
    }),
  /** Second step of a 2FA sign-in; returns the session payload like /auth/login. */
  twoFactorVerify: (email: string, code: string) =>
    request<{ user: Me["user"]; usage: Usage }>("/auth/2fa/verify", {
      method: "POST",
      body: JSON.stringify({ email, code }),
    }),
  /** Enrolment: e-mail a 6-digit code to the signed-in account. */
  twoFactorSend: () =>
    request<{ already_enabled?: boolean; sent: boolean; delivery: string; expires_in?: number; debug_code?: string }>(
      "/auth/2fa/send",
      { method: "POST" },
    ),
  twoFactorConfirm: (code: string) =>
    request<{ enabled: boolean; already_enabled?: boolean }>("/auth/2fa/confirm", {
      method: "POST",
      body: JSON.stringify({ code }),
    }),
  twoFactorDisable: (password: string) =>
    request<{ enabled: boolean }>("/auth/2fa/disable", { method: "POST", body: JSON.stringify({ password }) }),
  /** Change the password while signed in (other sessions are revoked). */
  changePassword: (currentPassword: string, newPassword: string) =>
    request<{ changed: boolean }>("/auth/password/change", {
      method: "POST",
      body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
    }),
  /** Start a self-service reset (same response whether or not the address exists). */
  forgotPassword: (email: string, website = "", turnstileToken = "") =>
    request<{ requested: boolean; delivery?: string; sent?: boolean; expires_in?: number; debug_code?: string }>(
      "/auth/password/forgot",
      { method: "POST", body: JSON.stringify({ email, website, turnstile_token: turnstileToken }) },
    ),
  /** Finish a self-service reset with the e-mailed code and a new password. */
  resetPassword: (email: string, code: string, newPassword: string, website = "", turnstileToken = "") =>
    request<{ reset: boolean }>("/auth/password/reset", {
      method: "POST",
      body: JSON.stringify({ email, code, new_password: newPassword, website, turnstile_token: turnstileToken }),
    }),
  register: (email: string, name: string, password: string, website = "", turnstileToken = "") =>
    request<{ user: Me["user"]; usage: Usage }>("/auth/register", {
      method: "POST",
      body: JSON.stringify({ email, name, password, website, turnstile_token: turnstileToken }),
    }),
  logout: () => request<{ signed_out: boolean }>("/auth/logout", { method: "POST" }),
  /** Whether this server has Google OAuth credentials configured. */
  googleStatus: () => request<{ configured: boolean; redirect_uri: string | null }>("/auth/google/status"),
  /** Trade the one-time ticket from the Google callback for a session cookie. */
  googleExchange: (handoff: string) =>
    request<{ user: Me["user"]; usage: Usage; next: string }>("/auth/google/exchange", {
      method: "POST",
      body: JSON.stringify({ handoff }),
    }),
  analyze: (
    symbol: string,
    timeframe: string,
    source: "terminal" | "best_setup" | "chart_analyzer" = "terminal",
    extra?: { playbook?: string; risk?: string; mode?: string },
  ) =>
    request<{ card: Card; cached: boolean; alerts: CardAlert[] }>("/cards/analyze", {
      method: "POST",
      body: JSON.stringify({ symbol, timeframe, source, ...(extra ?? {}) }),
    }),
  cards: (limit = 20) => request<{ cards: Card[]; count: number }>(`/cards?limit=${limit}`),
  card: (id: string) =>
    request<{ card: Card; events: CardEventRow[]; alerts: CardAlert[] }>(`/cards/${id}`),
  armCard: (id: string) =>
    request<{
      card: Card;
      alerts: CardAlert[];
      added: Array<{ id: string; kind: string; level: number; label: string; state: string }>;
      already_armed: string[];
      count: number;
      used: number;
      limit: number;
    }>(`/cards/${id}/arm`, { method: "POST" }),
  recheck: (id: string) => request<{ outcome: string; message: string; card: Card; rechecks_left?: number }>(`/cards/${id}/recheck`, { method: "POST" }),
  dismiss: (id: string) => request<{ card: Card }>(`/cards/${id}/dismiss`, { method: "POST" }),
  signals: (limit = 30, symbol?: string) =>
    request<{ signals: SignalRow[]; count: number; total: number; live_total: number }>(
      `/signals?limit=${limit}${symbol ? `&symbol=${encodeURIComponent(symbol)}` : ""}`,
    ),
  trackRecord: (window: "7d" | "30d" | "all" = "all", symbol?: string) =>
    request<TrackRecord>(
      `/track-record?window=${window}${symbol ? `&symbol=${encodeURIComponent(symbol)}` : ""}`,
    ),
  alerts: () => request<{ alerts: Array<{ id: string; symbol: string; kind: string; level: number; state: string }>; used: number; limit: number }>("/alerts"),
  createAlert: (symbol: string, kind: string, level: number) =>
    request<{ alert: { id: string } }>("/alerts", { method: "POST", body: JSON.stringify({ symbol, kind, level }) }),
  deleteAlert: (id: string) => request<{ deleted: string }>(`/alerts/${id}`, { method: "DELETE" }),
  ask: (
    question: string,
    chartSnap = false,
    chart?: {
      symbol?: string;
      timeframe?: string;
      snapshot?: Record<string, unknown>;
      threadId?: string | null;
      provider?: string | null;
      model?: string | null;
    },
  ) =>
    request<{
      answer: string;
      credits_charged: number;
      usage: Usage;
      source?: "llm" | "rules";
      provider?: string | null;
      model?: string | null;
      fallback_reason?: string | null;
      thread_id?: string;
      drawings?: ChartDrawing[];
    }>("/chat/ask", {
      method: "POST",
      body: JSON.stringify({
        question,
        chart_snap: chartSnap,
        thread_id: chart?.threadId ?? null,
        symbol: chart?.symbol,
        timeframe: chart?.timeframe,
        snapshot: chart?.snapshot,
        provider: chart?.provider ?? null,
        model: chart?.model ?? null,
      }),
    }),
  chatModels: () =>
    request<{
      models: Array<{
        provider: string;
        provider_label: string;
        model: string;
        default: boolean;
      }>;
      default: { provider: string; model: string };
    }>("/chat/models"),
  indicators: (symbol: string, timeframe: string, signal?: AbortSignal) =>
    request<Record<string, unknown>>(`/indicators?symbol=${symbol}&timeframe=${timeframe}`, { signal }),
  performance: () =>
    request<{
      trades: number;
      closed: number;
      wins: number;
      losses: number;
      win_rate: number | null;
      total_r: number;
      expectancy_r: number | null;
      max_drawdown_r: number;
      open: Array<Record<string, unknown>>;
      equity: number[];
      by_symbol: Array<{ symbol: string; trades: number; wins: number; total_r: number; win_rate?: number }>;
      rule: string;
    }>("/performance"),
  settings: () =>
    request<{
      settings: {
        symbol: string;
        timeframe: string;
        playbook: string;
        risk: string;
        mode: string;
        target_range: string;
        notifications: { email: boolean; telegram: boolean; regime_change: boolean; plan_level: boolean };
        telegram: { linked: boolean; linked_at: number | null };
        updated_at: number;
      };
      usage: Usage;
    }>("/settings"),
  patchSettings: (patch: Record<string, unknown>) =>
    request<{ settings: Record<string, unknown> }>("/settings", { method: "PATCH", body: JSON.stringify(patch) }),
  plans: () =>
    request<{
      plans: Array<{
        id: string;
        name: string;
        label: string;
        tagline: string;
        price: number;
        yearly: number | null;
        signals_per_day: number;
        chat_credits_per_day: number;
        alerts: number;
        analyzer_per_day: number;
        unlimited: boolean;
        features: PlanFeature[];
        highlights: string[];
      }>;
      order: string[];
      note: string;
    }>("/billing/plans"),
  checkout: (plan: string, cycle: "monthly" | "yearly") =>
    request<{ subscription: { reference: string }; qr: { payload: string } }>("/billing/checkout", {
      method: "POST",
      body: JSON.stringify({ plan, cycle }),
    }),
  confirmPaid: (reference: string) =>
    request<{ plan: string }>("/billing/confirm", { method: "POST", body: JSON.stringify({ reference }) }),
  push: () => request<{ pushed: boolean }>("/account/export").catch(() => ({ pushed: false })),

  /* ── trades and journal ─────────────────────────────────────────── */
  trades: () => request<{ trades: TradeRow[]; count: number }>("/trades"),
  createTrade: (body: Record<string, unknown>) =>
    request<{ trade: TradeRow }>("/trades", { method: "POST", body: JSON.stringify(body) }),
  closeTrade: (id: string, body: { exit: number; state: string }) =>
    request<{ trade: TradeRow }>(`/trades/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteTrade: (id: string) => request<{ deleted: string }>(`/trades/${id}`, { method: "DELETE" }),
  journal: () => request<{ entries: JournalRow[] }>("/journal"),
  addJournal: (body: JournalInput) =>
    request<{ entry: JournalRow }>("/journal", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateJournal: (id: string, patch: Partial<JournalInput>) =>
    request<{ entry: JournalRow }>(`/journal/${id}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    }),
  deleteJournal: (id: string) => request<{ deleted: string }>(`/journal/${id}`, { method: "DELETE" }),

  /* ── content ────────────────────────────────────────────────────── */
  strategies: () => request<StrategyCatalog>("/strategies"),
  news: (limit = 20, tag?: string) =>
    request<NewsFeed>(`/news?limit=${limit}${tag && tag !== "All" ? `&tag=${encodeURIComponent(tag)}` : ""}`),
  newsSignals: () => request<NewsSignalFeed>("/news-signals"),
  /** Translate headlines/labels; the original is kept by the caller. */
  translate: (texts: string[], target: "km" | "en" = "km") =>
    request<{
      items: Array<string | null>;
      provider: string | null;
      model?: string | null;
      failed: number;
      reason: string | null;
      target: string;
      cached?: boolean;
    }>("/translate", { method: "POST", body: JSON.stringify({ texts, target }) }),
  events: (limit = 12, includePast = true) =>
    request<HighImpactBoard>(`/markets/events?limit=${limit}&include_past=${includePast}`),
  eventRead: (id: string) => request<HighImpactEvent>(`/markets/events/${id}/read`),
  newsImpact: (limit = 24) => request<NewsImpactFeed>(`/markets/news/impact?limit=${limit}`),
  newsAnalyze: (body: { limit?: number; items?: NewsImpactItem[]; symbols?: string[] }) =>
    request<NewsStance>("/markets/news/analyze", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  pulse: () =>
    request<{
      updated_at: number;
      rebuild_every_minutes: number;
      symbols: Array<{ symbol: string; bias: string; factors: string; note: string; key_level: number }>;
      note: string;
    }>("/pulse"),
  goldFocus: () =>
    request<{
      symbol: string;
      engine: string;
      engine_version: string;
      engine_label: string;
      price: number;
      as_of: number;
      ready: number;
      best: {
        timeframe: string;
        direction: "BUY" | "SELL";
        order_type: string | null;
        entry: number;
        stop: number;
        tp1: number;
        tp2: number;
        tp3: number | null;
        rr: number | null;
        tier: string | null;
        tier_label: string | null;
        grade: string | null;
        strength: number | null;
        strength_score: number | null;
        trigger: string | null;
        warnings: string[];
        reason: string | null;
      } | null;
      rows: Array<{
        timeframe: string;
        available: boolean;
        direction: "BUY" | "SELL" | null;
        trade_ready: boolean;
        tier: string | null;
        tier_label: string | null;
        grade: string | null;
        strength: number | null;
        strength_score: number | null;
        order_type: string | null;
        entry: number | null;
        stop: number | null;
        tp1: number | null;
        tp2: number | null;
        tp3: number | null;
        rr: number | null;
        trigger: string | null;
        warnings: string[];
        reason: string | null;
      }>;
    }>("/markets/gold-focus"),
  marketsStatus: () =>
    request<{
      live: boolean;
      last_ok: number | null;
      last_error: string | null;
      calls: number;
      failures: number;
      symbols: Record<string, { provider: string; ticker: string; note: string }>;
    }>("/markets/status"),

  /* ── analyzer / indicators ──────────────────────────────────────── */
  /** Start a read as a job: a screenshot read outlives a normal web request. */
  chartAnalyzeStart: (body: {
    symbol: string;
    timeframe: string;
    filename: string;
    size_bytes: number;
    platform: string;
    image_base64?: string;
    image_mime?: "image/png" | "image/jpeg" | "image/webp";
  }) =>
    request<{ job_id: string; steps: Array<{ key: string; label: string }> }>("/chart-analyzer/jobs", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  chartAnalyzeStatus: (jobId: string) =>
    request<{
      job_id: string;
      status: "running" | "done" | "failed";
      stage: string;
      stage_label: string;
      stage_detail: Record<string, unknown>;
      steps: Array<{ key: string; label: string; at: number; detail: Record<string, unknown> }>;
      steps_planned: Array<{ key: string; label: string }>;
      elapsed_ms: number;
      error: string | null;
      result: ChartRead | null;
    }>(`/chart-analyzer/jobs/${jobId}`),
  chartAnalyzeFeedback: (jobId: string, rating: "up" | "down", note?: string) =>
    request<{ job_id: string; rating: "up" | "down"; recorded: boolean }>(
      `/chart-analyzer/jobs/${jobId}/feedback`,
      { method: "POST", body: JSON.stringify({ rating, note: note || null }) },
    ),
  chartAnalyze: (body: {
    symbol: string;
    timeframe: string;
    filename: string;
    size_bytes: number;
    platform: string;
    image_base64?: string;
    image_mime?: "image/png" | "image/jpeg" | "image/webp";
  }) =>
    request<{
      stages: Array<{ name: string; status: string }>;
      checked: string;
      symbol: string;
      timeframe: string;
      /** The shared decision engine that priced this read (Engine v12). */
      engine?: string | null;
      engine_version?: string | null;
      engine_label?: string | null;
      analyzer_version?: string | null;
      analyzer_label?: string | null;
      screenshot_stored: boolean;
      /** The one market this read was allowed to look at (Phase 1 contract). */
      snapshot?: {
        symbol: string;
        timeframe: string;
        as_of: number;
        bars: number;
        provider: string;
        data_status: string;
        closed_bars_only: boolean;
        fingerprint: string;
        source?: string;
        provider_ts?: number | null;
        received_at?: number | null;
      };
      /** May this snapshot be traded on, and if not, why not. */
      data_quality?: {
        usable: boolean;
        reason: string | null;
        as_of: number;
        bars: number;
        age_minutes?: number;
        age_bars?: number;
        limit_minutes?: number;
        stale?: boolean;
        market_closed?: boolean;
        closed_bars_only: boolean;
        provider: string;
        data_status: string;
        fingerprint: string;
        note?: string | null;
      };
      /** Engine output grouped the way the page reads it: technical, structure, ICT, SMC, SNR, PA, MTF. */
      sections?: {
        technical?: { trend?: string; momentum?: string; volatility?: string; indicators: string[] };
        structure?: string[];
        ict?: string[];
        smc?: string[];
        snr?: string[];
        liquidity?: string[];
        price_action?: string[];
        mtf?: { timeframe?: string | null; bias?: string | null; agreement?: string | null; summary?: string | null };
        vision?: {
          bias: string;
          engine_bias: string | null;
          agreement: string;
          score: number;
          corroborated: number;
          checks: Array<{ level: string; quoted: number | null; measured: number | null; status: string; note: string }>;
          notes: string[];
        } | null;
        strategies_detected?: string[];
      };
      /** What the vision model drew, checked against measured structure. */
      vision_cross?: {
        bias: string;
        engine_bias: string | null;
        agreement: string;
        score: number;
        corroborated: number;
        notes: string[];
        checks?: Array<{
          level: string;
          quoted: number | null;
          measured: number | null;
          status: string;
          note: string;
        }>;
      } | null;
      /** The case against the read, built from the evidence it already recorded. */
      counter?: {
        direction: string;
        against: string[];
        invisible: string[];
        would_veto: string[];
      };
      /** Global intelligence: headlines with their age, fundamentals by asset class, sentiment split. */
      intel?: {
        news?: {
          fresh: number;
          stale: number;
          undated: number;
          dropped_duplicates: number;
          sources: string[];
          missing: string[];
          items: Array<{
            title: string;
            source: string;
            reliability: string;
            age_minutes: number | null;
            fresh: boolean;
            kind: string;
            freshness_note?: string | null;
            url?: string | null;
          }>;
        };
        fundamentals?: {
          asset_class: string;
          coverage: string;
          missing: string[];
          not_applicable: string[];
          rows: Array<{ key: string; label: string; value: unknown; available: boolean; kind: string }>;
          missing_note?: string | null;
        };
        sentiment?: {
          state: string;
          score: number;
          direct: Array<{ name: string; value: number; unit?: string }>;
          proxies: Array<{ name: string; value: number; unit?: string }>;
          conflicts: string[];
          missing: string[];
        };
      };
      /** Every claim, told apart by warrant: observed, inferred, confirmed, uncertain. */
      evidence?: Array<{
        kind: "observed" | "inferred" | "confirmed" | "uncertain";
        source: string;
        claim: string;
        value?: unknown;
        detail?: string | null;
        as_of?: number | null;
        fingerprint?: string | null;
        refs?: string[];
      }>;
      evidence_summary?: {
        total: number;
        by_kind: Record<"observed" | "inferred" | "confirmed" | "uncertain", number>;
        by_source: Record<string, number>;
        as_of: number | null;
        fingerprint: string | null;
      };
      image: {
        read: boolean;
        reason?: string;
        provider?: string;
        model?: string;
        latency_ms?: number | null;
        summary?: string;
        resolved_from_image?: boolean;
        agrees?: boolean | null;
        live_price?: number;
        price_difference_pct?: number | null;
        stale?: { detected: boolean; tolerance_pct: number; message: string | null };
        candles_read?: number;
        series_offset_pct?: number;
        accuracy_warning?: string;
        analysis_source?: string;
        candles_ignored?: string;
        price_range?: { min: number | null; max: number | null };
        levels_used?: { stop_level: number; note: string; stop_distance: number };
        levels_ignored?: string;
        series_ignored?: string;
        consensus?: {
          agrees: boolean;
          agreed_fields: string[];
          disputed_fields: string[];
          price_gap_pct: number | null;
          providers: string[];
        } | null;
        quality?: {
          version: string;
          score: number;
          usable_levels: boolean;
          usable_series: boolean;
          checks: Array<{ id: string; status: string; detail: string }>;
        } | null;
        cross_check?: {
          bias: string;
          engine_bias: string | null;
          agreement: string;
          score: number;
          corroborated: number;
          notes?: string[];
          checks?: Array<{
            level: string;
            quoted: number | null;
            measured: number | null;
            status: string;
            note: string;
          }>;
        } | null;
        reading?: {
          symbol: string | null;
          timeframe: string | null;
          last_price: number | null;
          trend: "up" | "down" | "range" | "unclear";
          bias: "bullish" | "bearish" | "neutral";
          support: number | null;
          resistance: number | null;
          patterns: string[];
          indicators: string[];
          notes: string;
          confidence: number;
        };
      };
      card: Card;
      signal_withheld?: string | null;
      /** All four candidates from one setup, and the one that survived the desk's checks. */
      candidates?: {
        status: "SIGNAL" | "WAITING FOR VALID ENTRY";
        note: string;
        evaluated?: number;
        signal_type?: "BUY" | "SELL" | "BUY_LIMIT" | "SELL_LIMIT";
        order_type?: "MARKET" | "LIMIT";
        entry?: number;
        stop?: number;
        tp1?: number;
        tp2?: number;
        tp3?: number | null;
        rr?: number | null;
        distance_atr?: number | null;
        zone?: { kind: string | null; level: number | null } | null;
        best?: { kind: string; score: number } | null;
        candidates: Array<{
          kind: "BUY" | "SELL" | "BUY_LIMIT" | "SELL_LIMIT";
          side: "BUY" | "SELL";
          order_type: "MARKET" | "LIMIT";
          entry: number | null;
          stop: number | null;
          tp1: number | null;
          tp2: number | null;
          tp3?: number | null;
          rr: number | null;
          distance_atr: number | null;
          score: number;
          eligible: boolean;
          blockers: string[];
          notes: string[];
        }>;
      } | null;
      htf?: {
        available: boolean;
        timeframe: string;
        bias?: "BULLISH" | "BEARISH" | "NEUTRAL";
        decision?: "BUY" | "SELL" | "NEUTRAL";
        trend?: string;
        momentum?: string;
        confidence?: number;
        summary?: string;
        engine_direction?: string | null;
        key_level?: { support: number; resistance: number } | null;
        agreement?: "confirms" | "conflicts" | "neutral" | "unknown";
        reason?: string | null;
        status?: string;
      };
      agents: import("./analysis-types").SixAgentOutcome | null;
      signal: {
        direction: "BUY" | "SELL";
        entry: number;
        stop: number;
        tp1: number;
        tp2: number;
        tp3?: number | null;
        rr_tp1: number | null;
        rr_tp2: number | null;
        rr_tp3?: number | null;
        kind: string;
        /** MARKET means the entry sits on the price; LIMIT means it waits for a pullback. */
        order_type?: "MARKET" | "LIMIT";
        entry_vs_price_pct?: number | null;
        source: string;
        factors: { met: number; total: number };
        reasoning: string;
        /** Which rung of the gate ladder built this plan, and how strong that rung is. */
        tier?: string;
        tier_label?: string;
        quality?: "high" | "medium" | "low";
        quality_note?: string | null;
        /** The level audit objected; the plan is published anyway, at low quality. */
        audit_refused?: boolean;
        repaired?: boolean;
        trigger?: string;
        stop_atr?: number;
        htf_trend?: string;
        strategy?: string;
        engine?: string | null;
        engine_version?: string | null;
        engine_label?: string | null;
        strength?: number | null;
        grade?: string | null;
        trade_ready?: boolean | null;
        gold_precision?: {
          profile: string;
          label: string;
          trade_ready: boolean;
          reason: string | null;
          grade: string | null;
          score: number | null;
          tier: string | null;
        } | null;
        warnings?: string[];
      } | null;
      usage: Usage;
    }>("/chart-analyzer/analyze", { method: "POST", body: JSON.stringify(body) }),
  askIndicators: (question: string, symbol: string, timeframe: string) =>
    request<{ answer: string; usage: Usage }>("/indicators/ask", {
      method: "POST",
      body: JSON.stringify({ question, symbol, timeframe }),
    }),

  /* ── chat ───────────────────────────────────────────────────────── */
  chatThreads: () =>
    request<{ threads: Array<{ id: string; title: string; created_at: number; updated_at: number }> }>("/chat/threads"),
  threadMessages: (id: string) =>
    request<{ messages: Array<{ id: string; role: string; body: string; created_at: number }> }>(
      `/chat/threads/${id}/messages`,
    ),

  /* ── backtest ───────────────────────────────────────────────────── */
  backtest: (body: { rules: string; symbol: string; timeframe: string; bars: number; rr: number }) =>
    request<BacktestResult>("/backtest", { method: "POST", body: JSON.stringify(body) }),
  backtestStrategy: (body: {
    strategy: string;
    symbol: string;
    timeframe: string;
    bars: number;
    samples: number;
  }) =>
    request<StrategyBacktestResult>("/backtest/strategy", { method: "POST", body: JSON.stringify(body) }),
  backtestStrategies: () =>
    request<{
      strategies: StrategySummary[];
      families: Array<{ id: string; name: string; strategies: number }>;
    }>("/backtest/strategies"),
  backtestPresets: () =>
    request<{ presets: Array<{ id: string; name: string; rules: string }>; limits: { min_bars: number; max_bars: number; min_trades_for_win_rate: number } }>(
      "/backtest/presets",
    ),

  /* ── admin ──────────────────────────────────────────────────────── */
  adminOverview: () =>
    request<{
      users: number;
      by_plan: Record<string, number>;
      signals_today: number;
      cards_24h: number;
      paid_subscriptions: number;
      revenue_total: number;
      revenue_by_plan: Record<string, number>;
      new_traders_7d: number;
      expiring_soon_7d: number;
      active_today: number;
      staff: number;
      pending_credit_requests: number;
      credit_requests_today: number;
      credits_granted_today: number;
      signups_14d: Array<{ day: string; count: number }>;
      activity_14d: Array<{ day: string; signals: number; analyzer: number; credits: number; active: number }>;
      expiring: Array<{ id: string; name: string; email: string; plan: string; plan_expires_at: number }>;
      plans: Array<{
        id: string;
        name: string;
        label?: string;
        tagline?: string;
        price: number;
        yearly?: number | null;
        signals_per_day?: number;
        chat_credits_per_day?: number;
        alerts?: number;
        analyzer_per_day?: number;
        highlights?: string[];
      }>;
      limits: Record<string, { signals_per_day: number; analyzer_per_day: number; price: number }>;
    }>("/admin/overview"),
  adminUsers: (params: { q?: string; plan?: string; limit?: number; offset?: number } = {}) => {
    const query = new URLSearchParams();
    if (params.q) query.set("q", params.q);
    if (params.plan) query.set("plan", params.plan);
    if (params.limit) query.set("limit", String(params.limit));
    if (params.offset) query.set("offset", String(params.offset));
    const suffix = query.toString();
    return request<{
      total: number;
      users: Array<{
        id: string;
        email: string;
        name: string;
        plan: string;
        plan_expires_at: number | null;
        plan_expired: boolean;
        is_admin: boolean;
        email_verified: boolean;
        two_factor_enabled?: boolean;
        password_weak?: boolean;
        avatar?: string | null;
        signup_ip?: string | null;
        last_ip?: string | null;
        last_seen_at?: number | null;
        created_at: number;
        usage: { signals: number; signals_limit: number; analyzer: number; analyzer_limit: number; chat: number; chat_limit: number; chat_bonus?: number };
      }>;
      offset: number;
      limit: number;
    }>(`/admin/users${suffix ? `?${suffix}` : ""}`);
  },
  adminUser: (id: string) => {
    type AdminTrader = {
      id: string;
      email: string;
      name: string;
      plan: string;
      plan_expires_at: number | null;
      plan_expired: boolean;
      is_admin: boolean;
      email_verified: boolean;
      two_factor_enabled?: boolean;
      password_weak?: boolean;
      avatar?: string | null;
      signup_ip?: string | null;
      last_ip?: string | null;
      last_seen_at?: number | null;
      created_at: number;
      usage: { signals: number; signals_limit: number; analyzer: number; analyzer_limit: number; chat: number; chat_limit: number; chat_bonus?: number };
    };
    return request<{
      user: AdminTrader;
      usage_7d: Array<{ day: string; signals: number; analyzer: number; credits: number }>;
      stats: { active_days_30d: number; signals_30d: number; last_active_day: string | null; cards_total: number };
      subscriptions: Array<{
        id: string;
        plan: string;
        cycle: string;
        amount: number;
        state: string;
        created_at: number;
        activated_at: number | null;
        expires_at: number | null;
      }>;
      referral: { code: string; signups: number; rewarded_at: number | null } | null;
      credit_requests: AdminCreditRequest[];
      events: Array<{ id: number; user_id: string | null; action: string; detail: string | null; created_at: number }>;
    }>(`/admin/users/${id}`);
  },
  adminCreditRequests: (status: "pending" | "approved" | "denied" | "all" = "pending") =>
    request<{
      requests: AdminCreditRequest[];
      pending_total: number;
      status: string;
    }>(`/admin/credit-requests?status=${status}`),
  adminDecideCreditRequest: (
    id: string,
    body: { status: "approved" | "denied"; amount?: number; note?: string },
  ) =>
    request<{ request: AdminCreditRequest; user: Record<string, unknown>; usage: Record<string, unknown> }>(
      `/admin/credit-requests/${id}/decide`,
      { method: "POST", body: JSON.stringify(body) },
    ),
  adminDeleteUser: (id: string) =>
    request<{ deleted: boolean; id: string; email: string; deleted_at: number }>(`/admin/users/${id}`, {
      method: "DELETE",
    }),
  adminSetUser: (
    id: string,
    body: {
      plan?: string;
      is_admin?: boolean;
      plan_expires_at?: number | null;
      plan_expires_days?: number;
      email_verified?: boolean;
    },
  ) =>
    request<{ user: Record<string, unknown>; changed: Record<string, unknown> }>(`/admin/users/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  adminAudit: (limit = 100, userId?: string) => {
    const query = new URLSearchParams({ limit: String(limit) });
    if (userId) query.set("user_id", userId);
    return request<{
      events: Array<{ id: number; user_id: string | null; action: string; detail: string | null; created_at: number }>;
    }>(`/admin/audit?${query.toString()}`);
  },

  /* ── billing / promo / telegram ─────────────────────────────────── */
  billingCurrent: () =>
    request<{ plan: string; limits: Record<string, number>; subscription: Record<string, unknown> | null }>(
      "/billing/current",
    ),
  /** What the desk has learned about itself, and the block the model is given. */
  memory: (symbol: string, timeframe: string) =>
    request<{
      stats: { closed: number; hits: number; hit_rate: number | null; expectancy_r: number | null };
      demo: { closed: number; hits: number; hit_rate: number | null };
      lessons: { key: string | null; statement: string; sample_size: number; validated: boolean }[];
      prompt: string | null;
      min_validated: number;
    }>(
      `/engines/learning/memory?symbol=${encodeURIComponent(symbol)}&timeframe=${encodeURIComponent(timeframe)}`,
    ),

  /** What this plan has left today, from the row the API enforces against. */
  accountCreditRequests: () =>
    request<{
      requests: Array<{
        id: string;
        amount: number;
        reason: string;
        status: "pending" | "approved" | "denied";
        admin_note: string | null;
        granted_amount: number | null;
        created_at: number;
        decided_at: number | null;
      }>;
      pending: {
        id: string;
        amount: number;
        reason: string;
        status: "pending";
        created_at: number;
      } | null;
      usage: Usage;
    }>("/account/credit-requests"),
  requestCredit: (amount: number, reason: string) =>
    request<{ request: Record<string, unknown>; usage: Usage }>("/account/credit-requests", {
      method: "POST",
      body: JSON.stringify({ amount, reason }),
    }),
  usagePlan: () =>
    request<{
      plan: string;
      unlimited: boolean;
      price: number;
      usage: Usage;
      limits: {
        signals_per_day: number;
        credits_per_day: number;
        analyzer_per_day: number;
        analyzer_shots_per_day: number;
        alerts: number;
      };
    }>("/usage"),
  promo: () =>
    request<{
      trial: { available: boolean; days: number; requires: string };
      referral: { code: string; link: string; signups: number; target: number; reward_days: number; extra_signals_per_purchase: number };
    }>("/promo"),
  startTrial: () => request<{ trial: Record<string, unknown> }>("/promo/trial", { method: "POST" }),
  /** F-09: send a 6-digit code to the account's e-mail (one live code at a time). */
  requestEmailVerification: () =>
    request<{
      already_verified?: boolean;
      sent: boolean;
      delivery: string;
      expires_in?: number;
      debug_code?: string;
    }>("/auth/verify/send", { method: "POST" }),
  /** F-09: confirm the code and mark the mailbox verified. */
  confirmEmailVerification: (code: string) =>
    request<{ verified: boolean; already_verified?: boolean }>("/auth/verify/confirm", {
      method: "POST",
      body: JSON.stringify({ code }),
    }),
  /** F-09: connect Google to the signed-in account (a top-level navigation). */
  connectGoogleHref: "/api/desk/auth/google/start?link=1",
  claimReferral: (code: string) =>
    request<{ referral: Record<string, unknown> }>("/promo/referral", {
      method: "POST",
      body: JSON.stringify({ code }),
    }),
  telegram: () =>
    request<{
      configured: boolean;
      linked: boolean;
      chat_id: string | null;
      messages: Array<{ kind: string; body: string }>;
    }>("/telegram"),
  telegramLink: (chatId: string) =>
    request<{ linked: boolean; chat_id: string; title?: string }>("/telegram/link", {
      method: "POST",
      body: JSON.stringify({ chat_id: chatId }),
    }),
  telegramTest: () =>
    request<{ delivered: boolean; chat_id: string; message_id: number; message: string }>("/telegram/test", {
      method: "POST",
    }),
  telegramUnlink: () => request<{ linked: boolean }>("/telegram/unlink", { method: "POST" }),

  /* ── account ────────────────────────────────────────────────────── */
  exportData: () => request<Record<string, unknown>>("/account/export"),
  deleteAccount: () => request<{ deleted: boolean; purge_after: number }>("/account", { method: "DELETE" }),
  sweepSignals: () => request<{ regraded: number }>("/signals/sweep", { method: "POST" }),
};

/** The analyzer payload, named once so job polling can reuse it. */
export type ChartRead = Awaited<ReturnType<typeof deskApi.chartAnalyze>>;

