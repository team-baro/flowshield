"use client";

import { lazy, Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowDownToLine, ArrowRight, ArrowUpRight, ChartNoAxesCombined, ClipboardList, LayoutGrid, PanelLeft, RefreshCw } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { EvidenceDialog, type EvidenceTarget } from "./evidence-dialog";
import { SiteNav } from "./site-nav";
import { useMarket } from "./use-market";
import {
  eventLabel, fetchJson, MODE_LABELS, numberLabel, POLICY_LABELS, REASONS, sessionPath, STATUS_LABELS,
  timeLabel, type Account, type Dashboard, type LedgerEvent, type Session,
} from "./types";

const MarketChart = lazy(() => import("./chart").then((module) => ({ default: module.MarketChart })));
const sections = [
  { id: "overview", label: "Overview", icon: LayoutGrid },
  { id: "strategies", label: "Strategies", icon: ChartNoAxesCombined },
  { id: "ledger", label: "Decision ledger", icon: ClipboardList },
] as const;

export type DashboardSection = (typeof sections)[number]["id"];
type OpenEvidence = (target: EvidenceTarget) => void;
type SessionSummary = Pick<Session, "id">;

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
    <nav aria-label="Dashboard sections" className="grid gap-1">
      {sections.map(({ id, label, icon: Icon }) => (
        <Button key={id} asChild variant={section === id ? "secondary" : "ghost"} size="sm"
          className="fs-interactive h-9 justify-start gap-2.5 px-2.5 text-sm">
          <Link href={hrefFor(id, requested)} aria-current={section === id ? "page" : undefined} onClick={onNavigate}>
            <Icon aria-hidden="true" className={section === id ? "text-foreground" : "text-muted-foreground"} />
            {label}
          </Link>
        </Button>
      ))}
    </nav>
  );
}

function SessionSelect({ requested, sessions, failed, onSelect }: {
  requested?: string;
  sessions: SessionSummary[];
  failed: boolean;
  onSelect: (value: string) => void;
}) {
  const current = sessions.some(({ id }) => id === requested);
  return (
    <div className="grid min-w-0 gap-2">
      <span className="text-xs font-medium text-muted-foreground">Market session</span>
      <Select value={requested ?? "_latest"} onValueChange={onSelect}>
        <SelectTrigger className="w-full" aria-label="Market session">
          <SelectValue>
            {requested ? <span className="max-w-full truncate" title={requested}>{requested}</span> : "Latest session"}
          </SelectValue>
        </SelectTrigger>
        <SelectContent position="popper" className="w-[var(--radix-select-trigger-width)]">
          <SelectItem value="_latest">Latest session</SelectItem>
          {requested && !current && <SelectItem value={requested}>{requested}</SelectItem>}
          {sessions.map(({ id }) => <SelectItem key={id} value={id}><span className="truncate">{id}</span></SelectItem>)}
        </SelectContent>
      </Select>
      {failed && <p className="text-xs text-muted-foreground">Saved sessions are unavailable.</p>}
    </div>
  );
}

function Summary({ session }: { session: Session }) {
  const stats = [
    { label: "Valid observations", value: numberLabel(session.observed, 0) },
    { label: "Rejected observations", value: numberLabel(session.rejected, 0) },
    { label: "Quote size", value: numberLabel(session.quantity, 4), unit: "HSK" },
    { label: "Last observation", value: timeLabel(session.last_ms), unit: "KST" },
  ];
  return (
    <Card className="overflow-hidden py-0 shadow-none">
      <dl className="grid grid-cols-2 gap-px bg-border sm:grid-cols-4" aria-label="Session metrics">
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
    ["Quote venues", "HSKSwap / Gate"],
    ["Observation interval", session.poll_seconds + " s"],
    ["Position size", numberLabel(session.notional, 4) + " USDT"],
    ["Loss budget", numberLabel(session.max_loss, 4) + " USDT"],
  ];
  if (session.market.chain_id) facts.push(["Chain ID", String(session.market.chain_id)]);
  return (
    <Card className="min-w-0 gap-4 p-4 shadow-none sm:p-5">
      <CardHeader className="gap-1 p-0">
        <CardTitle><h2>Session setup</h2></CardTitle>
        <CardDescription>Recorded settings for this paper session.</CardDescription>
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
        <p className="text-xs font-medium">Latest market record</p>
        <p className="text-xs text-muted-foreground">
          {market ? (market.reason ? REASONS[market.reason] ?? market.reason : eventLabel(market)) : "Awaiting market data."}
        </p>
        {market?.observation != null && (
          <Button variant="link" size="xs" className="w-fit px-0 font-mono"
            onClick={() => onEvidence({ kind: "observation", id: market.observation! })}>
            Observation #{market.observation} <ArrowUpRight aria-hidden="true" />
          </Button>
        )}
      </div>
    </Card>
  );
}

function strategyReason(account: Account) {
  const top = Object.entries(account.reasons).sort((left, right) => right[1] - left[1])[0];
  return top ? (REASONS[top[0]] ?? top[0]) + " (" + top[1] + ")" : "—";
}

function StrategyTable({ accounts, onEvidence }: { accounts: Account[]; onEvidence: OpenEvidence }) {
  const ordered = [...accounts].sort((left, right) => right.threshold - left.threshold);
  if (!ordered.length) return <p className="border-t px-5 py-6 text-sm text-muted-foreground">No strategy accounts for this cost model.</p>;

  return (
    <>
      <div className="hidden xl:block">
        <Table className="min-w-[46rem]" scrollLabel="Strategy accounts">
          <TableHeader className="border-t bg-muted/40">
            <TableRow>
              <TableHead scope="col" className="pl-5">Strategy</TableHead>
              <TableHead scope="col" className="text-right">Threshold</TableHead>
              <TableHead scope="col" className="text-right">Signals / fills</TableHead>
              <TableHead scope="col" className="text-right">Volume</TableHead>
              <TableHead scope="col" className="text-right">Net P&L</TableHead>
              <TableHead scope="col" className="text-right">Loss used</TableHead>
              <TableHead scope="col" className="pl-4">Top rejection</TableHead>
              <TableHead scope="col" aria-label="Balances" />
            </TableRow>
          </TableHeader>
          <TableBody>
            {ordered.map((account) => (
              <TableRow key={account.id}>
                <TableCell className="pl-5 font-medium">{POLICY_LABELS[account.policy] ?? account.policy}</TableCell>
                <TableCell className="text-right font-mono text-xs">{numberLabel(account.threshold, 0, true)} bps</TableCell>
                <TableCell className="text-right font-mono text-xs">{account.signals} / {account.count}</TableCell>
                <TableCell className="text-right font-mono text-xs">{numberLabel(account.volume, 2)}</TableCell>
                <TableCell className="text-right font-mono text-xs font-semibold">{numberLabel(account.balances ? account.net : null, 4, true)}</TableCell>
                <TableCell className="text-right font-mono text-xs">{numberLabel(account.loss)}</TableCell>
                <TableCell className="pl-4 text-xs text-muted-foreground">{strategyReason(account)}</TableCell>
                <TableCell className="pr-4 text-right">
                  <Button variant="ghost" size="sm" onClick={() => onEvidence({ kind: "account", account })}>
                    Balances <ArrowUpRight aria-hidden="true" />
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
              <Badge variant="outline" className="font-mono">{numberLabel(account.threshold, 0, true)} bps</Badge>
            </div>
            <dl className="mt-3 grid grid-cols-2 gap-x-2 gap-y-2">
              {[
                ["Net P&L", numberLabel(account.balances ? account.net : null, 4, true)],
                ["Signals / fills", account.signals + " / " + account.count],
                ["Volume", numberLabel(account.volume, 2)],
                ["Loss used", numberLabel(account.loss)],
              ].map(([label, value]) => (
                <div key={label} className="min-w-0">
                  <dt className="text-xs text-muted-foreground">{label}</dt>
                  <dd className="break-words font-mono text-sm font-medium">{value}</dd>
                </div>
              ))}
            </dl>
            <p className="mt-3 break-words text-xs text-muted-foreground">Top rejection: {strategyReason(account)}</p>
            <Button variant="link" size="sm" className="mt-1 px-0" onClick={() => onEvidence({ kind: "account", account })}>
              Balances <ArrowUpRight aria-hidden="true" />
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
            <CardTitle><h2>Strategy accounts</h2></CardTitle>
            <CardDescription>Independent paper accounts. Amounts in USDT.</CardDescription>
          </div>
          <TabsList variant="sliding" aria-label="Cost model">
            <TabsTrigger value="base" className="fs-interactive">Base costs</TabsTrigger>
            <TabsTrigger value="stress" className="fs-interactive">Stress costs</TabsTrigger>
          </TabsList>
        </CardHeader>
        <TabsContent value="base" className="fs-enter"><StrategyTable accounts={accounts.filter((item) => item.cost === "base")} onEvidence={onEvidence} /></TabsContent>
        <TabsContent value="stress" className="fs-enter"><StrategyTable accounts={accounts.filter((item) => item.cost === "stress")} onEvidence={onEvidence} /></TabsContent>
      </Tabs>
    </Card>
  );
}

const filters = {
  decisions: { label: "Decisions", matches: (item: LedgerEvent) => item.kind !== "REJECTED" && item.kind !== "MARKET_OBSERVED" },
  fills: { label: "Paper fills", matches: (item: LedgerEvent) => item.kind === "PAIRED_FILL" },
  rejected: { label: "Rejections", matches: (item: LedgerEvent) => item.kind === "REJECTED" || item.kind === "MARKET_REJECTED" },
  all: { label: "All loaded events", matches: () => true },
} as const;

function EvidenceLinks({ event, onEvidence }: { event: LedgerEvent; onEvidence: OpenEvidence }) {
  return (
    <div className="flex flex-wrap items-center gap-1">
      {event.observation != null && (
        <Button variant="ghost" size="xs" className="font-mono" aria-label={"Observation #" + event.observation}
          onClick={() => onEvidence({ kind: "observation", id: event.observation! })}>
          Quote #{event.observation}
        </Button>
      )}
      <Button variant="outline" size="xs" className="font-mono" aria-label={"Ledger record #" + event.id}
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
          <CardTitle><h2>{compact ? "Recent decisions" : "Ledger records"}</h2></CardTitle>
          {!compact && <CardDescription>Inspect which market observations informed each decision.</CardDescription>}
        </div>
        {compact && href ? (
          <Button asChild variant="ghost" size="sm"><Link href={href}>Open ledger <ArrowRight aria-hidden="true" /></Link></Button>
        ) : (
          <Select value={filter} onValueChange={(key) => {
            if (Object.hasOwn(filters, key)) {
              setFilter(key as keyof typeof filters);
              setLimit(12);
            }
          }}>
            <SelectTrigger aria-label="Filter ledger records"><SelectValue /></SelectTrigger>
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
      ) : <p className="border-t px-5 py-5 text-sm text-muted-foreground">{events.length ? "No records match this filter." : "No decisions recorded yet."}</p>}
      {!compact && matches.length > 0 && (
        <footer className="flex flex-wrap items-center justify-between gap-2 border-t px-4 py-3 sm:px-5">
          <span className="text-xs text-muted-foreground">Showing {rows.length} of {matches.length} loaded records</span>
          {rows.length < matches.length && (
            <Button variant="outline" size="sm" onClick={() => setLimit((current) => current + 12)}>Show more</Button>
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
        <Suspense fallback={<Skeleton className="h-80 w-full" aria-label="Loading chart" />}>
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
  overview: { title: "Market dashboard", description: "HSK / USDT across HSKSwap and Gate" },
  strategies: { title: "Strategies", description: "Compare thresholds, paper fills, and balances by cost model." },
  ledger: { title: "Decision ledger", description: "Review paper fills, rejections, and source observations." },
};

export function DashboardView({ requested, section = "overview" }: { requested?: string; section?: DashboardSection }) {
  const router = useRouter();
  const { dashboard, events, problem, loading, refresh } = useMarket(requested);
  const [evidence, setEvidence] = useState<EvidenceTarget | null>(null);
  const [navigationOpen, setNavigationOpen] = useState(false);
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [sessionListFailed, setSessionListFailed] = useState(false);
  const session = dashboard?.session;
  const heading = headings[section];

  useEffect(() => {
    const controller = new AbortController();
    void fetchJson<{ items: SessionSummary[] }>("/api/sessions", { signal: controller.signal })
      .then(({ items }) => setSessions(items))
      .catch(() => { if (!controller.signal.aborted) setSessionListFailed(true); });
    return () => controller.abort();
  }, []);

  function selectSession(value: string) {
    setNavigationOpen(false);
    router.push(hrefFor(section, value === "_latest" ? undefined : value));
  }

  const sessionSelect = (
    <SessionSelect requested={requested} sessions={sessions} failed={sessionListFailed} onSelect={selectSession} />
  );

  return (
    <>
      <SiteNav current="dashboard" currentHref={hrefFor(section, requested)} session={session?.id ?? requested}
        sidebar leading={
          <Sheet open={navigationOpen} onOpenChange={setNavigationOpen}>
            <SheetTrigger asChild>
              <Button variant="ghost" size="icon" className="lg:hidden" aria-label="Dashboard navigation" title="Dashboard navigation">
                <PanelLeft aria-hidden="true" />
              </Button>
            </SheetTrigger>
            <SheetContent side="left" className="w-[min(18rem,calc(100vw-2rem))] motion-reduce:animate-none">
              <SheetHeader>
                <SheetTitle>Dashboard navigation</SheetTitle>
                <SheetDescription>Choose a view or market session.</SheetDescription>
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
            <p className="px-2.5 text-xs font-semibold text-muted-foreground">Market operations</p>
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
              <Button variant="outline" size="sm" onClick={() => void refresh()}><RefreshCw aria-hidden="true" /> Retry</Button>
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
                <p className="min-w-0 break-all font-mono text-xs text-muted-foreground">Session {session.id}</p>
                <Button asChild variant="outline" size="sm">
                  <a href={sessionPath(session.id) + "/export"} download><ArrowDownToLine aria-hidden="true" /> Export session</a>
                </Button>
              </footer>
              <EvidenceDialog sessionId={session.id} target={evidence} onTargetChange={setEvidence} />
            </>
          ) : loading ? (
            <section className="grid gap-4" aria-busy="true" aria-label="Loading market dashboard">
              <Skeleton className="h-24" /><Skeleton className="h-72" />
            </section>
          ) : (
            <Card className="items-start gap-3 p-5 shadow-none sm:p-6">
              <h2 className="text-lg font-semibold">{problem ? "Market data unavailable" : "No market session available"}</h2>
              <p className="text-sm text-muted-foreground">{problem ?? "Start a paper session or replay the synthetic demo."}</p>
              <div className="flex flex-wrap gap-2">
                <Button onClick={() => void refresh()} size="sm"><RefreshCw aria-hidden="true" /> Try again</Button>
                {requested && <Button asChild variant="outline" size="sm"><Link href={hrefFor(section)}>Open latest session</Link></Button>}
              </div>
            </Card>
          )}
        </main>
      </div>
    </>
  );
}
