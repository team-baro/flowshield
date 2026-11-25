"use client";

import { ArrowUp, ArrowUpRight, Check, CircleAlert, Clock3, Gauge, LineChart, LoaderCircle, Wallet, Waves } from "lucide-react";
import { useLayoutEffect, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import type { EvidenceTarget } from "./evidence-dialog";
import {
  fetchJson, numberLabel, POLICY_LABELS, sessionPath, timeLabel,
  type Account, type ConversationMessage, type Dashboard, type Proposal,
} from "./types";
import type { useWorkspaceChat } from "./use-workspace-chat";

type ChatState = ReturnType<typeof useWorkspaceChat>;
type DisplayMessage = Omit<ConversationMessage, "created_ms"> & { request_id?: string };
type MessageProps = {
  message: DisplayMessage;
  dashboard: Dashboard;
  onEvidence: (target: EvidenceTarget) => void;
  onApplied: () => void;
};

const replyLayout = "grid min-w-0 grid-cols-[1.75rem_minmax(0,1fr)] gap-2.5 sm:gap-3.5";

const pendingLabels: Record<NonNullable<ChatState["sending"]>["phase"], string> = {
  opening: "Opening conversation",
  answering: "Preparing reply",
  retrying: "Retrying reply",
};

const prompts = [
  { title: "Positions and P&L", prompt: "Show my positions and P&L", icon: Wallet },
  { title: "Explain a rejection", prompt: "Why was a trade rejected?", icon: CircleAlert },
  { title: "Compare strategies", prompt: "Compare strategies", icon: LineChart },
  { title: "Trading settings", prompt: "Show current trading settings", icon: Gauge },
];

const settingLabels: Record<string, string> = {
  notional: "Position size", trade_cooldown_seconds: "Trade cooldown", poll_seconds: "Market polling",
  max_loss: "Loss budget", enabled: "HSK trading",
};

function settingValue(key: string, value: unknown) {
  if (typeof value === "boolean") return value ? "Enabled" : "Disabled";
  return String(value) + (key.endsWith("seconds") ? " s" : " USDT");
}

function ProposalCard({ proposal, dashboard, onApplied }: {
  proposal: Proposal; dashboard: Dashboard; onApplied: () => void;
}) {
  const [version, setVersion] = useState<number>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const applied = version ?? proposal.applied_version;
  const stale = applied == null && (proposal.state === "stale" || dashboard.session.version !== proposal.version);

  async function confirm() {
    if (busy || stale || applied != null) return;
    setBusy(true);
    setError("");
    try {
      const result = await fetchJson<{ version: number }>(sessionPath(dashboard.session.id) + "/config/confirm", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ proposal: proposal.id }),
      });
      setVersion(result.version);
      onApplied();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not save trading settings.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="mt-4 gap-3 p-4 shadow-none sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold">Review settings change</h3>
        <Badge variant="outline">{applied != null ? "Applied" : stale ? "Expired" : "Awaiting confirmation"}</Badge>
      </div>
      <dl className="divide-y rounded-md border">
        {Object.entries(proposal.changes).map(([key, value]) => (
          <div className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-3 px-3 py-2 text-sm" key={key}>
            <dt className="text-muted-foreground">{settingLabels[key] ?? key}</dt>
            <dd className="font-medium tabular-nums">{settingValue(key, value)}</dd>
          </div>
        ))}
      </dl>
      {applied != null ? (
        <p role="status" className="flex items-center gap-2 text-sm"><Check size={15} aria-hidden="true" /> Settings saved as v{applied}.</p>
      ) : stale ? (
        <p className="text-sm text-muted-foreground">A newer settings version exists. Ask for a fresh proposal.</p>
      ) : (
        <Button type="button" size="sm" className="w-fit" onClick={() => void confirm()} disabled={busy}>
          {busy ? "Saving..." : "Confirm change"}
        </Button>
      )}
      {error && <p role="alert" className="text-sm">{error}</p>}
    </Card>
  );
}

function PositionSnapshot({ account, timestamp, onEvidence }: {
  account: Account; timestamp: number | null; onEvidence: (target: EvidenceTarget) => void;
}) {
  return (
    <Card className="mt-4 gap-3 p-4 shadow-none sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold">Latest paper position</h3>
          <p className="mt-0.5 text-xs text-muted-foreground">
            {account.cost === "stress" ? "Stress costs" : "Base costs"} / {POLICY_LABELS[account.policy] ?? account.policy}
          </p>
        </div>
        <Button variant="ghost" size="sm" onClick={() => onEvidence({ kind: "account", account })}>Balances <ArrowUpRight aria-hidden="true" /></Button>
      </div>
      <dl className="grid grid-cols-3 gap-3 border-t pt-3 text-xs">
        {[
          { label: "Net P&L (USDT)", value: numberLabel(account.excess_pnl, 4, true) },
          { label: "HSKSwap (WHSK)", value: numberLabel(account.balances?.dex_base, 4) },
          { label: "Gate (HSK)", value: numberLabel(account.balances?.cex_base, 4) },
        ].map(({ label, value }) => (
          <div key={label} className="min-w-0">
            <dt className="text-muted-foreground">{label}</dt>
            <dd className="mt-1 break-all font-mono text-sm font-medium tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
      <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
        <Clock3 size={13} aria-hidden="true" />
        {timestamp ? "Last observation " + timeLabel(timestamp) + " KST" : "Waiting for a valid observation"}
      </p>
    </Card>
  );
}

function PendingReply({ phase }: { phase: NonNullable<ChatState["sending"]>["phase"] }) {
  return (
    <div role="status" className={cn(replyLayout, "mt-7 items-center text-sm text-muted-foreground")}>
      <span className="grid size-7 place-items-center">
        <LoaderCircle className="size-4 motion-safe:animate-spin" aria-hidden="true" />
      </span>
      <span>{pendingLabels[phase]}</span>
    </div>
  );
}

function AssistantMessage({ message, reveal, dashboard, onEvidence, onApplied }: MessageProps & { reveal: boolean }) {
  const { text } = message;
  const [shown, setShown] = useState(0);
  const revealing = reveal && shown < text.length;
  const account = message.kind === "positions"
    ? dashboard.accounts.find((item) => item.id === message.account_id)
    : undefined;

  useLayoutEffect(() => {
    if (!reveal || !text) return;
    const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
    if (motion.matches || document.hidden) {
      setShown(text.length);
      return;
    }

    let offset = 0;
    const segments = typeof Intl.Segmenter === "function"
      ? Array.from(new Intl.Segmenter().segment(text), ({ segment }) => segment)
      : Array.from(text);
    const ends = segments.map((segment) => {
      offset += segment.length;
      return offset;
    });
    const duration = Math.min(1600, Math.max(250, ends.length * 11));
    const start = performance.now();
    let frame: number;

    function revealFrame(now: number) {
      const progress = Math.min(1, (now - start) / duration);
      const index = Math.max(0, Math.floor(progress * ends.length) - 1);
      setShown(ends[index]);
      if (progress < 1) frame = requestAnimationFrame(revealFrame);
    }

    function finishIfNeeded() {
      if (motion.matches || document.hidden) {
        cancelAnimationFrame(frame);
        setShown(text.length);
      }
    }

    setShown(ends[0]);
    frame = requestAnimationFrame(revealFrame);
    motion.addEventListener("change", finishIfNeeded);
    document.addEventListener("visibilitychange", finishIfNeeded);
    return () => {
      cancelAnimationFrame(frame);
      motion.removeEventListener("change", finishIfNeeded);
      document.removeEventListener("visibilitychange", finishIfNeeded);
    };
  }, [reveal, text]);

  return (
    <li className={replyLayout}>
      <span className="grid size-7 place-items-center rounded-md border bg-card"><Waves size={15} aria-hidden="true" /></span>
      <div className="min-w-0">
        <p className="mb-1.5 text-sm font-semibold">FlowShield</p>
        <p className="text-[15px] leading-7 whitespace-pre-wrap wrap-anywhere">
          <span className="sr-only">{text}</span>
          <span aria-hidden="true" data-slot="reply-text" data-revealing={revealing || undefined}>
            {revealing ? text.slice(0, shown) : text}
          </span>
        </p>
        {!revealing && account && (
          <PositionSnapshot account={account} timestamp={dashboard.session.last_ms} onEvidence={onEvidence} />
        )}
        {!revealing && message.proposal && <ProposalCard proposal={message.proposal} dashboard={dashboard} onApplied={onApplied} />}
        {!revealing && Boolean(message.evidence?.length) && (
          <div className="mt-3 flex flex-wrap gap-1.5" aria-label="Supporting records">
            {message.evidence?.map(({ event, observation }, index) => (
              <span className="contents" key={String(event ?? observation ?? index)}>
                {event !== undefined && <Button variant="outline" size="xs"
                  onClick={() => onEvidence({ kind: "event", id: event })}>Event #{event}</Button>}
                {observation !== undefined && <Button variant="outline" size="xs"
                  onClick={() => onEvidence({ kind: "observation", id: observation })}>Observation #{observation}</Button>}
              </span>
            ))}
          </div>
        )}
      </div>
    </li>
  );
}

export function ChatPanel({ dashboard, chat, onEvidence, onApplied }: {
  dashboard: Dashboard;
  chat: ChatState;
  onEvidence: (target: EvidenceTarget) => void;
  onApplied: () => void;
}) {
  const [draft, setDraft] = useState("");
  const scroll = useRef<HTMLDivElement>(null);
  const transcript = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const composer = useRef<HTMLFormElement>(null);
  const centeredTop = useRef<number>(null);
  const docking = useRef<Animation>(null);
  const stickToLatest = useRef(true);
  const messages: DisplayMessage[] = chat.detail?.messages ?? [];
  const latest = messages.at(-1)?.id;
  const pending = chat.sending;
  const pendingId = pending?.requestId;
  const empty = !messages.length && !chat.loading && !chat.sending && !chat.failed && !chat.problem;
  const optimistic: DisplayMessage[] = pending && !messages.some((message) => message.request_id === pendingId)
    ? [{ id: pending.requestId, request_id: pending.requestId, role: "user", text: pending.text }]
    : [];

  useLayoutEffect(() => {
    if (pendingId) stickToLatest.current = true;
  }, [pendingId]);

  useLayoutEffect(() => {
    const list = scroll.current;
    if (list && stickToLatest.current) list.scrollTop = list.scrollHeight;
  }, [latest, pendingId, chat.selected, chat.problem]);

  useLayoutEffect(() => {
    const list = scroll.current;
    const content = transcript.current;
    if (!list || !content) return;
    const observer = new ResizeObserver(() => {
      if (stickToLatest.current) list.scrollTop = list.scrollHeight;
    });
    observer.observe(content);
    return () => observer.disconnect();
  }, [empty]);

  useLayoutEffect(() => () => { docking.current?.cancel(); }, []);

  useLayoutEffect(() => {
    const form = composer.current;
    if (!form) return;
    if (empty) {
      docking.current?.cancel();
      const measure = () => { centeredTop.current = form.getBoundingClientRect().top; };
      measure();
      window.addEventListener("resize", measure);
      return () => window.removeEventListener("resize", measure);
    }
    const from = centeredTop.current;
    centeredTop.current = null;
    if (from === null || !pendingId || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const distance = from - form.getBoundingClientRect().top;
    if (Math.abs(distance) < 1) return;
    docking.current = form.animate([{ transform: "translateY(" + distance + "px)" }, { transform: "none" }], {
      duration: 220,
      easing: "cubic-bezier(.2,.75,.25,1)",
    });
  }, [empty, pendingId]);

  function send(text: string, focus = false) {
    if (!text.trim() || chat.sending || chat.loading) return;
    if (empty && composer.current) centeredTop.current = composer.current.getBoundingClientRect().top;
    if (focus) input.current?.focus({ preventScroll: true });
    setDraft("");
    void chat.submit(text);
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    send(draft);
  }

  function handleKey(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing && event.nativeEvent.keyCode !== 229) {
      event.preventDefault();
      send(draft);
    }
  }

  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col bg-card">
      {!empty && (
        <div ref={scroll} className="min-h-0 flex-1 overflow-y-auto overscroll-contain" aria-label="Conversation history"
          onScroll={(event) => {
            const list = event.currentTarget;
            stickToLatest.current = list.scrollHeight - list.clientHeight - list.scrollTop < 72;
          }}>
          <div ref={transcript} className="mx-auto w-full max-w-3xl px-4 py-7 sm:px-9 sm:py-9">
            {chat.loading ? (
              <div className="grid gap-3" role="status" aria-label="Loading conversation">
                <Skeleton className="ml-auto h-9 w-44" /><Skeleton className="mt-4 h-4 w-3/4" /><Skeleton className="h-4 w-2/3" />
              </div>
            ) : (
              <>
                {chat.detail?.next_before && (
                  <Button size="sm" variant="ghost" className="mx-auto mb-5 flex"
                    onClick={() => void chat.loadOlder()} disabled={chat.loadingOlder}>
                    {chat.loadingOlder ? "Loading..." : "Load earlier messages"}
                  </Button>
                )}
                <ol role="log" aria-label="Conversation" aria-live="polite" className="grid gap-7">
                  {[...messages, ...optimistic].map((message) => {
                    const key = message.request_id ? message.role + ":" + message.request_id : message.id;
                    if (message.role === "user") {
                      return (
                        <li key={key} className={cn("flex justify-end", message.request_id === pendingId && pendingId && "fs-enter")}>
                          <p className="max-w-[92%] rounded-xl bg-muted px-4 py-2.5 text-[15px] leading-6 whitespace-pre-wrap wrap-anywhere sm:max-w-[80%]">
                            {message.text}
                          </p>
                        </li>
                      );
                    }
                    return (
                      <AssistantMessage key={key} message={message}
                        reveal={Boolean(message.request_id && message.request_id === chat.answeredRequestId)}
                        dashboard={dashboard} onEvidence={onEvidence} onApplied={onApplied} />
                    );
                  })}
                </ol>
                {pending && <PendingReply phase={pending.phase} />}
              </>
            )}
            {chat.problem && (
              <Card role="alert" className="mt-5 gap-2 p-4 text-sm shadow-none">
                <p>{chat.problem}</p>
                {chat.failed && (
                  <>
                    <p className="wrap-anywhere text-muted-foreground">{chat.failed.text}</p>
                    <div className="flex flex-wrap gap-2">
                      <Button variant="outline" size="sm" onClick={() => chat.failed && void chat.submit(chat.failed.text, chat.failed)}>Retry</Button>
                      <Button variant="ghost" size="sm" onClick={() => {
                        if (chat.failed) setDraft(chat.failed.text);
                        chat.discardFailure();
                        input.current?.focus();
                      }}>Edit message</Button>
                    </div>
                  </>
                )}
                {!chat.failed && chat.selected && <Button className="w-fit" variant="outline" size="sm" onClick={chat.reload}>Try again</Button>}
              </Card>
            )}
          </div>
        </div>
      )}
      <footer className={cn("relative z-10 px-4 sm:px-8",
        // Balance the 3.5rem header above the workspace to center the empty state in the viewport.
        empty ? "flex min-h-0 flex-1 flex-col justify-center-safe overflow-y-auto pt-4 pb-[max(4.5rem,calc(1rem+env(safe-area-inset-bottom)))]"
          : "shrink-0 pt-2 pb-[max(0.85rem,env(safe-area-inset-bottom))] sm:pb-5")}>
        {empty && (
          <header className="fs-enter mx-auto mb-6 w-full max-w-xl text-center sm:mb-8">
            <h1 className="text-3xl font-semibold tracking-tight sm:text-[2rem]">Ask FlowShield</h1>
            <p className="mx-auto mt-2 max-w-sm text-sm leading-6 text-muted-foreground">
              Explore HSK positions, trading decisions and their market evidence.
            </p>
          </header>
        )}
        <form ref={composer} onSubmit={submit}
          className="mx-auto flex w-full max-w-2xl shrink-0 items-end gap-1 rounded-2xl border bg-card p-2 shadow-xs focus-within:ring-1 focus-within:ring-ring/30">
          <Textarea ref={input} value={draft} onChange={(event) => setDraft(event.target.value)} onKeyDown={handleKey}
            aria-label="Message FlowShield" maxLength={500} rows={1} placeholder="Message FlowShield"
            className="max-h-32 min-h-10 min-w-0 flex-1 resize-none rounded-lg border-0 px-2.5 py-2 text-base leading-6 shadow-none focus-visible:outline-none focus-visible:ring-0 md:text-base" />
          {draft.length > 420 && <span className="self-end px-1 pb-2 text-xs text-muted-foreground tabular-nums">{draft.length}/500</span>}
          <Button type="submit" size="icon" className="fs-interactive mb-0.5 size-9 rounded-full"
            aria-label="Send message" disabled={!draft.trim() || Boolean(chat.sending) || chat.loading}>
            <ArrowUp aria-hidden="true" />
          </Button>
        </form>
        {empty && (
          <div className="fs-enter-late mx-auto mt-3 flex w-full max-w-2xl flex-wrap justify-center gap-1.5"
            aria-label="Suggested questions">
            {prompts.map(({ title, prompt, icon: Icon }) => (
              <Button key={title} type="button" variant="outline" size="sm"
                className="fs-interactive h-8 rounded-full px-2.5 text-xs shadow-none"
                onClick={(event) => send(prompt, event.detail === 0)}>
                <Icon className="size-3.5 text-muted-foreground" aria-hidden="true" /> {title}
              </Button>
            ))}
          </div>
        )}
      </footer>
    </div>
  );
}
