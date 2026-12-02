import { hasMessage, t } from "@/i18n";
import { fetchJson } from "@/types";

export interface RunInfo {
  id: string;
  mode: string;
  source: string;
  status: string;
}

export interface RunSettings {
  max_notional: number;
  cooldown_seconds: number;
  max_loss: string;
  assets: string[];
}

export interface ComparisonAccount {
  id: string;
  asset: string;
  policy: string;
  delay_seconds: number;
  balances: Record<string, string> | null;
  settled_pnl: string;
  open_mark_pnl: string | null;
  completed: number;
  paused: boolean;
  peak_exposure: string;
  open_plan: string | null;
}

export interface TradePlan {
  id: string;
  account: string;
  asset: string;
  policy: string;
  state: string;
  direction: string;
  quantity: string;
  dex_success_ms?: number;
  expected_profit: string;
  settled_pnl: string | null;
  residual: string;
  reason: string;
  delay_seconds: number;
  selection?: { id: string; model?: string | null; latency_ms: number };
  recheck?: Record<string, unknown>;
  observed?: Record<string, unknown>;
  fills?: Record<string, unknown>[];
  version: number;
  reserve?: string;
  gas?: string;
  fee_quote?: string;
  fee_base?: string;
  unknown_leg?: string;
  eligible?: string[];
  rechecked_profit?: string;
  dex_cash_delta?: string;
  cex_cash_delta?: string;
}

export interface RunEvent {
  id: number;
  asset: string;
  plan_id: string | null;
  kind: string;
  reason: string;
  at_ms: number;
  details: Record<string, unknown>;
}

export interface QuoteFrame {
  recorded_ms: number;
  book_ms?: number;
  block?: number;
  block_hash?: string;
  error?: string | null;
  quotes?: {
    notional: string;
    quantity: string;
    dex_buy: string;
    dex_sell: string;
    cex_buy: string;
    cex_sell: string;
  }[];
}

export interface Run extends RunInfo {
  exposure_status?: "CLEAR" | "SUSPENDED" | "OPEN";
  open_plan_count?: number;
  version: number;
  settings: RunSettings;
  accounts: ComparisonAccount[];
  plans: TradePlan[];
  events: RunEvent[];
  market: Record<string, QuoteFrame>;
}

export interface RunMessage {
  role: "user" | "assistant";
  text: string;
  proposal?: { id: string; version: number; changes: Partial<RunSettings> } | null;
}

export function runApi(id: string) {
  return "/api/v3/sessions/" + encodeURIComponent(id);
}

export function sendJson<T>(url: string, data: Record<string, unknown>) {
  return fetchJson<T>(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
}

export function label(value: string) {
  const key = `runs.label.${value}` as const;
  if (hasMessage(key)) return t(key);
  return value.replaceAll("_", " ").toLowerCase().replace(/^./, (c) => c.toUpperCase());
}
