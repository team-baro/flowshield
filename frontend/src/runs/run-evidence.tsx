"use client";

import { t } from "@/i18n";
import { BlockLink, LiveMarket } from "./live-market";
import { useEffect, useState } from "react";
import { ArrowUpRight, ChevronDown } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { fetchJson, numberLabel, timeLabel } from "@/types";
import { label, runApi, type Run, type RunEvent, type TradePlan } from "./types";

export type Section = "overview" | "strategies" | "ledger";

function SourceRecord({ title, value }: { title: string; value: unknown }) {
  if (value == null) return null;
  return (
    <details className="fs-disclosure group min-w-0 rounded-md border px-3 text-sm">
      <summary className="flex cursor-pointer list-none items-center justify-between gap-3 py-2.5 font-medium">
        {title}
        <ChevronDown className="size-4 transition-transform group-open:rotate-180" />
      </summary>
      <pre tabIndex={0} className="mb-3 max-h-72 overflow-auto rounded bg-muted p-3 font-mono text-xs leading-5">
        {JSON.stringify(value, null, 2)}
      </pre>
    </details>
  );
}

function Facts({ values }: { values: [string, string][] }) {
  return (
    <dl className="grid grid-cols-2 gap-x-5 gap-y-4">
      {values.map(([title, value]) => (
        <div key={title} className="min-w-0">
          <dt className="text-xs text-muted-foreground">{title}</dt>
          <dd className="mt-1 break-words text-sm font-medium tabular-nums">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function PlanDetails({ id, run }: { id: string; run: Run }) {
  const [record, setRecord] = useState<{ plan: TradePlan; events: RunEvent[] } | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const current = run.plans.find((plan) => plan.id === id);
  useEffect(() => {
    const request = new AbortController();
    setError("");
    setRecord(null);
    fetchJson<{ plan: TradePlan; events: RunEvent[] }>(runApi(run.id) + "/plans/" + encodeURIComponent(id), {
      signal: request.signal,
    })
      .then((value) => {
        if (!request.signal.aborted) setRecord(value);
      })
      .catch((cause) => {
        if (!request.signal.aborted) setError(cause instanceof Error ? cause.message : t("runs.plan.unavailable"));
      });
    return () => request.abort();
  }, [run.id, id, attempt, current?.state, current?.residual]);
  if (!record)
    return (
      <>
        <DialogHeader>
          <DialogTitle>{t("runs.plan.title")}</DialogTitle>
          <DialogDescription className="break-all">{id}</DialogDescription>
        </DialogHeader>
        {error ? (
          <div role="alert" className="grid gap-2">
            <p>{error}</p>
            <Button size="sm" variant="outline" onClick={() => setAttempt((x) => x + 1)}>
              {t("runs.retry")}
            </Button>
          </div>
        ) : (
          <p role="status">{t("runs.plan.loadingEvidence")}</p>
        )}
      </>
    );
  const { plan, events } = record;
  const unhedged: [string, string][] = [];
  if (plan.dex_success_ms !== undefined && !plan.unknown_leg) {
    const completed = plan.state === "COMPLETED";
    const last = completed ? events.find((event) => event.kind === "COMPLETED")?.at_ms : run.market[plan.asset]?.recorded_ms;
    if (last !== undefined && last >= plan.dex_success_ms && (completed || Number(plan.residual) > 0)) {
      unhedged.push([
        completed ? t("runs.plan.unhedgedDuration") : t("runs.plan.unhedgedObserved"),
        t("runs.format.seconds", { value: ((last - plan.dex_success_ms) / 1000).toFixed(3) }),
      ]);
    }
  }
  return (
    <>
      <DialogHeader>
        <DialogTitle>{t("runs.plan.assetTitle", { asset: plan.asset })}</DialogTitle>
        <DialogDescription className="break-all">{plan.id}</DialogDescription>
      </DialogHeader>
      <div className="flex flex-wrap gap-2">
        <Badge variant="outline">{label(run.source)}</Badge>
        <Badge variant="secondary">{label(plan.state)}</Badge>
      </div>
      <Facts
        values={[
          [t("runs.strategy.label"), label(plan.policy)],
          [t("runs.plan.eligible"), plan.eligible?.join(", ") || t("runs.plan.none")],
          [t("runs.plan.chosen"), plan.selection?.id || t("runs.plan.unknown")],
          [t("runs.plan.selector"), plan.selection?.model || t("runs.plan.deterministic")],
          [t("runs.plan.latency"), t("runs.format.milliseconds", { value: numberLabel(plan.selection?.latency_ms) })],
          [t("runs.plan.direction"), label(plan.direction)],
          [t("runs.plan.quantity"), t("runs.format.quantity", { quantity: numberLabel(plan.quantity, 8), asset: plan.asset })],
          [
            t("runs.plan.residual"),
            plan.unknown_leg === "DEX" ? t("runs.plan.unknown") : t("runs.format.quantity", { quantity: numberLabel(plan.residual, 8), asset: plan.asset }),
          ],
          [t("runs.plan.expectedNet"), t("runs.format.usdt", { value: numberLabel(plan.expected_profit, 6, true) })],
          [
            t("runs.plan.settledPaperPnl"),
            plan.settled_pnl == null ? t("runs.plan.unsettled") : t("runs.format.usdt", { value: numberLabel(plan.settled_pnl, 6, true) }),
          ],
          [t("runs.plan.gas"), t("runs.format.usdt", { value: numberLabel(plan.gas, 6) })],
          [t("runs.plan.reserve"), t("runs.format.usdt", { value: numberLabel(plan.reserve, 6) })],
          [t("runs.plan.quoteFee"), t("runs.format.usdt", { value: numberLabel(plan.fee_quote, 8) })],
          [t("runs.plan.baseFee"), t("runs.format.quantity", { quantity: numberLabel(plan.fee_base, 8), asset: plan.asset })],
          [t("runs.plan.settingsVersion"), String(plan.version)],
          [t("runs.plan.hedgeDelay"), t("runs.format.seconds", { value: plan.delay_seconds })],
          ...unhedged,
          [t("runs.plan.dexCash"), t("runs.format.usdt", { value: numberLabel(plan.dex_cash_delta, 6, true) })],
          [t("runs.plan.cexCash"), t("runs.format.usdt", { value: numberLabel(plan.cex_cash_delta, 6, true) })],
          [t("runs.plan.recheckedNet"), t("runs.format.usdt", { value: numberLabel(plan.rechecked_profit, 6, true) })],
        ]}
      />
      <SourceRecord title={t("runs.plan.candidates")} value={plan.selection} />
      <SourceRecord title={t("runs.plan.signal")} value={plan.observed} />
      <SourceRecord title={t("runs.plan.recheck")} value={plan.recheck} />
      {!!plan.fills?.length && <SourceRecord title={t("runs.plan.fills")} value={plan.fills} />}
      <div>
        <h3 className="mb-2 text-sm font-semibold">{t("runs.plan.timeline")}</h3>
        {events.length ? (
          <ol className="divide-y">
            {events.map((e) => (
              <li key={e.id} className="py-2">
                <p className="flex flex-wrap items-baseline justify-between gap-2 text-sm font-medium">
                  {label(e.kind)}{" "}
                  <time className="text-xs font-normal text-muted-foreground">{t("runs.format.kstTime", { time: timeLabel(e.at_ms) })}</time>
                </p>
                <p className="mb-2 text-xs text-muted-foreground">{label(e.reason)}</p>
                <SourceRecord title={t("runs.event.evidenceFor", { id: e.id })} value={e.details} />
              </li>
            ))}
          </ol>
        ) : (
          <p className="text-sm text-muted-foreground">{t("runs.plan.noEvents")}</p>
        )}
      </div>
    </>
  );
}

function Choice({
  name,
  allLabel,
  showAssetSymbol = false,
  values,
  value,
  change,
}: {
  name: string;
  allLabel: string;
  showAssetSymbol?: boolean;
  values: string[];
  value: string;
  change: (value: string) => void;
}) {
  return (
    <Select value={value} onValueChange={change}>
      <SelectTrigger aria-label={name} size="sm">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value="all">{allLabel}</SelectItem>
        {values.map((item) => (
          <SelectItem key={item} value={item}>
            {showAssetSymbol ? item : label(item)}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

export function RunEvidence({
  run,
  section,
  initialEvent,
  initialPlan,
}: {
  run: Run;
  section: Section;
  initialEvent?: number;
  initialPlan?: string;
}) {
  const [asset, setAsset] = useState("all");
  const [policy, setPolicy] = useState("all");
  const [delay, setDelay] = useState("0");
  const [detail, setDetail] = useState<string | RunEvent | null>(
    () => initialPlan ?? run.events.find((e) => e.id === initialEvent) ?? null,
  );
  const [ledgerTab, setLedgerTab] = useState<"plans" | "events">(initialEvent ? "events" : "plans");
  const assets = Array.from(new Set(run.accounts.map((a) => a.asset)));
  const policies = Array.from(new Set(run.accounts.map((a) => a.policy)));
  const accountMatch = (item: { asset: string; policy: string; delay_seconds: number }) =>
    (asset === "all" || item.asset === asset) &&
    (policy === "all" || item.policy === policy) &&
    String(item.delay_seconds) === delay;
  const accounts = run.accounts.filter(accountMatch);
  const plans = run.plans.filter(accountMatch);
  const events = run.events.filter((e) => asset === "all" || asset === e.asset);
  const filters = (
    <div className="flex flex-wrap gap-2">
      <Choice name={t("runs.filters.assets")} allLabel={t("runs.filters.allAssets")} showAssetSymbol values={assets} value={asset} change={setAsset} />
      <Choice name={t("runs.filters.strategies")} allLabel={t("runs.filters.allStrategies")} values={policies} value={policy} change={setPolicy} />
      <Select value={delay} onValueChange={setDelay}>
        <SelectTrigger size="sm" aria-label={t("runs.plan.hedgeDelay")}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {[0, 2, 5].map((d) => (
            <SelectItem key={d} value={String(d)}>
              {t("runs.filters.delay", { seconds: d })}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );

  return (
    <div className="fs-enter grid min-w-0 gap-5">
      {section === "overview" && (
        <>
          <Card className="min-w-0 gap-3 p-4 shadow-none sm:p-5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="font-semibold">{t("runs.market.observations")}</h2>
              <Badge variant="outline">{label(run.source)}</Badge>
            </div>
            {assets.map((symbol) => {
              const frame = run.market[symbol];
              const quote = frame?.quotes?.find((q) => Number(q.notional) === 50) ?? frame?.quotes?.[0];
              return (
                <div key={symbol} className="grid gap-4 border-t pt-4 sm:grid-cols-[5rem_1fr]">
                  <div className="font-semibold">
                    {symbol}
                    <p className="text-xs font-normal text-muted-foreground">{t("runs.market.quoteAsset")}</p>
                  </div>
                  <div className="min-w-0 space-y-3">
                    {frame ? (
                      <div className="grid gap-3">
                        <Facts
                          values={[
                            [t("runs.market.hashKeyBlock"), numberLabel(frame.block, 0)],
                            [t("runs.market.bookTimeKst"), timeLabel(frame.book_ms ?? null)],
                            [t("runs.market.dexBuy"), quote ? t("runs.format.usdt", { value: numberLabel(quote.dex_buy, 6) }) : "—"],
                            [t("runs.market.globalSell"), quote ? t("runs.format.usdt", { value: numberLabel(quote.cex_sell, 6) }) : "—"],
                          ]}
                        />
                        <p className="text-xs text-muted-foreground">
                          {frame.error
                            ? label(frame.error)
                            : quote
                              ? t("runs.market.totalFor", { quantity: numberLabel(quote.quantity, 8), asset: symbol })
                              : t("runs.market.awaitingQuotes")}
                        </p>
                        {["recorded", "live"].includes(run.source) && <BlockLink hash={frame.block_hash} />}
                        <SourceRecord title={t("runs.market.record")} value={frame} />
                      </div>
                    ) : (
                      <p className="text-sm text-muted-foreground">{t("runs.market.awaitingObservation")}</p>
                    )}
                    {(symbol === "ETH" || symbol === "BTC") && <LiveMarket asset={symbol} />}
                  </div>
                </div>
              );
            })}
          </Card>
          <Card className="gap-4 p-4 shadow-none sm:p-5">
            <h2 className="font-semibold">
              {t("runs.risk.settings")} <span className="ml-2 text-xs font-normal text-muted-foreground">{t("runs.risk.version", { version: run.version })}</span>
            </h2>
            <Facts
              values={[
                [t("runs.risk.assets"), run.settings.assets.join(", ") || t("runs.risk.paused")],
                [t("runs.risk.maxSize"), t("runs.format.usdt", { value: run.settings.max_notional })],
                [t("runs.risk.cooldown"), t("runs.format.seconds", { value: run.settings.cooldown_seconds })],
                [t("runs.risk.lossBudget"), t("runs.format.usdt", { value: run.settings.max_loss })],
              ]}
            />
          </Card>
        </>
      )}
      {section === "strategies" && (
        <>
          {filters}
          <Card className="min-w-0 gap-3 p-4 shadow-none sm:p-5">
            <h2 className="font-semibold">{t("runs.strategy.accounts")}</h2>
            <Table scrollLabel={t("runs.strategy.comparison")}>
              <TableHeader>
                <TableRow>
                  {[
                    t("runs.strategy.assetStrategy"),
                    t("runs.strategy.settledPnl"),
                    t("runs.strategy.openPnl"),
                    t("runs.strategy.completed"),
                    t("runs.strategy.exposure"),
                    t("runs.strategy.status"),
                  ].map((heading) => (
                    <TableHead key={heading}>{heading}</TableHead>
                  ))}
                </TableRow>
              </TableHeader>
              <TableBody>
                {accounts.map((a) => (
                  <TableRow key={a.id}>
                    <TableCell>
                      <strong>{a.asset}</strong>
                      <div className="text-xs text-muted-foreground">{label(a.policy)}</div>
                    </TableCell>
                    <TableCell className="font-mono">{numberLabel(a.settled_pnl, 6, true)}</TableCell>
                    <TableCell className="font-mono">
                      {a.open_mark_pnl == null ? t("runs.status.unavailable") : numberLabel(a.open_mark_pnl, 6, true)}
                    </TableCell>
                    <TableCell>{a.completed}</TableCell>
                    <TableCell>
                      {t("runs.format.quantity", { quantity: numberLabel(a.peak_exposure, 8), asset: a.asset })}
                    </TableCell>
                    <TableCell>{a.paused ? t("runs.status.paused") : a.open_plan ? t("runs.status.progress") : t("runs.status.watching")}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            {!accounts.length && <p className="text-sm text-muted-foreground">{t("runs.strategy.noAccounts")}</p>}
          </Card>
          {accounts
            .filter((a) => a.balances)
            .map((a) => (
              <Card key={a.id} className="gap-3 p-4 shadow-none">
                <h3 className="text-sm font-semibold">
                  {t("runs.strategy.assetPolicy", { asset: a.asset, policy: label(a.policy) })}
                </h3>
                <Facts
                  values={[
                    [t("runs.strategy.dexInventory"), t("runs.format.quantity", { quantity: numberLabel(a.balances?.dex_base, 8), asset: a.asset })],
                    [t("runs.strategy.dexCash"), t("runs.format.usdt", { value: numberLabel(a.balances?.dex_quote, 6) })],
                    [t("runs.strategy.cexInventory"), t("runs.format.quantity", { quantity: numberLabel(a.balances?.cex_base, 8), asset: a.asset })],
                    [t("runs.strategy.cexCash"), t("runs.format.usdt", { value: numberLabel(a.balances?.cex_quote, 6) })],
                  ]}
                />
              </Card>
            ))}
        </>
      )}
      {section === "ledger" && (
        <>
          <div className="flex gap-1">
            <Button
              size="sm"
              variant={ledgerTab === "plans" ? "secondary" : "ghost"}
              onClick={() => setLedgerTab("plans")}
            >
              {t("runs.ledger.plans")}
            </Button>
            <Button
              size="sm"
              variant={ledgerTab === "events" ? "secondary" : "ghost"}
              onClick={() => setLedgerTab("events")}
            >
              {t("runs.ledger.recentEvents")}
            </Button>
          </div>
          {ledgerTab === "plans" ? (
            <>
              {filters}
              <Card className="min-w-0 gap-3 p-4 shadow-none sm:p-5">
                <h2 className="font-semibold">{t("runs.ledger.plans")}</h2>
                <Table scrollLabel={t("runs.ledger.plans")}>
                  <TableHeader>
                    <TableRow>
                      {[t("runs.ledger.plan"), t("runs.strategy.label"), t("runs.ledger.state"), t("runs.ledger.expectedNet"), t("runs.strategy.settledPnl")].map((heading) => (
                        <TableHead key={heading}>{heading}</TableHead>
                      ))}
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {plans.map((p) => (
                      <TableRow key={p.id}>
                        <TableCell>
                          <Button variant="link" size="sm" className="px-0" onClick={() => setDetail(p.id)}>
                            {t("runs.plan.shortId", { asset: p.asset, id: p.id.slice(0, 7) })} <ArrowUpRight />
                          </Button>
                        </TableCell>
                        <TableCell>{label(p.policy)}</TableCell>
                        <TableCell>{label(p.state)}</TableCell>
                        <TableCell>{numberLabel(p.expected_profit, 6, true)}</TableCell>
                        <TableCell>
                          {p.settled_pnl == null ? t("runs.plan.unsettled") : numberLabel(p.settled_pnl, 6, true)}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
                {!plans.length && (
                  <p className="text-sm text-muted-foreground">
                    {t("runs.ledger.noPlans")}
                  </p>
                )}
              </Card>
            </>
          ) : (
            <>
              <Choice name={t("runs.filters.assets")} allLabel={t("runs.filters.allAssets")} showAssetSymbol values={assets} value={asset} change={setAsset} />
              <Card className="min-w-0 gap-3 p-4 shadow-none sm:p-5">
                <h2 className="font-semibold">{t("runs.ledger.recentEvents")}</h2>
                {initialEvent && !run.events.some((event) => event.id === initialEvent) && (
                  <p className="text-sm text-muted-foreground">
                    {t("runs.event.olderThan", { id: initialEvent })}
                  </p>
                )}
                <Table scrollLabel={t("runs.ledger.events")}>
                  <TableHeader>
                    <TableRow>
                      {[t("runs.ledger.event"), t("runs.ledger.time"), t("runs.ledger.asset"), t("runs.ledger.decision"), t("runs.ledger.reason")].map((heading) => (
                        <TableHead key={heading}>{heading}</TableHead>
                      ))}
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {events.map((e) => (
                      <TableRow key={e.id}>
                        <TableCell>
                          <Button variant="link" size="sm" className="px-0" onClick={() => setDetail(e)}>
                            {t("runs.event.number", { id: e.id })}
                            <ArrowUpRight />
                          </Button>
                        </TableCell>
                        <TableCell>{timeLabel(e.at_ms)}</TableCell>
                        <TableCell>{e.asset}</TableCell>
                        <TableCell>{label(e.kind)}</TableCell>
                        <TableCell>{label(e.reason ?? "")}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
                {!events.length && <p className="text-sm text-muted-foreground">{t("runs.ledger.waiting")}</p>}
              </Card>
            </>
          )}
        </>
      )}
      <Dialog
        open={Boolean(detail)}
        onOpenChange={(open) => {
          if (!open) setDetail(null);
        }}
      >
        <DialogContent className="max-h-[85dvh] overflow-y-auto">
          {detail &&
            (typeof detail === "string" ? (
              <PlanDetails key={detail} run={run} id={detail} />
            ) : (
              <>
                <DialogHeader>
                  <DialogTitle>
                    {t("runs.event.title", { kind: label(detail.kind), asset: detail.asset })}
                  </DialogTitle>
                  <DialogDescription>
                    {t("runs.event.timestamp", { id: detail.id, time: timeLabel(detail.at_ms) })}
                  </DialogDescription>
                </DialogHeader>
                <p className="text-sm">{label(detail.reason ?? "")}</p>
                <SourceRecord title={t("runs.event.evidence")} value={detail.details} />
                {detail.plan_id && (
                  <Button size="sm" variant="outline" onClick={() => setDetail(detail.plan_id)}>
                    {t("runs.plan.open")} <ArrowUpRight />
                  </Button>
                )}
              </>
            ))}
        </DialogContent>
      </Dialog>
    </div>
  );
}
