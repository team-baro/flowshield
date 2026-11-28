export type Cost = "base" | "stress";

export interface LedgerEvent {
  id: number;
  account: string | null;
  observation: number | null;
  version: number;
  kind: string;
  reason: string | null;
  payload: Record<string, unknown>;
}

export interface ObservationRecord {
  id: number;
  version: number;
  recorded_ms: number;
  payload: {
    block: number | null;
    block_hash: string | null;
    book_id: number | null;
    quantity: string | null;
    midpoint: string | null;
    dex_buy: string | null;
    dex_sell: string | null;
    cex_buy: string | null;
    cex_sell: string | null;
    error: string | null;
    raw: Record<string, unknown>;
  };
}

export interface Session {
  id: string;
  mode: "paper" | "demo" | "replay";
  status: string;
  started_ms: number;
  last_ms: number | null;
  deadline_ms: number;
  observed: number;
  rejected: number;
  quantity: string | null;
  latest_market: Pick<LedgerEvent, "id" | "observation" | "kind" | "reason"> | null;
  market: { chain_id?: number; pool?: string; quantity_precision?: number };
  first_fill: LedgerEvent | null;
  poll_seconds: number;
  version: number;
  notional: string;
  max_loss: string;
  enabled: boolean;
  trade_cooldown_seconds?: number;
  target_assets?: string[];
  supported_assets?: string[];
}

export interface Account {
  id: string;
  policy: string;
  cost: Cost;
  count: number;
  signals: number;
  net: string;
  volume: string;
  loss: string;
  excess_pnl: string | null;
  pending: boolean;
  balances: { dex_base: string; dex_quote: string; cex_base: string; cex_quote: string } | null;
  reasons: Record<string, number>;
  threshold: number;
}

export interface ChartPoint {
  observation: number;
  event: number;
  bps: string;
}

export interface Dashboard {
  session: Session;
  accounts: Account[];
  series: ChartPoint[];
}

export interface Proposal {
  id: string;
  version: number;
  changes: { notional?: string; poll_seconds?: number; max_loss?: string; enabled?: boolean; trade_cooldown_seconds?: number };
  state?: "pending" | "applied" | "stale";
  applied_version?: number;
}

export interface ChatAnswer {
  text: string;
  evidence?: Array<{ event?: number; observation?: number }>;
  proposal?: Proposal;
  degraded?: boolean;
  kind?: "positions" | "comparison" | "rejections" | "proposal" | "settings" | "help";
  account_id?: string;
}

export interface Conversation {
  id: string;
  title: string;
  created_ms: number;
  updated_ms: number;
}

export interface ConversationMessage extends ChatAnswer {
  id: string;
  role: "user" | "assistant";
  created_ms: number;
}

export interface ConversationDetail {
  conversation: Conversation;
  messages: ConversationMessage[];
  next_before?: number;
}

export const MODE_LABELS: Record<Session["mode"], string> = {
  demo: "Synthetic demo",
  paper: "Paper trading",
  replay: "Replay",
};

export const STATUS_LABELS: Record<string, string> = {
  RUNNING: "Collecting",
  COMPLETE: "Complete",
  INTERRUPTED: "Interrupted",
  PAUSED: "Paused",
};

export const POLICY_LABELS: Record<string, string> = {
  original_30bps: "Baseline",
  relaxed_5bps: "Lower threshold",
  relaxed_0bps: "Break-even",
  frequency_minus10bps: "Loss-tolerant",
};

export const REASONS: Record<string, string> = {
  BELOW_THRESHOLD: "Below threshold",
  ASSET_DISABLED: "HSK disabled",
  PAIR_LIMIT: "Fill limit reached",
  TRADE_COOLDOWN: "Trade cooldown active",
  LOSS_BUDGET: "Loss budget exceeded",
  INSUFFICIENT_INVENTORY: "Insufficient inventory",
  STATE_CONSUMED: "Quote or pool state reused",
  RECHECK_NOT_FRESH: "Fresh observation required",
  STALE: "Stale market data",
  FUTURE_TIMESTAMP: "Future timestamp",
  DEPTH_INSUFFICIENT: "Insufficient order book depth",
  BOOK_CROSSED: "Crossed order book",
  BOOK_INVALID: "Invalid order book",
  GATE_UNAVAILABLE: "Gate unavailable",
  RPC_UNAVAILABLE: "HSK RPC unavailable",
  RPC_CALL_FAILED: "On-chain quote failed",
  BLOCK_REORG: "Block hash changed",
  TIME_REVERSED: "Out-of-order timestamp",
  SOURCE_MALFORMED: "Malformed market data",
  QUANTITY_CHANGED: "Quote size mismatch",
  GATE_ORDER_LIMIT: "Outside Gate order limits",
  NO_LIQUIDITY: "No pool liquidity",
};

export function eventLabel(event: Pick<LedgerEvent, "kind">) {
  const labels: Record<string, string> = {
    MARKET_OBSERVED: "Observation accepted",
    MARKET_REJECTED: "Observation rejected",
    SIGNAL: "Trade signal",
    REJECTED: "Trade rejected",
    PAIRED_FILL: "Paper fill",
    SESSION_ENDED: "Session ended",
    SESSION_RESUMED: "Session resumed",
    CONFIG_APPLIED: "Settings updated",
    REPLAY_CONFIG: "Replay settings updated",
  };
  return labels[event.kind] ?? event.kind;
}

export function numberLabel(value: string | number | null | undefined, maxFractionDigits = 4, signed = false) {
  if (value == null || !Number.isFinite(Number(value))) return "—";
  return new Intl.NumberFormat("en-US", { maximumFractionDigits: maxFractionDigits,
    signDisplay: signed ? "exceptZero" : "auto" }).format(Number(value));
}

export function timeLabel(stamp: number | null) {
  if (!stamp) return "—";
  return new Intl.DateTimeFormat("en-US", {
    timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
  }).format(stamp);
}

export function parseSessionId(value: unknown) {
  return typeof value === "string" && /^[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}$/.test(value) ? value : undefined;
}

export function withSessionQuery(path: string, id?: string, run?: string) {
  if (!id && !run) return path;
  const url = new URL(path, "https://flowshield.invalid");
  if (run) url.searchParams.set("run", run);
  else if (id) url.searchParams.set("session", id);
  return url.pathname + url.search + url.hash;
}

export function sessionPath(id: string) {
  return "/api/sessions/" + encodeURIComponent(id);
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, detail: string) {
    super(detail);
    this.status = status;
  }
}

export async function fetchJson<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, { cache: "no-store", ...options });
  const body = await response.json().catch((): unknown => null);
  if (!response.ok) {
    const detail = body && typeof body === "object" && "detail" in body && typeof body.detail === "string"
      ? body.detail : "The request could not be completed.";
    throw new ApiError(response.status, detail);
  }
  return body as T;
}
