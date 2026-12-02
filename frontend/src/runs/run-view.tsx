"use client";

import { t } from "@/i18n";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { BookOpen, ChartNoAxesCombined, ClipboardList, LayoutGrid, ReceiptText, FlaskConical, PanelLeft, RotateCcw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { SiteNav } from "@/site-nav";
import { ApiError, fetchJson, parseSessionId, withSessionQuery } from "@/types";
import { MarketPicker, preferredRun } from "./run-directory";
import { RunChat } from "./run-chat";
import { RunEvidence, type Section } from "./run-evidence";
import { label, runApi, sendJson, type Run, type RunInfo } from "./types";

const LegacyWorkspace = dynamic(() => import("@/trading-workspace").then((module) => module.TradingWorkspace));

const LegacyDashboard = dynamic(() => import("@/dashboard-view").then((module) => module.DashboardView));
const TestnetStatus = dynamic(() => import("./testnet-status").then((module) => module.TestnetStatus));
const FundedResults = dynamic(() => import("./funded-results").then((module) => module.FundedResults));

const FirstFillNotice = dynamic(() => import("./first-fill-notice").then((module) => module.FirstFillNotice));

const sections = [
  { id: "overview", title: t("runs.navigation.overview"), icon: LayoutGrid },
  { id: "strategies", title: t("runs.strategy.comparison"), icon: ChartNoAxesCombined },
  { id: "ledger", title: t("runs.navigation.ledger"), icon: ClipboardList },
  { id: "testnet", title: t("runs.testnet.title"), icon: FlaskConical },
  { id: "live", title: t("runs.funded.title"), icon: ReceiptText },
] as const;

export function RunView({
  id: requestedId,
  legacySession,
  view,
  section = "overview",
  initialEvent,
  initialPlan,
}: {
  id?: string;
  legacySession?: string;
  view: "chat" | "dashboard";
  section?: Section | "live" | "testnet";
  initialEvent?: number;
  initialPlan?: string;
}) {
  const router = useRouter();
  const [run, setRun] = useState<Run | null>(null);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [sidebar, setSidebar] = useState(true);
  const [sheet, setSheet] = useState(false);
  const [replaying, setReplaying] = useState(false);
  const [replayError, setReplayError] = useState("");
  const replayLock = useRef(false);
  const chatInteracted = useRef(false);
  const [legacy, setLegacy] = useState(false);
  const refresh = useCallback(() => setRetry((i) => i + 1), []);
  const [selectedId, setSelectedId] = useState<string>();
  const id = requestedId ?? selectedId;
  const networkView = section === "live" || section === "testnet";
  const path = id && !networkView ? runApi(id) : undefined;
  const sectionHref = (key: Section | "live" | "testnet") => withSessionQuery("/dashboard?view=" + key, legacySession, id);
  useEffect(() => {
    if (id || networkView) return;
    const request = new AbortController();
    fetchJson<{ items: RunInfo[] }>("/api/v3/sessions", { signal: request.signal })
      .then(({ items }) => {
        if (request.signal.aborted) return;
        const next = preferredRun(items);
        if (!next) {
          if (!chatInteracted.current) setLegacy(true);
          else setError(t("runs.directory.noSession"));
          return;
        }
        setSelectedId(next);
        setError("");
      })
      .catch((cause) => {
        if (request.signal.aborted) return;
        if (cause instanceof ApiError && cause.status === 404 && !chatInteracted.current) setLegacy(true);
        else setError(cause instanceof Error ? cause.message : t("runs.directory.unavailable"));
      });
    return () => request.abort();
  }, [id, networkView, retry]);

  useEffect(() => {
    if (!path) return;
    const sessionPath = path;
    const request = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function read() {
      let poll = true;
      try {
        const next = await fetchJson<Run>(sessionPath, { signal: request.signal });
        if (request.signal.aborted) return;
        setRun(next);
        setError("");
        poll = next.status === "RUNNING";
      } catch (cause) {
        if (request.signal.aborted) return;
        setError(cause instanceof Error ? cause.message : t("runs.directory.unavailable"));
      }
      if (poll && !request.signal.aborted) timer = setTimeout(() => void read(), 5000);
    }
    void read();
    return () => {
      request.abort();
      clearTimeout(timer);
    };
  }, [path, retry]);

  async function replay() {
    if (!path || replayLock.current) return;
    replayLock.current = true;
    setReplaying(true);
    setReplayError("");
    try {
      const next = await sendJson<{ id: string }>(path + "/replay", {});
      if (!parseSessionId(next.id)) throw new Error(t("runs.replay.openFailed"));
      router.push("/dashboard?run=" + encodeURIComponent(next.id));
      setSheet(false);
    } catch (cause) {
      setReplayError(cause instanceof Error ? cause.message : t("runs.replay.unavailable"));
    } finally {
      replayLock.current = false;
      setReplaying(false);
    }
  }

  if (legacy && !networkView) return view === "dashboard" ? <LegacyDashboard section={section} /> : <LegacyWorkspace />;

  const menu = (
    <div className="flex h-full min-h-0 flex-col">
      <div className="grid flex-1 content-start gap-1 overflow-y-auto px-3 py-4">
        <p className="mb-2 px-2 text-xs font-medium text-muted-foreground">{t("runs.navigation.dashboard")}</p>
        {sections.map(({ id: key, title, icon: Icon }) => {
          const active = view === "dashboard" && section === key;
          return (
            <Button asChild key={key} size="sm" variant={active ? "secondary" : "ghost"} className="justify-start">
              <Link
                aria-current={active ? "page" : undefined}
                href={sectionHref(key)}
                onClick={() => setSheet(false)}
              >
                <Icon />
                {title}
              </Link>
            </Button>
          );
        })}
        <Button variant="ghost" size="sm" className="justify-start" asChild>
          <Link href={withSessionQuery("/docs/dex-first-trading", legacySession, id)}>
            <BookOpen />
            {t("runs.navigation.guide")}
          </Link>
        </Button>
        {!networkView && run && (
          <div className="mt-5 grid gap-3 border-t px-2 pt-4 text-xs">
            <dl className="grid gap-3">
              <div>
                <dt className="text-muted-foreground">{t("runs.navigation.marketData")}</dt>
                <dd className="mt-1">{label(run.source)}</dd>
              </div>
              <div>
                <dt className="text-muted-foreground">{t("runs.navigation.execution")}</dt>
                <dd className="mt-1">{t("runs.navigation.paperTrading")}</dd>
              </div>
            </dl>
            {run.status === "COMPLETE" && (
              <Button size="sm" variant="outline" onClick={() => void replay()} disabled={replaying}>
                <RotateCcw className={replaying ? "motion-safe:animate-spin" : ""} />
                {replaying ? t("runs.replay.replaying") : t("runs.replay.withSettings")}
              </Button>
            )}
            {replayError && <p role="alert">{replayError}</p>}
          </div>
        )}
      </div>
      <div className="border-t p-3">
        <MarketPicker key={id ?? legacySession} id={id ?? legacySession} modern={!legacySession || Boolean(id)} dashboard={view === "dashboard"} />
      </div>
    </div>
  );

  return (
    <div className="flex h-dvh flex-col overflow-hidden">
      <SiteNav
        current={view}
        run={id}
        session={legacySession}
        currentHref={view === "dashboard" ? sectionHref(section) : undefined}
        leading={
          <>
            <Button
              size="icon"
              variant="ghost"
              className="lg:hidden"
              aria-label={t("runs.navigation.open")}
              aria-expanded={sheet}
              onClick={() => setSheet(true)}
            >
              <PanelLeft />
            </Button>
            <Button
              size="icon"
              variant="ghost"
              className="hidden lg:inline-flex"
              aria-controls="run-sidebar"
              aria-expanded={sidebar}
              aria-label={sidebar ? t("runs.navigation.collapse") : t("runs.navigation.expand")}
              onClick={() => setSidebar((v) => !v)}
            >
              <PanelLeft />
            </Button>
          </>
        }
        trailing={
          !networkView && run && (
            <Badge variant="outline" className="hidden sm:inline-flex">
              {t("runs.navigation.modeStatus", { mode: label(run.mode), status: label(run.status) })}
            </Badge>
          )
        }
      />
      <div className="flex min-h-0 flex-1">
        {sidebar && (
          <aside
            id="run-sidebar"
            aria-label={t("runs.navigation.label")}
            className="hidden w-56 shrink-0 border-r bg-sidebar lg:block"
          >
            {menu}
          </aside>
        )}
        <Sheet open={sheet} onOpenChange={setSheet}>
          <SheetContent side="left" className="w-72 gap-0">
            <SheetHeader>
              <SheetTitle>{t("runs.directory.session")}</SheetTitle>
              <SheetDescription className="break-all">{id}</SheetDescription>
            </SheetHeader>
            {menu}
          </SheetContent>
        </Sheet>
        <div className="flex min-h-0 min-w-0 flex-1 flex-col">
          {!networkView && error && (
            <div role="alert" className="flex flex-wrap items-center gap-3 border-b px-4 py-2 text-sm">
              {error}
              <Button size="sm" variant="outline" onClick={refresh}>
                {t("runs.retry")}
              </Button>
              {!id && <Button size="sm" variant="link" asChild><Link href="/?legacy=1">{t("runs.navigation.openLegacy")}</Link></Button>}
            </div>
          )}
          {view === "chat" ? (
            <RunChat
              key={requestedId ?? "home"}
              id={id}
              version={run?.version}
              sessionError={id ? "" : error}
              refresh={refresh}
              onInteract={() => { chatInteracted.current = true; }}
            />
          ) : section === "testnet" ? (
            <TestnetStatus />
          ) : section === "live" ? (
            <FundedResults />
          ) : !run ? (
            !error && (
              <div role="status" aria-label={t("runs.directory.openingMarket")} className="m-auto w-full max-w-2xl px-4">
                <Skeleton className="mx-auto h-8 w-48" />
                <Skeleton className="mt-5 h-14 w-full" />
              </div>
            )
          ) : (
            <main className="min-h-0 min-w-0 flex-1 overflow-y-auto bg-background">
              <div className="mx-auto grid w-full max-w-5xl gap-6 px-4 py-6 sm:px-8 sm:py-9">
                <header>
                  <div className="mb-2 flex flex-wrap gap-2">
                    <Badge variant="secondary">{t("runs.navigation.paperTrading")}</Badge>
                    <Badge variant="outline">{label(run.mode)}</Badge>
                  </div>
                  <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">
                    {sections.find((s) => s.id === section)?.title}
                  </h1>
                  {run.open_plan_count != null && run.open_plan_count > 0 && (
                    <p className="mt-2 text-sm font-medium" role="status">
                      {run.exposure_status === "SUSPENDED"
                        ? t("runs.exposure.suspended", { count: run.open_plan_count })
                        : t("runs.exposure.open", { count: run.open_plan_count })}
                    </p>
                  )}
                  <p className="mt-1 break-all text-sm text-muted-foreground">{id}</p>
                </header>
                {run.source === "live" && run.mode === "PAPER" && (
                  <FirstFillNotice key={run.id} id={run.id} />
                )}
                <Button asChild variant="outline" size="sm" className="w-fit">
                  <a download={"flowshield-" + run.id + "-results.json"} href={path + "/results"}>
                    {t("runs.results.download")}
                  </a>
                </Button>
                <RunEvidence
                  key={section + "/" + initialEvent + "/" + initialPlan}
                  run={run}
                  section={section}
                  initialEvent={initialEvent}
                  initialPlan={initialPlan}
                />
              </div>
            </main>
          )}
        </div>
      </div>
    </div>
  );
}
