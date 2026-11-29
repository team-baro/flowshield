"use client";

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
  useEffect(() => {
    const request = new AbortController();
    setError("");
    fetchJson<{ plan: TradePlan; events: RunEvent[] }>(runApi(run.id) + "/plans/" + encodeURIComponent(id), {
      signal: request.signal,
    })
      .then((value) => {
        if (!request.signal.aborted) setRecord(value);
      })
      .catch((cause) => {
        if (!request.signal.aborted) setError(cause instanceof Error ? cause.message : "Trade plan unavailable.");
      });
    return () => request.abort();
  }, [run.id, id, attempt]);
  if (!record)
    return (
      <>
        <DialogHeader>
          <DialogTitle>Trade plan</DialogTitle>
          <DialogDescription className="break-all">{id}</DialogDescription>
        </DialogHeader>
        {error ? (
          <div role="alert" className="grid gap-2">
            <p>{error}</p>
            <Button size="sm" variant="outline" onClick={() => setAttempt((x) => x + 1)}>
              Retry
            </Button>
          </div>
        ) : (
          <p role="status">Loading trade evidence…</p>
        )}
      </>
    );
  const { plan, events } = record;
  return (
    <>
      <DialogHeader>
        <DialogTitle>{plan.asset} trade plan</DialogTitle>
        <DialogDescription className="break-all">{plan.id}</DialogDescription>
      </DialogHeader>
      <div className="flex flex-wrap gap-2">
        <Badge variant="outline">{label(run.source)}</Badge>
        <Badge variant="secondary">{label(plan.state)}</Badge>
      </div>
      <Facts
        values={[
          ["Strategy", label(plan.policy)],
          ["Eligible candidates", plan.eligible?.join(", ") || "None"],
          ["Chosen candidate", plan.selection?.id || "Unknown"],
          ["Selector", plan.selection?.model || "Deterministic policy"],
          ["Selection latency", numberLabel(plan.selection?.latency_ms) + " ms"],
          ["Direction", label(plan.direction)],
          ["Quantity", numberLabel(plan.quantity, 8) + " " + plan.asset],
          [
            "Residual exposure",
            plan.unknown_leg === "DEX" ? "Unknown" : numberLabel(plan.residual, 8) + " " + plan.asset,
          ],
          ["Expected net", numberLabel(plan.expected_profit, 6, true) + " USDT"],
          [
            "Settled paper P&L",
            plan.settled_pnl == null ? "Unsettled" : numberLabel(plan.settled_pnl, 6, true) + " USDT",
          ],
          ["Simulated gas", numberLabel(plan.gas, 6) + " USDT"],
          ["Modeled reserve", numberLabel(plan.reserve, 6) + " USDT"],
          ["CEX fee (quote)", numberLabel(plan.fee_quote, 8) + " USDT"],
          ["CEX fee (base)", numberLabel(plan.fee_base, 8) + " " + plan.asset],
          ["Settings version", String(plan.version)],
          ["Hedge delay", plan.delay_seconds + " s"],
          ["DEX cash change", numberLabel(plan.dex_cash_delta, 6, true) + " USDT"],
          ["CEX cash change", numberLabel(plan.cex_cash_delta, 6, true) + " USDT"],
          ["Rechecked expected net", numberLabel(plan.rechecked_profit, 6, true) + " USDT"],
        ]}
      />
      <SourceRecord title="Candidate selection" value={plan.selection} />
      <SourceRecord title="Signal observation" value={plan.observed} />
      <SourceRecord title="Fresh quote recheck" value={plan.recheck} />
      {!!plan.fills?.length && <SourceRecord title="Hedge fills" value={plan.fills} />}
      <div>
        <h3 className="mb-2 text-sm font-semibold">Plan timeline</h3>
        {events.length ? (
          <ol className="divide-y">
            {events.map((e) => (
              <li key={e.id} className="py-2">
                <p className="flex flex-wrap items-baseline justify-between gap-2 text-sm font-medium">
                  {label(e.kind)}{" "}
                  <time className="text-xs font-normal text-muted-foreground">{timeLabel(e.at_ms)} KST</time>
                </p>
                <p className="mb-2 text-xs text-muted-foreground">{label(e.reason)}</p>
                <SourceRecord title={"Evidence for event #" + e.id} value={e.details} />
              </li>
            ))}
          </ol>
        ) : (
          <p className="text-sm text-muted-foreground">No recorded events for this plan.</p>
        )}
      </div>
    </>
  );
}

function Choice({
  name,
  values,
  value,
  change,
}: {
  name: string;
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
        <SelectItem value="all">All {name.toLowerCase()}</SelectItem>
        {values.map((item) => (
          <SelectItem key={item} value={item}>
            {name === "Assets" ? item : label(item)}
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
}: {
  run: Run;
  section: Section;
  initialEvent?: number;
}) {
  const [asset, setAsset] = useState("all");
  const [policy, setPolicy] = useState("all");
  const [delay, setDelay] = useState("0");
  const [detail, setDetail] = useState<string | RunEvent | null>(
    () => run.events.find((e) => e.id === initialEvent) ?? null,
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
      <Choice name="Assets" values={assets} value={asset} change={setAsset} />
      <Choice name="Strategies" values={policies} value={policy} change={setPolicy} />
      <Select value={delay} onValueChange={setDelay}>
        <SelectTrigger size="sm" aria-label="Hedge delay">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {[0, 2, 5].map((d) => (
            <SelectItem key={d} value={String(d)}>
              {d} s hedge delay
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
              <h2 className="font-semibold">Market observations</h2>
              <Badge variant="outline">{label(run.source)}</Badge>
            </div>
            {assets.map((symbol) => {
              const frame = run.market[symbol];
              const quote = frame?.quotes?.find((q) => Number(q.notional) === 50) ?? frame?.quotes?.[0];
              return (
                <div key={symbol} className="grid gap-4 border-t pt-4 sm:grid-cols-[5rem_1fr]">
                  <div className="font-semibold">
                    {symbol}
                    <p className="text-xs font-normal text-muted-foreground">/ USDT</p>
                  </div>
                  {frame ? (
                    <div className="grid gap-3">
                      <Facts
                        values={[
                          ["HashKey block", numberLabel(frame.block, 0)],
                          ["Book time (KST)", timeLabel(frame.book_ms ?? null)],
                          ["HSKSwap buy", quote ? numberLabel(quote.dex_buy, 6) + " USDT" : "—"],
                          ["HashKey Global sell", quote ? numberLabel(quote.cex_sell, 6) + " USDT" : "—"],
                        ]}
                      />
                      <p className="text-xs text-muted-foreground">
                        {frame.error
                          ? label(frame.error)
                          : quote
                            ? "Total quotes for " + numberLabel(quote.quantity, 8) + " " + symbol
                            : "Awaiting validated quotes"}
                      </p>
                      {["recorded", "live"].includes(run.source) && frame.block_hash && /^0x[a-fA-F0-9]{64}$/.test(frame.block_hash) && (
                        <Button variant="link" size="sm" className="w-fit px-0" asChild>
                          <a href={"https://hsk.blockscout.com/block/" + frame.block_hash} target="_blank" rel="noreferrer">
                            View block on HashKey Chain <ArrowUpRight />
                          </a>
                        </Button>
                      )}
                      <SourceRecord title="Market record" value={frame} />
                    </div>
                  ) : (
                    <p className="text-sm text-muted-foreground">Awaiting the first market observation.</p>
                  )}
                </div>
              );
            })}
          </Card>
          <Card className="gap-4 p-4 shadow-none sm:p-5">
            <h2 className="font-semibold">
              Risk settings <span className="ml-2 text-xs font-normal text-muted-foreground">v{run.version}</span>
            </h2>
            <Facts
              values={[
                ["Target assets", run.settings.assets.join(", ") || "Entries paused"],
                ["Maximum size", run.settings.max_notional + " USDT"],
                ["Trade cooldown", run.settings.cooldown_seconds + " s"],
                ["Loss budget", run.settings.max_loss + " USDT"],
              ]}
            />
          </Card>
        </>
      )}
      {section === "strategies" && (
        <>
          {filters}
          <Card className="min-w-0 gap-3 p-4 shadow-none sm:p-5">
            <h2 className="font-semibold">Strategy accounts</h2>
            <Table scrollLabel="Strategy comparison">
              <TableHeader>
                <TableRow>
                  {[
                    "Asset / strategy",
                    "Settled P&L (USDT)",
                    "Open P&L (USDT)",
                    "Completed pairs",
                    "Peak exposure",
                    "Status",
                  ].map((t) => (
                    <TableHead key={t}>{t}</TableHead>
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
                      {a.open_mark_pnl == null ? "Unavailable" : numberLabel(a.open_mark_pnl, 6, true)}
                    </TableCell>
                    <TableCell>{a.completed}</TableCell>
                    <TableCell>
                      {numberLabel(a.peak_exposure, 8)} {a.asset}
                    </TableCell>
                    <TableCell>{a.paused ? "Paused" : a.open_plan ? "In progress" : "Watching"}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            {!accounts.length && <p className="text-sm text-muted-foreground">No matching accounts.</p>}
          </Card>
          {accounts
            .filter((a) => a.balances)
            .map((a) => (
              <Card key={a.id} className="gap-3 p-4 shadow-none">
                <h3 className="text-sm font-semibold">
                  {a.asset} / {label(a.policy)}
                </h3>
                <Facts
                  values={[
                    ["HSKSwap inventory", numberLabel(a.balances?.dex_base, 8) + " " + a.asset],
                    ["HSKSwap cash", numberLabel(a.balances?.dex_quote, 6) + " USDT"],
                    ["Global inventory", numberLabel(a.balances?.cex_base, 8) + " " + a.asset],
                    ["Global cash", numberLabel(a.balances?.cex_quote, 6) + " USDT"],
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
              Trade plans
            </Button>
            <Button
              size="sm"
              variant={ledgerTab === "events" ? "secondary" : "ghost"}
              onClick={() => setLedgerTab("events")}
            >
              Recent events
            </Button>
          </div>
          {ledgerTab === "plans" ? (
            <>
              {filters}
              <Card className="min-w-0 gap-3 p-4 shadow-none sm:p-5">
                <h2 className="font-semibold">Trade plans</h2>
                <Table scrollLabel="Trade plans">
                  <TableHeader>
                    <TableRow>
                      {["Plan", "Strategy", "State", "Expected net (USDT)", "Settled P&L (USDT)"].map((t) => (
                        <TableHead key={t}>{t}</TableHead>
                      ))}
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {plans.map((p) => (
                      <TableRow key={p.id}>
                        <TableCell>
                          <Button variant="link" size="sm" className="px-0" onClick={() => setDetail(p.id)}>
                            {p.asset} / {p.id.slice(0, 7)} <ArrowUpRight />
                          </Button>
                        </TableCell>
                        <TableCell>{label(p.policy)}</TableCell>
                        <TableCell>{label(p.state)}</TableCell>
                        <TableCell>{numberLabel(p.expected_profit, 6, true)}</TableCell>
                        <TableCell>
                          {p.settled_pnl == null ? "Unsettled" : numberLabel(p.settled_pnl, 6, true)}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
                {!plans.length && (
                  <p className="text-sm text-muted-foreground">
                    No matching trade plans. Open Recent events to inspect wait decisions.
                  </p>
                )}
              </Card>
            </>
          ) : (
            <>
              <Choice name="Assets" values={assets} value={asset} change={setAsset} />
              <Card className="min-w-0 gap-3 p-4 shadow-none sm:p-5">
                <h2 className="font-semibold">Recent events</h2>
                {initialEvent && !run.events.some((event) => event.id === initialEvent) && (
                  <p className="text-sm text-muted-foreground">
                    Event #{initialEvent} is older than the latest 120 events.
                  </p>
                )}
                <Table scrollLabel="Decision events">
                  <TableHeader>
                    <TableRow>
                      {["Event", "Time (KST)", "Asset", "Decision", "Reason"].map((t) => (
                        <TableHead key={t}>{t}</TableHead>
                      ))}
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {events.map((e) => (
                      <TableRow key={e.id}>
                        <TableCell>
                          <Button variant="link" size="sm" className="px-0" onClick={() => setDetail(e)}>
                            #{e.id}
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
                {!events.length && <p className="text-sm text-muted-foreground">Waiting for journal events.</p>}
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
                    {label(detail.kind)} / {detail.asset}
                  </DialogTitle>
                  <DialogDescription>
                    Event #{detail.id} at {timeLabel(detail.at_ms)} KST
                  </DialogDescription>
                </DialogHeader>
                <p className="text-sm">{label(detail.reason ?? "")}</p>
                <SourceRecord title="Event evidence" value={detail.details} />
                {detail.plan_id && (
                  <Button size="sm" variant="outline" onClick={() => setDetail(detail.plan_id)}>
                    Open trade plan <ArrowUpRight />
                  </Button>
                )}
              </>
            ))}
        </DialogContent>
      </Dialog>
    </div>
  );
}
