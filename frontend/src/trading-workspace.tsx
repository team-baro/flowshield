"use client";

import { t } from "@/i18n";
import Link from "next/link";
import { MarketPicker } from "./runs/run-directory";
import { Columns3, PanelLeft, SquarePen } from "lucide-react";
import { useId, useRef, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import { useMarket } from "./use-market";
import { useWorkspaceChat } from "./use-workspace-chat";
import { ChatPanel } from "./chat-panel";
import { EvidenceDialog, type EvidenceTarget } from "./evidence-dialog";
import { SiteNav } from "./site-nav";
import { WorkspaceInspector } from "./workspace-inspector";
import { MODE_LABELS, type Dashboard, type LedgerEvent, type Session } from "./types";

type ChatState = ReturnType<typeof useWorkspaceChat>;

function History({ session, chat, onSelect }: {
  session: Session;
  chat: ChatState;
  onSelect: (id: string | null) => void;
}) {
  return (
    <div className="flex min-h-0 flex-1 flex-col" aria-label={t("workspace.chat.sidebar")}>
      <div className="px-3 pt-4 pb-3.5">
        <Button className="fs-interactive w-full justify-start shadow-none" variant="outline" onClick={() => onSelect(null)}
          disabled={Boolean(chat.sending)}>
          <SquarePen aria-hidden="true" /> {t("workspace.chat.new")}
        </Button>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-3 pb-3">
        <h2 className="px-2 pb-2 text-xs font-medium text-muted-foreground">{t("workspace.chat.conversations")}</h2>
        {chat.items.length ? (
          <nav aria-label={t("workspace.chat.conversations")} className="space-y-0.5">
            {chat.items.map((item) => (
              <Button key={item.id} variant={item.id === chat.selected ? "secondary" : "ghost"} size="sm"
                disabled={Boolean(chat.sending)} aria-current={item.id === chat.selected ? "true" : undefined}
                className="w-full min-w-0 justify-start px-2" onClick={() => onSelect(item.id)} title={item.title}>
                <span className="truncate">{item.title}</span>
              </Button>
            ))}
          </nav>
        ) : <p className="px-2 text-sm text-muted-foreground">{t("workspace.chat.empty")}</p>}
      </div>
      <div className="grid gap-1.5 border-t p-3">
        <MarketPicker id={session.id} />
      </div>
    </div>
  );
}

function SessionWorkspace({ dashboard, events, refresh, problem, initialChat }: {
  dashboard: Dashboard;
  events: LedgerEvent[];
  refresh: () => Promise<void>;
  problem?: string;
  initialChat?: string;
}) {
  const { session } = dashboard;
  const chat = useWorkspaceChat(session.id, initialChat);
  const [evidence, setEvidence] = useState<EvidenceTarget | null>(null);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [historyExpanded, setHistoryExpanded] = useState(true);
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const [inspectorSheet, setInspectorSheet] = useState(false);
  const [chatView, setChatView] = useState(0);
  const contextId = useId();
  const historyId = useId();
  const historyButton = useRef<HTMLButtonElement>(null);
  const contextButton = useRef<HTMLButtonElement>(null);
  const queuedEvidence = useRef<EvidenceTarget | null>(null);
  const quoteAge = session.last_ms === null ? Infinity : Date.now() - session.last_ms;
  const collecting = session.mode === "paper" && session.status === "RUNNING" &&
    session.latest_market?.kind === "MARKET_OBSERVED" && quoteAge >= 0 && quoteAge <= Math.max(15, session.poll_seconds * 2) * 1000;

  function select(id: string | null) {
    if (chat.sending) return;
    setHistoryOpen(false);
    if (id && id === chat.selected) return;
    chat.select(id);
    setChatView((view) => view + 1);
  }

  function openEvidence(target: EvidenceTarget) {
    if (inspectorSheet) {
      queuedEvidence.current = target;
      setInspectorSheet(false);
    } else {
      setEvidence(target);
    }
  }

  function prompt(text: string) {
    if (chat.sending || chat.loading) return;
    setInspectorSheet(false);
    void chat.submit(text);
  }

  const history = <History session={session} chat={chat} onSelect={select} />;
  const inspector = <WorkspaceInspector dashboard={dashboard} events={events} onEvidence={openEvidence} onPrompt={prompt} />;

  return (
    <>
      <SiteNav current="chat" session={session.id}
        currentHref={chat.selected ? "/sessions/" + encodeURIComponent(session.id) + "?chat=" + encodeURIComponent(chat.selected) : undefined}
        leading={
          <>
            <Button ref={historyButton} variant="ghost" size="icon"
              className="lg:hidden" aria-label={t("workspace.chat.open")} title={t("workspace.chat.open")}
              aria-haspopup="dialog" aria-expanded={historyOpen}
              onClick={() => setHistoryOpen(true)}><PanelLeft aria-hidden="true" /></Button>
            <Button variant="ghost" size="icon" className="fs-interactive hidden lg:inline-flex"
              aria-label={historyExpanded ? t("workspace.chat.collapse") : t("workspace.chat.expand")}
              title={historyExpanded ? t("workspace.chat.collapse") : t("workspace.chat.expand")}
              aria-controls={historyId} aria-expanded={historyExpanded}
              onClick={() => setHistoryExpanded((open) => !open)}><PanelLeft aria-hidden="true" /></Button>
            {!historyExpanded && (
              <Button variant="ghost" size="icon" className="hidden lg:inline-flex" aria-label={t("workspace.chat.new")} title={t("workspace.chat.new")}
                onClick={() => select(null)} disabled={Boolean(chat.sending)}><SquarePen aria-hidden="true" /></Button>
            )}
          </>
        }
        trailing={
          <>
            <Badge variant="outline" className="hidden sm:inline-flex" aria-label={t("workspace.market.source", { mode: MODE_LABELS[session.mode] })}>
              {collecting && <span className="fs-live-dot size-1.5 rounded-full bg-current" aria-hidden="true" />}
              {MODE_LABELS[session.mode]}
            </Badge>
            <Button ref={contextButton} variant="ghost" size="icon"
              className="fs-interactive xl:hidden"
              aria-label={t("workspace.market.context")} title={t("workspace.market.context")} aria-haspopup="dialog" aria-expanded={inspectorSheet}
              onClick={() => setInspectorSheet(true)}><Columns3 aria-hidden="true" /></Button>
            <Button variant={inspectorOpen ? "secondary" : "ghost"} size="sm" className="fs-interactive hidden xl:inline-flex"
              aria-expanded={inspectorOpen} aria-controls={contextId} onClick={() => setInspectorOpen((open) => !open)}>
              <Columns3 aria-hidden="true" /> {t("workspace.market.context")}
            </Button>
          </>
        } />
      <div className="flex h-[calc(100dvh-3.5rem)] min-h-0 bg-card">
        <div className={cn("hidden min-h-0 shrink-0 motion-safe:transition-[grid-template-columns] motion-safe:duration-200 lg:grid",
          historyExpanded ? "grid-cols-[14rem]" : "grid-cols-[0rem]")}>
          <div className="min-h-0 min-w-0 overflow-hidden" inert={!historyExpanded} aria-hidden={!historyExpanded}>
            <aside id={historyId} className="flex h-full w-56 flex-col border-r bg-background">{history}</aside>
          </div>
        </div>
        <main className="flex min-h-0 min-w-0 flex-1 flex-col" id="conversation">
          {problem && <p role="status" className="shrink-0 border-b bg-muted px-4 py-2 text-xs">{problem}</p>}
          <ChatPanel key={chatView} dashboard={dashboard} chat={chat} onEvidence={openEvidence}
            onApplied={() => { chat.reload(); void refresh(); }} />
        </main>
        <div className={cn("hidden min-h-0 shrink-0 motion-safe:transition-[grid-template-columns] motion-safe:duration-200 xl:grid",
          inspectorOpen ? "grid-cols-[20rem]" : "grid-cols-[0rem]")}>
          <div className="min-h-0 min-w-0 overflow-hidden" inert={!inspectorOpen} aria-hidden={!inspectorOpen}>
            <aside id={contextId} aria-label={t("workspace.market.context")} className="h-full w-80 overflow-y-auto overscroll-contain border-l bg-card p-4">
              {inspector}
            </aside>
          </div>
        </div>
        <Sheet open={historyOpen} onOpenChange={setHistoryOpen}>
          <SheetContent side="left" className="gap-0 overflow-hidden bg-background data-[state=open]:duration-220 data-[state=closed]:duration-160"
            onCloseAutoFocus={(event) => {
              event.preventDefault();
              historyButton.current?.focus();
            }}>
            <SheetHeader className="border-b px-4 py-4">
              <SheetTitle>{t("workspace.chat.conversations")}</SheetTitle>
              <SheetDescription className="sr-only">{t("workspace.chat.sidebarDescription")}</SheetDescription>
            </SheetHeader>
            {history}
          </SheetContent>
        </Sheet>
        <Sheet open={inspectorSheet} onOpenChange={setInspectorSheet}>
          <SheetContent side="right"
            className="w-[min(95vw,25rem)] gap-0 overflow-hidden bg-card data-[state=open]:duration-220 data-[state=closed]:duration-160"
            onCloseAutoFocus={(event) => {
              event.preventDefault();
              contextButton.current?.focus();
              const target = queuedEvidence.current;
              queuedEvidence.current = null;
              if (target) setEvidence(target);
            }}>
            <SheetHeader className="border-b px-4 py-4">
              <SheetTitle>{t("workspace.market.context")}</SheetTitle>
              <SheetDescription className="sr-only">{t("workspace.market.contextDescription")}</SheetDescription>
            </SheetHeader>
            <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-4">{inspector}</div>
          </SheetContent>
        </Sheet>
        <EvidenceDialog sessionId={session.id} target={evidence} onTargetChange={setEvidence} />
      </div>
    </>
  );
}

export function TradingWorkspace({ sessionId, initialChat }: { sessionId?: string; initialChat?: string }) {
  const { dashboard, events, refresh, problem, loading } = useMarket(sessionId);
  if (dashboard) {
    return (
      <SessionWorkspace key={dashboard.session.id} dashboard={dashboard} events={events} refresh={refresh}
        problem={problem} initialChat={initialChat} />
    );
  }
  return (
    <>
      <SiteNav current="chat" session={sessionId} />
      {loading ? (
        <main className="mx-auto grid max-w-2xl gap-5 px-5 py-16" aria-busy="true" aria-label={t("workspace.loading")}>
          <Skeleton className="h-8 w-48" /><Skeleton className="h-6 w-72 max-w-full" /><Skeleton className="h-24" />
        </main>
      ) : (
        <main className="mx-auto grid min-h-[65vh] max-w-xl content-center px-5">
          <Card className="items-start gap-3 p-6 shadow-none sm:p-8">
            <h1 className="text-xl font-semibold">{t("workspace.noSession")}</h1>
            <p className="text-sm text-muted-foreground">{problem ?? t("workspace.noSessionGuidance")}</p>
            <div className="flex flex-wrap gap-2">
              <Button onClick={() => void refresh()}>{t("workspace.chat.tryAgain")}</Button>
              <Button asChild variant="outline"><Link href="/docs">{t("workspace.setupGuide")}</Link></Button>
            </div>
          </Card>
        </main>
      )}
    </>
  );
}
