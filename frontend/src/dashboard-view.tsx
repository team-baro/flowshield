"use client";

import { t } from "@/i18n";
import { lazy, Suspense, useState } from "react";
import Link from "next/link";
import { MarketPicker } from "./runs/run-directory";
import { ArrowDownToLine, ArrowRight, ArrowUpRight, ChartNoAxesCombined, ClipboardList, LayoutGrid, FlaskConical, PanelLeft, ReceiptText, RefreshCw } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { EvidenceDialog, type EvidenceTarget } from "./evidence-dialog";
import { SiteNav } from "./site-nav";
import { useMarket } from "./use-market";
import {
  eventLabel, MODE_LABELS, numberLabel, POLICY_LABELS, REASONS, sessionPath, STATUS_LABELS,
  withSessionQuery, timeLabel, type Account, type Dashboard, type LedgerEvent, type Session,
} from "./types";

const MarketChart = lazy(() => import("./chart").then((module) => ({ default: module.MarketChart })));
const sections = [
  { id: "overview", label: t("dashboard.overview"), icon: LayoutGrid },
  { id: "strategies", label: t("dashboard.strategies"), icon: ChartNoAxesCombined },
  { id: "ledger", label: t("dashboard.ledger"), icon: ClipboardList },
] as const;

export type DashboardSection = (typeof sections)[number]["id"];
type OpenEvidence = (target: EvidenceTarget) => void;

function hrefFor(section: DashboardSection, session?: string) {
  const query = new URLSearchParams();
  if (session) query.set("session", session);
  if (section !== "overview") query.set("view", section);
  return "/dashboard" + (query.size ? "?" + query.toString() : "");
}

function DashboardLinks({ section, requested, onNavigate }: {
  section: DashboardSection;
  requested?: string;
  onNavigate?: () => void;
}) {
  return (
    <nav aria-label={t("dashboard.sections")} className="grid gap-1">
      {sections.map(({ id, label, icon: Icon }) => (
        <Button key={id} asChild variant={section === id ? "secondary" : "ghost"} size="sm"
          className="fs-interactive h-9 justify-start gap-2.5 px-2.5 text-sm">
          <Link href={hrefFor(id, requested)} aria-current={section === id ? "page" : undefined} onClick={onNavigate}>
            <Icon aria-hidden="true" className={section === id ? "text-foreground" : "text-muted-foreground"} />
            {label}
          </Link>
        </Button>
      ))}
      <Button asChild variant="ghost" size="sm" className="fs-interactive h-9 justify-start gap-2.5 px-2.5 text-sm">
        <Link href={withSessionQuery("/dashboard?view=testnet", requested)} onClick={onNavigate}>
          <FlaskConical aria-hidden="true" className="text-muted-foreground" />{t("runs.testnet.title")}
        </Link>
      </Button>
      <Button asChild variant="ghost" size="sm" className="fs-interactive h-9 justify-start gap-2.5 px-2.5 text-sm">
        <Link href={withSessionQuery("/dashboard?view=live", requested)} onClick={onNavigate}>
          <ReceiptText aria-hidden="true" className="text-muted-foreground" />{t("runs.funded.title")}
        </Link>
      </Button>
    </nav>
  );
}

function Summary({ session }: { session: Session }) {
  const stats = [
    { label: t("dashboard.validObservations"), value: numberLabel(session.observed, 0) },
    { label: t("dashboard.rejectedObservations"), value: numberLabel(session.rejected, 0) },
    { label: t("dashboard.quoteSize"), value: numberLabel(session.quantity, 4), unit: "HSK" },
    { label: t("dashboard.lastObservation"), value: timeLabel(session.last_ms), unit: "KST" },
  ];
  return (
    <Card className="overflow-hidden py-0 shadow-none">
      <dl className="grid grid-cols-2 gap-px bg-border sm:grid-cols-4" aria-label={t("dashboard.metrics")}>
        {stats.map(({ label, value, unit }) => (
          <div key={label} className="min-w-0 bg-card px-3.5 py-3.5 sm:px-5 sm:py-4">
            <dt className="mb-1.5 text-xs font-medium leading-snug text-muted-foreground">{label}</dt>
            <dd className="flex flex-wrap items-baseline gap-x-1.5 break-all font-mono text-[1.15rem] font-semibold tracking-tight tabular-nums sm:text-2xl">
              {value}
              {unit && value !== "—" && <span className="text-xs font-normal tracking-normal text-muted-foreground">{unit}</span>}
            </dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}

function SessionDetails({ session, onEvidence }: { session: Session; onEvidence: OpenEvidence }) {
  const market = session.latest_market;
  const facts = [
    [t("dashboard.quoteVenues"), t("dashboard.venuePair")],
    [t("dashboard.observationInterval"), t("dashboard.secondsValue", { value: session.poll_seconds })],
    [t("dashboard.positionSize"), t("dashboard.amountUnit", { value: numberLabel(session.notional, 4), unit: "USDT" })],
    [t("dashboard.lossBudget"), t("dashboard.amountUnit", { value: numberLabel(session.max_loss, 4), unit: "USDT" })],
  ];
  if (session.market.chain_id) facts.push([t("dashboard.chainId"), String(session.market.chain_id)]);
  return (
    <Card className="min-w-0 gap-4 p-4 shadow-none sm:p-5">
      <CardHeader className="gap-1 p-0">
        <CardTitle><h2>{t("dashboard.sessionSetup")}</h2></CardTitle>
        <CardDescription>{t("dashboard.setupDetails")}</CardDescription>
      </CardHeader>
      <dl className="divide-y">
        {facts.map(([label, value]) => (
          <div key={label} className="grid grid-cols-[minmax(0,1fr)_auto] items-baseline gap-2 py-2.5 text-xs">
            <dt className="text-muted-foreground">{label}</dt>
            <dd className="text-right font-mono font-medium">{value}</dd>
          </div>
        ))}
      </dl>
      <div className="grid gap-1 rounded-md border bg-muted/30 p-3">
        <p className="text-xs font-medium">{t("dashboard.latestMarketRecord")}</p>
        <p className="text-xs text-muted-foreground">
          {market ? (market.reason ? REASONS[market.reason] ?? market.reason : eventLabel(market)) : t("dashboard.awaitingMarket")}
        </p>
        {market?.observation != null && (
          <Button variant="link" size="xs" className="w-fit px-0 font-mono"
            onClick={() => onEvidence({ kind: "observation", id: market.observation! })}>
            {t("dashboard.observationId", { id: market.observation })} <ArrowUpRight aria-hidden="true" />
          </Button>
        )}
      </div>
    </Card>
  );
}

function strategyReason(account: Account) {
  const top = Object.entries(account.reasons).sort((left, right) => right[1] - left[1])[0];
  return top ? t("dashboard.reasonCount", { reason: REASONS[top[0]] ?? top[0], count: top[1] }) : "—";
}

function StrategyTable({ accounts, onEvidence }: { accounts: Account[]; onEvidence: OpenEvidence }) {
  const ordered = [...accounts].sort((left, right) => right.threshold - left.threshold);
  if (!ordered.length) return <p className="border-t px-5 py-6 text-sm text-muted-foreground">{t("dashboard.noStrategyAccounts")}</p>;

  return (
    <>
      <div className="hidden xl:block">
        <Table className="min-w-[46rem]" scrollLabel={t("dashboard.strategyAccounts")}>
          <TableHeader className="border-t bg-muted/40">
            <TableRow>
              <TableHead scope="col" className="pl-5">{t("dashboard.strategy")}</TableHead>
              <TableHead scope="col" className="text-right">{t("dashboard.threshold")}</TableHead>
              <TableHead scope="col" className="text-right">{t("dashboard.signalsFills")}</TableHead>
              <TableHead scope="col" className="text-right">{t("dashboard.volume")}</TableHead>
              <TableHead scope="col" className="text-right">{t("dashboard.netPnl")}</TableHead>
              <TableHead scope="col" className="text-right">{t("dashboard.lossUsed")}</TableHead>
              <TableHead scope="col" className="pl-4">{t("dashboard.topRejection")}</TableHead>
              <TableHead scope="col" aria-label={t("dashboard.balances")} />
            </TableRow>
          </TableHeader>
          <TableBody>
            {ordered.map((account) => (
              <TableRow key={account.id}>
                <TableCell className="pl-5 font-medium">{POLICY_LABELS[account.policy] ?? account.policy}</TableCell>
                <TableCell className="text-right font-mono text-xs">{t("dashboard.basisPointsValue", { value: numberLabel(account.threshold, 0, true) })}</TableCell>
                <TableCell className="text-right font-mono text-xs">{t("dashboard.signalFillCount", { signals: account.signals, fills: account.count })}</TableCell>
                <TableCell className="text-right font-mono text-xs">{numberLabel(account.volume, 2)}</TableCell>
                <TableCell className="text-right font-mono text-xs font-semibold">{numberLabel(account.balances ? account.net : null, 4, true)}</TableCell>
                <TableCell className="text-right font-mono text-xs">{numberLabel(account.loss)}</TableCell>
                <TableCell className="pl-4 text-xs text-muted-foreground">{strategyReason(account)}</TableCell>
                <TableCell className="pr-4 text-right">
                  <Button variant="ghost" size="sm" onClick={() => onEvidence({ kind: "account", account })}>
                    {t("dashboard.balances")} <ArrowUpRight aria-hidden="true" />
                  </Button>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
      <ul className="grid gap-px border-t bg-border sm:grid-cols-2 xl:hidden">
        {ordered.map((account) => (
          <li key={account.id} className="min-w-0 bg-card p-4">
            <div className="flex flex-wrap items-center justify-between gap-1.5">
              <h3 className="text-sm font-semibold">{POLICY_LABELS[account.policy] ?? account.policy}</h3>
              <Badge variant="outline" className="font-mono">{t("dashboard.basisPointsValue", { value: numberLabel(account.threshold, 0, true) })}</Badge>
            </div>
            <dl className="mt-3 grid grid-cols-2 gap-x-2 gap-y-2">
              {[
                [t("dashboard.netPnl"), numberLabel(account.balances ? account.net : null, 4, true)],
                [t("dashboard.signalsFills"), t("dashboard.signalFillCount", { signals: account.signals, fills: account.count })],
                [t("dashboard.volume"), numberLabel(account.volume, 2)],
                [t("dashboard.lossUsed"), numberLabel(account.loss)],
              ].map(([label, value]) => (
                <div key={label} className="min-w-0">
                  <dt className="text-xs text-muted-foreground">{label}</dt>
                  <dd className="break-words font-mono text-sm font-medium">{value}</dd>
                </div>
              ))}
            </dl>
            <p className="mt-3 break-words text-xs text-muted-foreground">{t("dashboard.topRejectionReason", { reason: strategyReason(account) })}</p>
            <Button variant="link" size="sm" className="mt-1 px-0" onClick={() => onEvidence({ kind: "account", account })}>
              {t("dashboard.balances")} <ArrowUpRight aria-hidden="true" />
            </Button>
          </li>
        ))}
      </ul>
    </>
  );
}

function Strategies({ accounts, onEvidence }: { accounts: Account[]; onEvidence: OpenEvidence }) {
  return (
    <Card className="overflow-hidden gap-0 py-0 shadow-none">
      <Tabs defaultValue="base" className="min-w-0 gap-0">
        <CardHeader className="flex flex-wrap items-center justify-between gap-3 px-4 py-4 sm:px-5">
          <div className="grid gap-1">
            <CardTitle><h2>{t("dashboard.strategyAccounts")}</h2></CardTitle>
            <CardDescription>{t("dashboard.strategyDetails")}</CardDescription>
          </div>
          <TabsList variant="sliding" aria-label={t("dashboard.costModel")}>
            <TabsTrigger value="base" className="fs-interactive">{t("dashboard.baseCosts")}</TabsTrigger>
            <TabsTrigger value="stress" className="fs-interactive">{t("dashboard.stressCosts")}</TabsTrigger>
          </TabsList>
        </CardHeader>
        <TabsContent value="base" className="fs-enter"><StrategyTable accounts={accounts.filter((item) => item.cost === "base")} onEvidence={onEvidence} /></TabsContent>
        <TabsContent value="stress" className="fs-enter"><StrategyTable accounts={accounts.filter((item) => item.cost === "stress")} onEvidence={onEvidence} /></TabsContent>
      </Tabs>
    </Card>
  );
}

const filters = {
  decisions: { label: t("dashboard.decisions"), matches: (item: LedgerEvent) => item.kind !== "REJECTED" && item.kind !== "MARKET_OBSERVED" },
  fills: { label: t("dashboard.paperFills"), matches: (item: LedgerEvent) => item.kind === "PAIRED_FILL" },
  rejected: { label: t("dashboard.rejections"), matches: (item: LedgerEvent) => item.kind === "REJECTED" || item.kind === "MARKET_REJECTED" },
  all: { label: t("dashboard.allEvents"), matches: () => true },
} as const;

function EvidenceLinks({ event, onEvidence }: { event: LedgerEvent; onEvidence: OpenEvidence }) {
  return (
    <div className="flex flex-wrap items-center gap-1">
      {event.observation != null && (
        <Button variant="ghost" size="xs" className="font-mono" aria-label={t("dashboard.observationId", { id: event.observation })}
          onClick={() => onEvidence({ kind: "observation", id: event.observation! })}>
          {t("dashboard.quoteId", { id: event.observation })}
        </Button>
      )}
      <Button variant="outline" size="xs" className="font-mono" aria-label={t("dashboard.recordId", { id: event.id })}
        onClick={() => onEvidence({ kind: "event", id: event.id })}>
        #{event.id} <ArrowUpRight aria-hidden="true" />
      </Button>
    </div>
  );
}

function Ledger({ events, onEvidence, compact = false, href }: {
  events: LedgerEvent[];
  onEvidence: OpenEvidence;
  compact?: boolean;
  href?: string;
}) {
  const [filter, setFilter] = useState<keyof typeof filters>("decisions");
  const [limit, setLimit] = useState(12);
  const matches = events.filter(compact ? filters.decisions.matches : filters[filter].matches).sort((a, b) => b.id - a.id);
  const rows = matches.slice(0, compact ? 4 : limit);

  return (
    <Card className="gap-0 py-0 shadow-none">
      <CardHeader className="flex flex-wrap items-center justify-between gap-3 px-4 py-4 sm:px-5">
        <div className="grid gap-1">
          <CardTitle><h2>{compact ? t("dashboard.recentDecisions") : t("dashboard.ledgerRecords")}</h2></CardTitle>
          {!compact && <CardDescription>{t("dashboard.ledgerDetails")}</CardDescription>}
        </div>
        {compact && href ? (
          <Button asChild variant="ghost" size="sm"><Link href={href}>{t("dashboard.openLedger")} <ArrowRight aria-hidden="true" /></Link></Button>
        ) : (
          <Select value={filter} onValueChange={(key) => {
            if (Object.hasOwn(filters, key)) {
              setFilter(key as keyof typeof filters);
              setLimit(12);
            }
          }}>
            <SelectTrigger aria-label={t("dashboard.filterLedger")}><SelectValue /></SelectTrigger>
            <SelectContent>
              {Object.entries(filters).map(([key, value]) => <SelectItem key={key} value={key}>{value.label}</SelectItem>)}
            </SelectContent>
          </Select>
        )}
      </CardHeader>
      {rows.length ? (
        <ul className="fs-enter divide-y border-t" key={filter}>
          {rows.map((event) => (
            <li key={event.id} className="grid min-w-0 grid-cols-1 items-center gap-1.5 px-4 py-2.5 first:rounded-t-none hover:bg-muted/30 sm:grid-cols-[minmax(8rem,1fr)_minmax(0,1.2fr)_auto] sm:px-5">
              <p className="min-w-0 break-words text-sm font-medium">{eventLabel(event)}</p>
              <p className="min-w-0 break-words text-xs text-muted-foreground empty:hidden sm:empty:block">
                {event.reason ? REASONS[event.reason] ?? event.reason : ""}
              </p>
              <EvidenceLinks event={event} onEvidence={onEvidence} />
            </li>
          ))}
        </ul>
      ) : <p className="border-t px-5 py-5 text-sm text-muted-foreground">{events.length ? t("dashboard.noMatches") : t("dashboard.noDecisions")}</p>}
      {!compact && matches.length > 0 && (
        <footer className="flex flex-wrap items-center justify-between gap-2 border-t px-4 py-3 sm:px-5">
          <span className="text-xs text-muted-foreground">{t("dashboard.loadedCount", { shown: rows.length, total: matches.length })}</span>
          {rows.length < matches.length && (
            <Button variant="outline" size="sm" onClick={() => setLimit((current) => current + 12)}>{t("dashboard.showMore")}</Button>
          )}
        </footer>
      )}
    </Card>
  );
}

function Overview({ dashboard, events, onEvidence, requested }: {
  dashboard: Dashboard;
  events: LedgerEvent[];
  onEvidence: OpenEvidence;
  requested?: string;
}) {
  return (
    <>
      <Summary session={dashboard.session} />
      <div className="grid min-w-0 gap-4 lg:grid-cols-[minmax(0,1.75fr)_minmax(12rem,1fr)] xl:grid-cols-[minmax(0,2.3fr)_minmax(15rem,1fr)]">
        <Suspense fallback={<Skeleton className="h-80 w-full" aria-label={t("dashboard.loadingChart")} />}>
          <MarketChart key={dashboard.session.id} series={dashboard.series}
            onObservation={(id) => onEvidence({ kind: "observation", id })} />
        </Suspense>
        <SessionDetails session={dashboard.session} onEvidence={onEvidence} />
      </div>
      <Ledger events={events} onEvidence={onEvidence} compact href={hrefFor("ledger", requested)} />
    </>
  );
}

const headings = {
  overview: { title: t("dashboard.marketTitle"), description: t("dashboard.marketPair") },
  strategies: { title: t("dashboard.strategies"), description: t("dashboard.strategySubtitle") },
  ledger: { title: t("dashboard.ledger"), description: t("dashboard.ledgerSubtitle") },
};

export function DashboardView({ requested, section = "overview" }: { requested?: string; section?: DashboardSection }) {
  const { dashboard, events, problem, loading, refresh } = useMarket(requested);
  const [evidence, setEvidence] = useState<EvidenceTarget | null>(null);
  const [navigationOpen, setNavigationOpen] = useState(false);
  const session = dashboard?.session;
  const heading = headings[section];

  const sessionSelect = <MarketPicker id={requested ?? session?.id} dashboard />;

  return (
    <>
      <SiteNav current="dashboard" currentHref={hrefFor(section, requested)} session={session?.id ?? requested}
        leading={
          <Sheet open={navigationOpen} onOpenChange={setNavigationOpen}>
            <SheetTrigger asChild>
              <Button variant="ghost" size="icon" className="lg:hidden" aria-label={t("dashboard.navigation")} title={t("dashboard.navigation")}>
                <PanelLeft aria-hidden="true" />
              </Button>
            </SheetTrigger>
            <SheetContent side="left" className="w-[min(18rem,calc(100vw-2rem))] motion-reduce:animate-none">
              <SheetHeader>
                <SheetTitle>{t("dashboard.navigation")}</SheetTitle>
                <SheetDescription>{t("dashboard.chooseView")}</SheetDescription>
              </SheetHeader>
              <div className="grid gap-5 px-4">
                <DashboardLinks section={section} requested={requested} onNavigate={() => setNavigationOpen(false)} />
                <div className="border-t pt-4">{sessionSelect}</div>
              </div>
            </SheetContent>
          </Sheet>
        } />
      <div className="mx-auto grid min-h-[calc(100dvh-3.5rem)] max-w-[100rem] grid-cols-1 lg:grid-cols-[14rem_minmax(0,1fr)]">
        <aside className="sticky top-14 hidden h-[calc(100dvh-3.5rem)] self-start overflow-y-auto border-r bg-card lg:flex lg:flex-col">
          <div className="grid gap-3 px-3.5 pt-7">
            <p className="px-2.5 text-xs font-semibold text-muted-foreground">{t("dashboard.marketOperations")}</p>
            <DashboardLinks section={section} requested={requested} />
          </div>
          <div className="mt-auto border-t p-4">{sessionSelect}</div>
        </aside>
        <main className="mx-auto flex min-w-0 w-full max-w-6xl flex-col gap-5 px-4 py-5 sm:px-6 sm:py-7 xl:px-9">
          <header className="flex flex-wrap items-end justify-between gap-3">
            <div className="min-w-0">
              <h1 className="text-[2rem] leading-tight font-semibold tracking-tight sm:text-4xl">{heading.title}</h1>
              <p className="mt-1 text-sm text-muted-foreground">{heading.description}</p>
            </div>
            {session && (
              <div className="flex flex-wrap items-center gap-2">
                <Badge variant="outline">{MODE_LABELS[session.mode]}</Badge>
                <Badge variant="secondary">
                  {session.status === "RUNNING" && <span className="fs-live-dot size-1.5 rounded-full bg-current" aria-hidden="true" />}
                  {STATUS_LABELS[session.status] ?? session.status}
                </Badge>
              </div>
            )}
          </header>
          {problem && session && (
            <div role="status" className="flex flex-wrap items-center justify-between gap-2 rounded-md border bg-muted px-4 py-2 text-sm">
              <span>{problem}</span>
              <Button variant="outline" size="sm" onClick={() => void refresh()}><RefreshCw aria-hidden="true" /> {t("dashboard.retry")}</Button>
            </div>
          )}
          {dashboard && session ? (
            <>
              <div key={section + ":" + session.id} className="fs-enter grid min-w-0 gap-4">
                {section === "overview" && <Overview dashboard={dashboard} events={events} onEvidence={setEvidence} requested={requested} />}
                {section === "strategies" && <Strategies accounts={dashboard.accounts} onEvidence={setEvidence} />}
                {section === "ledger" && <Ledger events={events} onEvidence={setEvidence} />}
              </div>
              <footer className="fs-enter-late mt-auto flex flex-wrap items-center justify-between gap-2 border-t pt-4">
                <p className="min-w-0 break-all font-mono text-xs text-muted-foreground">{t("dashboard.sessionId", { id: session.id })}</p>
                <Button asChild variant="outline" size="sm">
                  <a href={sessionPath(session.id) + "/export"} download><ArrowDownToLine aria-hidden="true" /> {t("dashboard.exportSession")}</a>
                </Button>
              </footer>
              <EvidenceDialog sessionId={session.id} target={evidence} onTargetChange={setEvidence} />
            </>
          ) : loading ? (
            <section className="grid gap-4" aria-busy="true" aria-label={t("dashboard.loadingDashboard")}>
              <Skeleton className="h-24" /><Skeleton className="h-72" />
            </section>
          ) : (
            <Card className="items-start gap-3 p-5 shadow-none sm:p-6">
              <h2 className="text-lg font-semibold">{problem ? t("dashboard.unavailable") : t("dashboard.noSession")}</h2>
              <p className="text-sm text-muted-foreground">{problem ?? t("dashboard.emptyHelp")}</p>
              <div className="flex flex-wrap gap-2">
                <Button onClick={() => void refresh()} size="sm"><RefreshCw aria-hidden="true" /> {t("dashboard.tryAgain")}</Button>
                {requested && <Button asChild variant="outline" size="sm"><Link href={hrefFor(section)}>{t("dashboard.openLatest")}</Link></Button>}
              </div>
            </Card>
          )}
        </main>
      </div>
    </>
  );
}
