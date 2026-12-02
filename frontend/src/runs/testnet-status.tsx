"use client";

import { ArrowUpRight, RefreshCw } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { locale, t } from "@/i18n";
import { usePublicSnapshot } from "./use-public-snapshot";
import roundTrips from "../../public/evidence/testnet-dex-roundtrips.json";
import { standaloneSwap } from "./testnet-swap-proof";

interface TestQuote {
  asset: "ETH" | "BTC";
  pool: string;
  quote_input: "25";
  base_output: string;
}

interface DexSettlement {
  transaction_hash: string;
  execution_id: string;
  asset: "ETH" | "BTC";
  direction: "DEX_BUY" | "DEX_SELL";
  contract: string;
  block_number: number;
  block_hash: string;
  quantity: string;
}

interface SimFill {
  execution_id: string;
  venue: "HashKey Global SIM";
  fill_count: number;
  residual_base: string;
  settled_ms: number;
}

interface TestnetObservation {
  mode: "TESTNET";
  chain_id: 133;
  observed_ms: number;
  block_number: number;
  block_hash: string;
  quotes: TestQuote[];
  dex_tx: DexSettlement | null;
  cex_fill: SimFill | null;
}

const explorer = "https://testnet-explorer.hskchain.net";
const deployments = {
  ETH: "0x9599131b8d4d97906f3144777d3f92340b2b8ee351e59b750d608eddadb09719",
  BTC: "0xc6c89bf0fb56581612f0910a653dc8e5186d0b89e547ce7e2f327d7098d992d4",
} as const;
const utc = new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeStyle: "medium", timeZone: "UTC" });

function validQuote(value: unknown): value is TestQuote {
  if (!value || typeof value !== "object") return false;
  const quote = value as Partial<TestQuote>;
  return (quote.asset === "ETH" || quote.asset === "BTC") && quote.quote_input === "25" &&
    address(quote.pool) && amount(quote.base_output) && Number(quote.base_output) > 0;
}

const hash = (value: unknown): value is string => typeof value === "string" && /^0x[0-9a-f]{64}$/i.test(value);
const address = (value: unknown): value is string => typeof value === "string" && /^0x[0-9a-f]{40}$/i.test(value);
const positiveInteger = (value: unknown): value is number => typeof value === "number" && Number.isSafeInteger(value) && value > 0;
const validTime = (value: unknown): value is number => positiveInteger(value) && value < 253402300800000;
const amount = (value: unknown): value is string => typeof value === "string" && value.length <= 96 && /^(?:0|[1-9]\d*)(?:\.\d+)?$/.test(value);

function validSettlement(receipt: unknown, fill: unknown) {
  if (receipt === null && fill === null) return true;
  if (!receipt || typeof receipt !== "object" || !fill || typeof fill !== "object") return false;
  const dex = receipt as Partial<DexSettlement>;
  const sim = fill as Partial<SimFill>;
  return hash(dex.transaction_hash) && hash(dex.execution_id) && hash(dex.block_hash) && address(dex.contract) &&
    (dex.asset === "ETH" || dex.asset === "BTC") && (dex.direction === "DEX_BUY" || dex.direction === "DEX_SELL") &&
    positiveInteger(dex.block_number) && amount(dex.quantity) && Number(dex.quantity) > 0 &&
    sim.execution_id === dex.execution_id && sim.venue === "HashKey Global SIM" && positiveInteger(sim.fill_count) &&
    typeof sim.residual_base === "string" && /^-?0(?:\.0+)?$/.test(sim.residual_base) && validTime(sim.settled_ms);
}

function validObservation(value: unknown): value is TestnetObservation {
  if (!value || typeof value !== "object") return false;
  const observation = value as Partial<TestnetObservation>;
  return observation.mode === "TESTNET" && observation.chain_id === 133 &&
    validTime(observation.observed_ms) && positiveInteger(observation.block_number) && hash(observation.block_hash) &&
    Array.isArray(observation.quotes) && observation.quotes.length === 2 &&
    observation.quotes.every(validQuote) && new Set(observation.quotes.map((quote) => quote.asset)).size === 2 &&
    validSettlement(observation.dex_tx, observation.cex_fill);
}

function StandaloneSwap() {
  const receipt = standaloneSwap;
  return (
    <Card className="gap-0 py-0 shadow-none">
      <header className="flex flex-wrap items-start justify-between gap-3 border-b px-4 py-3 sm:px-5">
        <div>
          <h2 className="text-sm font-semibold">{t("runs.testnet.standalone")}</h2>
          <p className="mt-1 text-xs leading-relaxed text-muted-foreground">{t("runs.testnet.standaloneDescription")}</p>
        </div>
        <a className="inline-flex items-center gap-1 rounded-sm text-xs underline underline-offset-4"
          href={explorer + "/tx/" + receipt.transaction} target="_blank" rel="noopener noreferrer">
          {t("runs.testnet.standaloneReceipt")}<ArrowUpRight className="size-3" aria-hidden="true" />
        </a>
      </header>
      <dl className="grid gap-3 px-4 py-4 sm:grid-cols-3 sm:px-5">
        <div className="min-w-0">
          <dt className="text-xs text-muted-foreground">{t("runs.testnet.standaloneSpent")}</dt>
          <dd className="mt-1 wrap-anywhere text-sm font-medium tabular-nums">{receipt.whskSpent}</dd>
        </div>
        <div className="min-w-0">
          <dt className="text-xs text-muted-foreground">{t("runs.testnet.standaloneReceived")}</dt>
          <dd className="mt-1 wrap-anywhere text-sm font-medium tabular-nums">{receipt.usdtReceived}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted-foreground">{t("runs.market.hashKeyBlock")}</dt>
          <dd className="mt-1">
            <a className="inline-flex items-center gap-1 rounded-sm text-sm underline underline-offset-4"
              href={explorer + "/block/" + receipt.blockHash} target="_blank" rel="noopener noreferrer">
              {receipt.block}<ArrowUpRight className="size-3" aria-hidden="true" />
            </a>
          </dd>
        </div>
      </dl>
    </Card>
  );
}

export function TestnetStatus() {
  const { data, loading, refresh, error } = usePublicSnapshot("/api/v3/testnet/status", validObservation);
  return (
    <main className="min-h-0 min-w-0 flex-1 overflow-y-auto">
      <div className="fs-enter mx-auto grid w-full max-w-5xl gap-6 px-4 py-6 sm:px-8 sm:py-9">
        <header className="grid justify-items-start gap-2">
          <Badge variant="outline">{t("runs.testnet.chain")}</Badge>
          <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">{t("runs.testnet.title")}</h1>
          <p className="max-w-prose text-sm leading-relaxed text-muted-foreground">{t("runs.testnet.intro")}</p>
        </header>
        <Card className="gap-0 overflow-hidden py-0 shadow-none">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b px-4 py-3 sm:px-5">
            <h2 className="text-sm font-semibold">{t("runs.testnet.quotes")}</h2>
            <Button variant="outline" size="sm" disabled={loading} onClick={refresh}>
              <RefreshCw aria-hidden="true" className={loading ? "motion-safe:animate-spin" : ""} />{t("runs.funded.refresh")}
            </Button>
          </div>
          {error && <p role="alert" className="px-4 py-3 text-sm sm:px-5">{t(data ? "runs.testnet.stale" : "runs.testnet.error")}</p>}
          {!data && !error && <p role="status" className="p-5 text-sm text-muted-foreground">{t("runs.testnet.loading")}</p>}
          {data && (
            <>
              <div className="grid divide-y sm:grid-cols-2 sm:divide-x sm:divide-y-0">
                {data.quotes.map((quote) => {
                  const pair = t(quote.asset === "ETH" ? "runs.testnet.pairEth" : "runs.testnet.pairBtc");
                  return (
                    <section key={quote.asset} className="grid min-w-0 gap-3 px-4 py-4 sm:px-5">
                      <h3 className="font-semibold tracking-tight">{pair}</h3>
                      <dl className="grid grid-cols-[minmax(5rem,1fr)_minmax(0,2fr)] gap-x-3 gap-y-3">
                        <div>
                          <dt className="text-xs text-muted-foreground">{t("runs.testnet.input")}</dt>
                          <dd className="mt-0.5 break-words text-sm font-medium tabular-nums">{t("runs.testnet.tusdt", { amount: quote.quote_input })}</dd>
                        </div>
                        <div>
                          <dt className="text-xs text-muted-foreground">{t("runs.testnet.output")}</dt>
                          <dd className="mt-0.5 wrap-anywhere text-sm font-medium tabular-nums">{t(quote.asset === "ETH" ? "runs.testnet.teth" : "runs.testnet.tbtc", { amount: quote.base_output })}</dd>
                        </div>
                        <div className="col-span-full min-w-0">
                          <dt className="text-xs text-muted-foreground">{t("runs.testnet.pool")}</dt>
                          <dd className="mt-1">
                            <a href={explorer + "/address/" + quote.pool} target="_blank" rel="noopener noreferrer" aria-label={t("runs.testnet.poolLink", { pair })}
                              className="inline-flex max-w-full items-center gap-1 rounded-sm text-xs underline underline-offset-4">
                              <span className="break-all font-mono">{quote.pool}</span><ArrowUpRight className="size-3 shrink-0" aria-hidden="true" />
                            </a>
                          </dd>
                        </div>
                      </dl>
                      <a className="inline-flex w-fit items-center gap-1 text-xs underline underline-offset-4" href={explorer + "/tx/" + deployments[quote.asset]} target="_blank" rel="noopener noreferrer">
                        {t("runs.testnet.deploymentReceipt")}<ArrowUpRight className="size-3" aria-hidden="true" />
                      </a>
                    </section>
                  );
                })}
              </div>
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t px-4 py-3 text-xs text-muted-foreground sm:px-5">
                <time dateTime={new Date(data.observed_ms).toISOString()}>{t("runs.testnet.observed", { date: utc.format(data.observed_ms) })}</time>
                <a className="inline-flex items-center gap-1 underline underline-offset-4" href={explorer + "/block/" + data.block_hash} target="_blank" rel="noopener noreferrer">
                  {t("runs.testnet.block", { number: data.block_number })}<ArrowUpRight className="size-3" aria-hidden="true" />
                </a>
              </div>
            </>
          )}
        </Card>
        <Card className="gap-0 py-0 shadow-none">
          <header className="grid gap-1 border-b px-4 py-3 sm:px-5">
            <h2 className="text-sm font-semibold">{t("runs.testnet.roundTrips")}</h2>
            <p className="text-xs leading-relaxed text-muted-foreground">{t("runs.testnet.roundTripSetup")}</p>
          </header>
          <ul className="divide-y">
            {Object.entries(roundTrips.pairs).map(([asset, fill]) => (
              <li key={asset} className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 sm:px-5">
                <span className="text-sm">{t("runs.testnet.roundTripAmounts", {
                  asset, input: Number(fill.input_raw) / 10 ** roundTrips.quote_decimals,
                  output: Number(fill.output_raw) / 10 ** roundTrips.quote_decimals,
                })}</span>
                <a href={explorer + "/tx/" + fill.transaction_hash} target="_blank" rel="noopener noreferrer"
                  className="inline-flex items-center gap-1 text-xs underline underline-offset-4">
                  {t("runs.testnet.roundTripReceipt", { asset })}<ArrowUpRight className="size-3" aria-hidden="true" />
                </a>
              </li>
            ))}
          </ul>
        </Card>
        <StandaloneSwap />
        {data && (
          <Card className="gap-0 py-0 shadow-none">
            <h2 className="border-b px-4 py-3 text-sm font-semibold sm:px-5">{t("runs.testnet.execution")}</h2>
            <dl className="divide-y">
              <div className="flex flex-wrap items-start justify-between gap-2 px-4 py-3 sm:px-5">
                <dt className="text-sm">{t("runs.testnet.dex")}</dt>
                <dd className="grid min-w-0 justify-items-end gap-1 text-right text-sm">
                  {data.dex_tx ? (
                    <>
                      <a className="inline-flex items-center gap-1 underline underline-offset-4" href={explorer + "/tx/" + data.dex_tx.transaction_hash} target="_blank" rel="noopener noreferrer">
                        {t("runs.testnet.swapReceipt")}<ArrowUpRight className="size-3" aria-hidden="true" />
                      </a>
                      <span className="text-xs text-muted-foreground">
                        {t(data.dex_tx.direction === "DEX_BUY" ? "runs.testnet.bought" : "runs.testnet.sold", {
                          quantity: t(data.dex_tx.asset === "ETH" ? "runs.testnet.teth" : "runs.testnet.tbtc", { amount: data.dex_tx.quantity }),
                          block: data.dex_tx.block_number,
                        })}
                      </span>
                    </>
                  ) : <Badge variant="outline">{t("runs.testnet.dexPending")}</Badge>}
                </dd>
              </div>
              <div className="flex flex-wrap items-start justify-between gap-2 px-4 py-3 sm:px-5">
                <dt className="text-sm">{t("runs.testnet.cex")}</dt>
                <dd className="grid min-w-0 justify-items-end gap-1 text-right text-sm">
                  {data.cex_fill && data.dex_tx ? (
                    <>
                      <span>{t("runs.testnet.simFills", { count: data.cex_fill.fill_count })}</span>
                      <span className="text-xs text-muted-foreground">{t("runs.testnet.residual", { amount: data.cex_fill.residual_base, asset: data.dex_tx.asset })}</span>
                      <time className="text-xs text-muted-foreground" dateTime={new Date(data.cex_fill.settled_ms).toISOString()}>
                        {t("runs.testnet.settled", { date: utc.format(data.cex_fill.settled_ms) })}
                      </time>
                    </>
                  ) : <Badge variant="outline">{t("runs.testnet.cexPending")}</Badge>}
                </dd>
              </div>
            </dl>
          </Card>
        )}
      </div>
    </main>
  );
}
