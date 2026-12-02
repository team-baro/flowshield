"use client";

import { useEffect, useState } from "react";
import { ArrowUpRight, ChevronDown, RefreshCw } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { locale, t } from "@/i18n";
import { fetchJson } from "@/types";
import { label } from "./types";

interface FundedTrade {
  asset: "ETH" | "BTC";
  direction: "DEX_BUY" | "DEX_SELL";
  chain_id: 177;
  transaction_hash: string;
  deployment_tx: string;
  block_number: number;
  settled_ms: number;
  quantity: string;
  quote_cash_pnl: string;
  pnl_after_gas_bound: string;
  fees_usdt: string;
  fees_base: string;
  residual: string;
  gas_wei: string;
  hsk_usdt_upper_bound: string;
  cex_fills: number;
  selection_source?: "live_feed_agent" | "operator" | "unrecorded";
  operator_assisted_hedge?: boolean;
}

interface OpenIntent {
  execution_id: string;
  direction: "DEX_BUY" | "DEX_SELL";
  state: "PREPARED" | "DEX_PENDING" | "HEDGE_PENDING" | "CEX_UNKNOWN" | "STOPPED";
  as_of_ms: number;
  residual_base: string | null;
}

interface Inventory {
  asset: "ETH" | "BTC";
  contract: string;
  observed_ms: number;
  block_number: number;
  block_hash: string;
  dex_spendable_base: string;
  dex_spendable_usdt: string;
  cex_available_base: string;
  cex_available_usdt: string;
  open_intents: OpenIntent[];
}

type Publication =
  | { status: "unpublished"; as_of_ms: null; trades: [] }
  | { status: "published"; as_of_ms: number; trades: FundedTrade[]; positions?: Inventory[] };

const txHash = /^0x[0-9a-f]{64}$/i;
const decimal = /^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$/;
const timestamp = (value: unknown): value is number =>
  typeof value === "number" && Number.isSafeInteger(value) && value > 0 && value <= 8640000000000000;

function validTrade(value: unknown): value is FundedTrade {
  if (!value || typeof value !== "object") return false;
  const trade = value as Record<string, unknown>;
  return trade.chain_id === 177 && (trade.asset === "ETH" || trade.asset === "BTC") &&
    (trade.direction === "DEX_BUY" || trade.direction === "DEX_SELL") && timestamp(trade.settled_ms) &&
    [trade.deployment_tx, trade.transaction_hash].every((hash) => typeof hash === "string" && txHash.test(hash)) &&
    [trade.block_number, trade.cex_fills].every((n) => typeof n === "number" && Number.isSafeInteger(n) && n > 0) &&
    typeof trade.gas_wei === "string" && /^\d+$/.test(trade.gas_wei) &&
    (trade.selection_source === undefined || ["live_feed_agent", "operator", "unrecorded"].includes(String(trade.selection_source))) &&
    (trade.operator_assisted_hedge === undefined || typeof trade.operator_assisted_hedge === "boolean") &&
    [trade.quantity, trade.quote_cash_pnl, trade.pnl_after_gas_bound, trade.fees_usdt, trade.fees_base,
      trade.residual, trade.hsk_usdt_upper_bound].every((n) => typeof n === "string" && n.length <= 96 && decimal.test(n));
}

const isDecimal = (value: unknown): value is string => typeof value === "string" && value.length <= 96 && decimal.test(value);

function validInventory(value: unknown): value is Inventory {
  if (!value || typeof value !== "object") return false;
  const item = value as Partial<Inventory>;
  return (item.asset === "ETH" || item.asset === "BTC") && timestamp(item.observed_ms) &&
    typeof item.contract === "string" && /^0x[a-f0-9]{40}$/i.test(item.contract) &&
    typeof item.block_hash === "string" && txHash.test(item.block_hash) &&
    Number.isSafeInteger(item.block_number) && Number(item.block_number) > 0 &&
    [item.dex_spendable_base, item.dex_spendable_usdt, item.cex_available_base, item.cex_available_usdt]
      .every((amount) => isDecimal(amount) && !amount.startsWith("-")) &&
    Array.isArray(item.open_intents) && item.open_intents.every((intent) => intent &&
      typeof intent.execution_id === "string" && txHash.test(intent.execution_id) &&
      (intent.direction === "DEX_BUY" || intent.direction === "DEX_SELL") &&
      ["PREPARED", "DEX_PENDING", "HEDGE_PENDING", "CEX_UNKNOWN", "STOPPED"].includes(intent.state) &&
      timestamp(intent.as_of_ms) && (intent.residual_base === null || isDecimal(intent.residual_base)));
}

function validPublication(value: unknown): value is Publication {
  if (!value || typeof value !== "object") return false;
  const data = value as Partial<Publication>;
  if (!Array.isArray(data.trades) || data.trades.length > 50) return false;
  if (data.status === "unpublished") return data.as_of_ms === null && data.trades.length === 0;
  return data.status === "published" && timestamp(data.as_of_ms) && data.trades.every(validTrade) &&
    (data.positions === undefined || (Array.isArray(data.positions) && data.positions.every(validInventory)));
}

const dateFormat = new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeStyle: "medium", timeZone: "UTC" });

function utc(ms: number) {
  return t("runs.format.utcTime", { time: dateFormat.format(ms) });
}

function ExplorerLink({ hash, children }: { hash: string; children: string }) {
  if (!txHash.test(hash)) return null;
  return (
    <a className="inline-flex items-center gap-1 underline underline-offset-4" target="_blank" rel="noopener noreferrer"
      href={"https://hsk.blockscout.com/tx/" + hash}>
      {children}<ArrowUpRight aria-hidden="true" className="size-3.5" />
    </a>
  );
}

function Settlement({ trade }: { trade: FundedTrade }) {
  const money = (value: string) => t("runs.format.usdt", { value });
  const units = (quantity: string) => t("runs.format.quantity", { quantity, asset: trade.asset });
  const facts = [
    [t("runs.plan.quantity"), units(trade.quantity)],
    [t("runs.funded.beforeGas"), money(trade.quote_cash_pnl)],
    [t("runs.funded.afterGas"), money(trade.pnl_after_gas_bound)],
    [t("runs.funded.fills"), trade.cex_fills],
    [t("runs.funded.selection"), t(trade.selection_source === "live_feed_agent" ? "runs.funded.agent" :
      trade.selection_source === "operator" ? "runs.funded.operator" : "runs.funded.unrecorded")],
    [t("runs.funded.hedgeRecovery"), t(trade.operator_assisted_hedge === undefined ? "runs.funded.unrecorded" :
      trade.operator_assisted_hedge ? "runs.funded.operatorAssisted" : "runs.funded.noOperatorRecovery")],
    [t("runs.funded.quoteFees"), money(trade.fees_usdt)],
    [t("runs.funded.baseFees"), units(trade.fees_base)],
    [t("runs.funded.residual"), units(trade.residual)],
    [t("runs.funded.gasUsed"), t("runs.funded.wei", { value: trade.gas_wei })],
    [t("runs.funded.gasRate"), t("runs.funded.gasRateValue", { value: trade.hsk_usdt_upper_bound })],
    [t("runs.market.hashKeyBlock"), trade.block_number],
  ] as const;
  return (
    <details className="group min-w-0 px-4 sm:px-5">
      <summary className="flex cursor-pointer list-none items-center gap-3 rounded-sm py-4 focus-visible:outline-2">
        <div className="grid min-w-0 flex-1 gap-0.5">
          <span className="text-sm font-semibold">{t("runs.funded.pair", { asset: trade.asset })}</span>
          <span className="text-xs text-muted-foreground">{t(trade.direction === "DEX_BUY" ? "runs.funded.dexBuy" : "runs.funded.dexSell")}</span>
        </div>
        <div className="grid min-w-0 justify-items-end gap-0.5 text-right">
          <span className="break-all text-sm font-medium tabular-nums">{money(trade.pnl_after_gas_bound)}</span>
          <span className="text-xs text-muted-foreground">{utc(trade.settled_ms)}</span>
        </div>
        <ChevronDown aria-hidden="true" className="size-4 shrink-0 text-muted-foreground transition-transform group-open:rotate-180 motion-reduce:transition-none" />
      </summary>
      <div className="grid gap-4 border-t pb-4 pt-4">
        <dl className="grid grid-cols-2 gap-4 sm:grid-cols-3">
          {facts.map(([name, value]) => (
            <div key={name} className="min-w-0">
              <dt className="text-xs text-muted-foreground">{name}</dt>
              <dd className="mt-1 break-words text-sm font-medium tabular-nums">{value}</dd>
            </div>
          ))}
        </dl>
        <div className="flex flex-wrap gap-4 text-sm">
          <ExplorerLink hash={trade.transaction_hash}>{t("runs.funded.swapReceipt")}</ExplorerLink>
          <ExplorerLink hash={trade.deployment_tx}>{t("runs.funded.deploymentReceipt")}</ExplorerLink>
        </div>
      </div>
    </details>
  );
}

function InventoryCard({ positions }: { positions: Inventory[] | undefined }) {
  return (
    <Card className="gap-0 py-0 shadow-none">
      <div className="border-b px-4 py-3 sm:px-5">
        <h2 className="text-sm font-semibold">{t("runs.funded.inventory")}</h2>
      </div>
      {!positions?.length ? (
        <p className="px-4 py-5 text-sm text-muted-foreground sm:px-5">{t(positions ? "runs.funded.noInventory" : "runs.funded.privateInventory")}</p>
      ) : (
        <div className="divide-y">
          {positions.map((item) => (
            <section key={item.contract + item.asset} className="grid min-w-0 gap-4 px-4 py-4 sm:px-5">
              <header>
                <h3 className="font-semibold">{item.asset}</h3>
                <p className="text-xs text-muted-foreground">{t("runs.funded.observed", { time: utc(item.observed_ms), block: item.block_number })}</p>
                <p className="mt-1 break-all font-mono text-xs text-muted-foreground">{item.contract}</p>
              </header>
              <dl className="grid gap-3 sm:grid-cols-2">
                {[
                  [t("runs.funded.dexInventory"), item.dex_spendable_base, item.dex_spendable_usdt],
                  [t("runs.funded.cexInventory"), item.cex_available_base, item.cex_available_usdt],
                ].map(([name, base, quote]) => (
                  <div key={name} className="min-w-0">
                    <dt className="text-xs text-muted-foreground">{name}</dt>
                    <dd className="mt-0.5 break-words text-sm tabular-nums">{t("runs.funded.balances", { base, asset: item.asset, quote })}</dd>
                  </div>
                ))}
              </dl>
              <div className="grid gap-2 text-sm">
                <h4 className="font-medium">{t("runs.funded.openIntents", { count: item.open_intents.length })}</h4>
                {item.open_intents.map((intent) => (
                  <div key={intent.execution_id} className="grid gap-0.5 border-t pt-2">
                    <span>{label(intent.state)} / {t(intent.direction === "DEX_BUY" ? "runs.funded.dexBuy" : "runs.funded.dexSell")}</span>
                    <span>{intent.residual_base == null ? t("runs.funded.unknownExposure") :
                      t("runs.funded.baseExposure", { value: intent.residual_base, asset: item.asset })}</span>
                    <span className="text-xs text-muted-foreground">{utc(intent.as_of_ms)}</span>
                  </div>
                ))}
              </div>
            </section>
          ))}
          <p className="px-4 py-3 text-xs leading-relaxed text-muted-foreground sm:px-5">{t("runs.funded.inventoryNote")}</p>
        </div>
      )}
    </Card>
  );
}

export function FundedResults() {
  const [publication, setPublication] = useState<Publication | null>(null);
  const [error, setError] = useState(false);
  const [loading, setLoading] = useState(true);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    let pending = false;
    let timer: ReturnType<typeof setTimeout>;
    async function read() {
      if (controller.signal.aborted || document.hidden || pending) return;
      clearTimeout(timer);
      pending = true;
      setLoading(true);
      try {
        const value = await fetchJson<unknown>("/api/v3/funded/results", { signal: controller.signal });
        if (controller.signal.aborted) return;
        if (!validPublication(value)) {
          setError(true);
        } else {
          setPublication(value);
          setError(false);
        }
      } catch {
        if (!controller.signal.aborted) setError(true);
      } finally {
        pending = false;
        if (!controller.signal.aborted) {
          setLoading(false);
          if (!document.hidden) timer = setTimeout(() => void read(), 60000);
        }
      }
    }
    function visibility() {
      clearTimeout(timer);
      if (!document.hidden) void read();
    }
    document.addEventListener("visibilitychange", visibility);
    void read();
    return () => {
      controller.abort();
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", visibility);
    };
  }, [attempt]);
  const published = publication?.status === "published";
  return (
    <main className="min-h-0 min-w-0 flex-1 overflow-y-auto">
      <div className="fs-enter mx-auto grid w-full max-w-5xl gap-6 px-4 py-6 sm:px-8 sm:py-9">
        <header className="grid justify-items-start gap-2">
          <Badge variant="outline">{t("runs.funded.network")}</Badge>
          <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">{t("runs.funded.title")}</h1>
          <p className="max-w-prose text-sm leading-relaxed text-muted-foreground">{t("runs.funded.intro")}</p>
        </header>
        <Card className="min-w-0 gap-0 overflow-hidden py-0 shadow-none">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b px-4 py-3 sm:px-5">
            <div>
              <h2 className="text-sm font-semibold">{t("runs.funded.pairs")}</h2>
              {published && <p className="mt-0.5 text-xs text-muted-foreground">{t("runs.funded.published", { time: utc(publication.as_of_ms) })}</p>}
            </div>
            <Button variant="outline" size="sm" disabled={loading} onClick={() => setAttempt((n) => n + 1)}>
              <RefreshCw aria-hidden="true" className={loading ? "motion-safe:animate-spin" : ""} />{t("runs.funded.refresh")}
            </Button>
          </div>
          {error && (
            <p role="alert" className="p-5 text-sm">{t(publication ? "runs.funded.refreshFailed" : "runs.funded.unavailable")}</p>
          )}
          {!publication ? !error && (
            <p role="status" className="p-5 text-sm text-muted-foreground">{t("runs.funded.loading")}</p>
          ) : !published || !publication.trades.length ? (
            <div className="grid gap-1 px-4 py-8 sm:px-5">
              <h3 className="text-sm font-medium">{t(published ? "runs.funded.empty" : "runs.funded.unpublished")}</h3>
              <p className="max-w-prose text-sm leading-relaxed text-muted-foreground">
                {t(published ? "runs.funded.emptyDetail" : "runs.funded.unpublishedDetail")}
              </p>
            </div>
          ) : (
            <>
              <p className="px-4 py-3 text-xs leading-relaxed text-muted-foreground sm:px-5">{t("runs.funded.boundNote", { count: publication.trades.length })}</p>
              <div className="divide-y border-t">{publication.trades.map((trade) => <Settlement key={trade.transaction_hash} trade={trade} />)}</div>
            </>
          )}
        </Card>
        {published && <InventoryCard positions={publication.positions} />}
      </div>
    </main>
  );
}
