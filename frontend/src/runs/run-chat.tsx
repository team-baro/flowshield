"use client";

import { t } from "@/i18n";
import { runs as english } from "@/i18n/en/runs";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { ArrowUp, ChartNoAxesCombined, CircleAlert, Gauge, LoaderCircle, ReceiptText, Wallet } from "lucide-react";
import { BrandLogo } from "@/components/brand-logo";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import { fetchJson } from "@/types";
import { useReplyReveal } from "@/use-reply-reveal";
import { label, runApi, sendJson, type RunMessage } from "./types";

// The server parses these English commands independently of the interface locale.
const prompts = [
  { title: t("runs.chat.prompt.positions"), text: english["runs.chat.command.positions"], icon: Wallet },
  { title: t("runs.chat.prompt.lastDecision"), text: english["runs.chat.command.lastDecision"], icon: CircleAlert },
  { title: t("runs.chat.prompt.compare"), text: english["runs.chat.command.compare"], icon: ChartNoAxesCombined },
  { title: t("runs.chat.prompt.funded"), text: english["runs.chat.command.funded"], icon: ReceiptText },
  { title: t("runs.chat.prompt.settings"), text: english["runs.chat.command.settings"], icon: Gauge },
];

function Reply({ text, animate }: { text: string; animate: boolean }) {
  const { shown, revealing } = useReplyReveal(text, animate);
  return (
    <p className="whitespace-pre-wrap text-[15px] leading-7 wrap-anywhere">
      <span className="sr-only">{text}</span>
      <span aria-hidden="true">{revealing ? text.slice(0, shown) : text}</span>
    </p>
  );
}

export function RunChat({ id, version, sessionError, refresh, onInteract }: {
  id?: string;
  version?: number;
  sessionError: string;
  refresh: () => void;
  onInteract: () => void;
}) {
  const path = id ? runApi(id) : undefined;
  const [messages, setMessages] = useState<RunMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState("");
  const [status, setStatus] = useState<"loading" | "ready" | "failed">("loading");
  const [error, setError] = useState("");
  const [pendingText, setPendingText] = useState("");
  const [animated, setAnimated] = useState(-1);
  const lock = useRef(false);
  const queued = useRef<string | null>(null);
  const scroll = useRef<HTMLDivElement>(null);
  const read = useCallback(
    async (signal?: AbortSignal) => {
      if (!path) return;
      setStatus("loading");
      try {
        const result = await fetchJson<{ messages: RunMessage[] }>(path + "/chat", { signal });
        if (signal?.aborted) return;
        setMessages(result.messages);
        setStatus("ready");
        setError("");
      } catch (cause) {
        if (signal?.aborted) return;
        setError(cause instanceof Error ? cause.message : t("runs.chat.unavailable"));
        setStatus("failed");
      }
    },
    [path],
  );

  useEffect(() => {
    const request = new AbortController();
    void read(request.signal);
    return () => request.abort();
  }, [read]);
  useEffect(() => {
    if (scroll.current) scroll.current.scrollTop = scroll.current.scrollHeight;
  }, [messages, pending]);

  const send = useCallback(async (trimmed: string, proposal?: string) => {
    if (!path) return;
    setPending(proposal ? t("runs.chat.applying") : t("runs.chat.reading"));
    setPendingText(proposal ? "" : trimmed);
    setError("");
    try {
      const reply = await sendJson<RunMessage>(
        path + (proposal ? "/confirm" : "/chat"),
        proposal ? { proposal } : { message: trimmed },
      );
      const next: RunMessage[] = proposal ? [] : [{ role: "user", text: trimmed }];
      next.push({ ...reply, role: "assistant" });
      setAnimated(messages.length + next.length - 1);
      setMessages((previous) => [
        ...previous.map((message) =>
          proposal && message.proposal?.id === proposal ? { ...message, proposal: null } : message,
        ),
        ...next,
      ]);
      if (proposal) refresh();
    } catch (cause) {
      if (!proposal) setDraft((current) => current || trimmed);
      setError(cause instanceof Error ? cause.message : t("runs.chat.failed"));
    } finally {
      lock.current = false;
      setPending("");
      setPendingText("");
    }
  }, [path, messages.length, refresh]);

  useEffect(() => {
    const text = queued.current;
    if (text === null) return;
    if (status === "failed" || sessionError) {
      queued.current = null;
      lock.current = false;
      setPending("");
      setPendingText("");
      setDraft((current) => current || text);
    } else if (path && status === "ready") {
      queued.current = null;
      void send(text);
    }
  }, [path, status, sessionError, send]);

  const disabled = Boolean(pending) || status === "failed" || Boolean(sessionError);
  function submit(text: string, proposal?: string) {
    const trimmed = text.trim();
    if (lock.current || disabled || (!trimmed && !proposal)) return;
    onInteract();
    lock.current = true;
    if (!proposal) setDraft("");
    if (!path || status !== "ready") {
      queued.current = trimmed;
      setPendingText(trimmed);
      setPending(t("runs.chat.opening"));
      return;
    }
    void send(trimmed, proposal);
  }
  const empty = !messages.length && !pending && !error;
  return (
    <main id="conversation" className="flex min-h-0 min-w-0 flex-1 flex-col bg-card">
      {!empty && (
        <div ref={scroll} className="min-h-0 flex-1 overflow-y-auto px-4 py-7">
          <div className="mx-auto grid max-w-2xl gap-7">
            {messages.map((message, index) =>
              message.role === "user" ? (
                <p
                  key={index}
                  className="ml-auto max-w-[86%] rounded-xl bg-muted px-4 py-2.5 text-[15px] whitespace-pre-wrap wrap-anywhere"
                >
                  {message.text}
                </p>
              ) : (
                <div key={index} className="grid grid-cols-[1.75rem_minmax(0,1fr)] gap-3">
                  <BrandLogo />
                  <div>
                    <p className="mb-1.5 text-sm font-semibold">{t("runs.chat.brand")}</p>
                    <Reply text={message.text} animate={index === animated} />
                    {id && /^Event [1-9][0-9]*\b/.test(message.text) && (
                      <Button asChild size="sm" variant="outline" className="mt-2">
                        <Link
                          href={
                            "/dashboard?run=" +
                            encodeURIComponent(id) +
                            "&view=ledger&event=" +
                            message.text.split(" ")[1]
                          }
                        >
                          {t("runs.chat.openLedger")}
                        </Link>
                      </Button>
                    )}
                    {message.proposal && (
                      <Card className="mt-3 gap-3 p-4 shadow-none">
                        <h3 className="text-sm font-semibold">{t("runs.chat.reviewChange")}</h3>
                        <dl className="divide-y">
                          {Object.entries(message.proposal.changes).map(([key, value]) => (
                            <div key={key} className="flex justify-between gap-4 py-2 text-sm">
                              <dt className="text-muted-foreground">{label(key)}</dt>
                              <dd>{Array.isArray(value) ? value.join(", ") : value}</dd>
                            </div>
                          ))}
                        </dl>
                        <Button
                          size="sm"
                          className="w-fit"
                          disabled={disabled || version !== message.proposal.version}
                          onClick={() => void submit("", message.proposal!.id)}
                        >
                          {version === undefined ? t("runs.chat.checkingVersion") : version === message.proposal.version
                            ? t("runs.chat.confirmChange")
                            : t("runs.chat.previousVersion")}
                        </Button>
                      </Card>
                    )}
                  </div>
                </div>
              ),
            )}
            {pendingText && (
              <p className="ml-auto max-w-[86%] rounded-xl bg-muted px-4 py-2.5 text-[15px]">{pendingText}</p>
            )}
            {(pending || status === "loading") && (
              <p role="status" className="flex items-center gap-2 text-sm text-muted-foreground">
                <LoaderCircle className="size-4 motion-safe:animate-spin" />
                {pending || t("runs.chat.opening")}
              </p>
            )}
            {error && (
              <div role="alert" className="grid justify-items-start gap-2 text-sm">
                <p>{error}</p>
                <Button size="sm" variant="outline" onClick={() => void read()}>
                  {t("runs.chat.reload")}
                </Button>
              </div>
            )}
          </div>
        </div>
      )}
      <footer
        className={cn(
          "px-4 sm:px-8",
          empty
            ? "flex min-h-0 flex-1 flex-col justify-center-safe overflow-y-auto pt-4 pb-[max(4.5rem,calc(1rem+env(safe-area-inset-bottom)))]"
            : "shrink-0 pt-2 pb-[max(0.85rem,env(safe-area-inset-bottom))] sm:pb-5",
        )}
      >
        {empty && (
          <header className="fs-enter mx-auto mb-6 w-full max-w-3xl text-center sm:mb-8">
            <h1 className="text-3xl font-semibold tracking-tight sm:text-[2rem]">{t("runs.chat.welcome")}</h1>
            <p className="mx-auto mt-2 text-base leading-6 text-muted-foreground md:text-lg md:leading-7">
              {t("runs.chat.intro")}
            </p>
          </header>
        )}
        <form
          className="mx-auto flex w-full max-w-2xl shrink-0 items-end gap-1 rounded-2xl border bg-card p-2 shadow-xs focus-within:ring-1 focus-within:ring-ring/30"
          onSubmit={(event) => {
            event.preventDefault();
            void submit(draft);
          }}
        >
          <Textarea
            rows={1}
            maxLength={500}
            aria-label={t("runs.chat.message")}
            placeholder={t("runs.chat.message")}
            value={draft}
            onChange={(event) => {
              onInteract();
              setDraft(event.target.value);
            }}
            onKeyDown={(event) => {
              if (
                event.key === "Enter" &&
                !event.shiftKey &&
                !event.nativeEvent.isComposing &&
                event.nativeEvent.keyCode !== 229
              ) {
                event.preventDefault();
                void submit(draft);
              }
            }}
            readOnly={Boolean(pending)}
            className="max-h-32 min-h-10 min-w-0 flex-1 resize-none rounded-lg border-0 px-2.5 py-2 text-base leading-6 shadow-none focus-visible:ring-0 md:text-base"
          />
          <Button
            type="submit"
            size="icon"
            aria-label={t("runs.chat.send")}
            disabled={disabled || !draft.trim()}
            className="fs-interactive mb-0.5 size-9 rounded-full"
          >
            <ArrowUp />
          </Button>
        </form>
        {empty && (
          <div
            aria-label={t("runs.chat.suggestions")}
            className="fs-enter-late mx-auto mt-3 flex max-w-2xl flex-wrap justify-center gap-1.5"
          >
            {prompts.map(({ title, text, icon: Icon }) => (
              <Button
                key={title}
                type="button"
                variant="outline"
                size="sm"
                className="fs-interactive h-8 rounded-full px-2.5 text-xs shadow-none"
                disabled={disabled}
                onClick={() => void submit(text)}
              >
                <Icon className="size-3.5 text-muted-foreground" />
                {title}
              </Button>
            ))}
          </div>
        )}
      </footer>
    </main>
  );
}
