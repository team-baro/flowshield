import { locale, t } from "@/i18n";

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
  demo: t("legacy.mode.demo"),
  paper: t("legacy.mode.paper"),
  replay: t("legacy.mode.replay"),
};

export const STATUS_LABELS: Record<string, string> = {
  RUNNING: t("legacy.status.RUNNING"),
  COMPLETE: t("legacy.status.COMPLETE"),
  INTERRUPTED: t("legacy.status.INTERRUPTED"),
  PAUSED: t("legacy.status.PAUSED"),
};

export const POLICY_LABELS: Record<string, string> = {
  original_30bps: t("legacy.policy.original_30bps"),
  relaxed_5bps: t("legacy.policy.relaxed_5bps"),
  relaxed_0bps: t("legacy.policy.relaxed_0bps"),
  frequency_minus10bps: t("legacy.policy.frequency_minus10bps"),
};

export const REASONS: Record<string, string> = {
  BELOW_THRESHOLD: t("legacy.reason.BELOW_THRESHOLD"),
  ASSET_DISABLED: t("legacy.reason.ASSET_DISABLED"),
  PAIR_LIMIT: t("legacy.reason.PAIR_LIMIT"),
  TRADE_COOLDOWN: t("legacy.reason.TRADE_COOLDOWN"),
  LOSS_BUDGET: t("legacy.reason.LOSS_BUDGET"),
  INSUFFICIENT_INVENTORY: t("legacy.reason.INSUFFICIENT_INVENTORY"),
  STATE_CONSUMED: t("legacy.reason.STATE_CONSUMED"),
  RECHECK_NOT_FRESH: t("legacy.reason.RECHECK_NOT_FRESH"),
  STALE: t("legacy.reason.STALE"),
  FUTURE_TIMESTAMP: t("legacy.reason.FUTURE_TIMESTAMP"),
  DEPTH_INSUFFICIENT: t("legacy.reason.DEPTH_INSUFFICIENT"),
  BOOK_CROSSED: t("legacy.reason.BOOK_CROSSED"),
  BOOK_INVALID: t("legacy.reason.BOOK_INVALID"),
  GATE_UNAVAILABLE: t("legacy.reason.GATE_UNAVAILABLE"),
  RPC_UNAVAILABLE: t("legacy.reason.RPC_UNAVAILABLE"),
  RPC_CALL_FAILED: t("legacy.reason.RPC_CALL_FAILED"),
  BLOCK_REORG: t("legacy.reason.BLOCK_REORG"),
  TIME_REVERSED: t("legacy.reason.TIME_REVERSED"),
  SOURCE_MALFORMED: t("legacy.reason.SOURCE_MALFORMED"),
  QUANTITY_CHANGED: t("legacy.reason.QUANTITY_CHANGED"),
  GATE_ORDER_LIMIT: t("legacy.reason.GATE_ORDER_LIMIT"),
  NO_LIQUIDITY: t("legacy.reason.NO_LIQUIDITY"),
};

export function eventLabel(event: Pick<LedgerEvent, "kind">) {
  const labels: Record<string, string> = {
    MARKET_OBSERVED: t("legacy.event.MARKET_OBSERVED"),
    MARKET_REJECTED: t("legacy.event.MARKET_REJECTED"),
    SIGNAL: t("legacy.event.SIGNAL"),
    REJECTED: t("legacy.event.REJECTED"),
    PAIRED_FILL: t("legacy.event.PAIRED_FILL"),
    SESSION_ENDED: t("legacy.event.SESSION_ENDED"),
    SESSION_RESUMED: t("legacy.event.SESSION_RESUMED"),
    CONFIG_APPLIED: t("legacy.event.CONFIG_APPLIED"),
    REPLAY_CONFIG: t("legacy.event.REPLAY_CONFIG"),
  };
  return labels[event.kind] ?? event.kind;
}

export function numberLabel(value: string | number | null | undefined, maxFractionDigits = 4, signed = false) {
  if (value == null || !Number.isFinite(Number(value))) return "—";
  return new Intl.NumberFormat(locale, { maximumFractionDigits: maxFractionDigits,
    signDisplay: signed ? "exceptZero" : "auto" }).format(Number(value));
}

export function timeLabel(stamp: number | null) {
  if (!stamp) return "—";
  return new Intl.DateTimeFormat(locale, {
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
      ? body.detail : t("api.requestFailed");
    throw new ApiError(response.status, detail);
  }
  return body as T;
}
