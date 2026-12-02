"use client";

import { t } from "@/i18n";
import { useCallback, useEffect, useRef, useState } from "react";
import { fetchJson, sessionPath, type Conversation, type ConversationDetail } from "./types";

interface Attempt {
  text: string;
  requestId: string;
  conversation: string | null;
}

type SendPhase = "opening" | "answering" | "retrying";
type PendingAttempt = Attempt & { phase: SendPhase };

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : t("workspace.chat.loadError");
}

function remember(id: string | null) {
  const url = new URL(window.location.href);
  if (id) url.searchParams.set("chat", id);
  else url.searchParams.delete("chat");
  window.history.replaceState(window.history.state, "", url);
}

function keepLoadedHistory(current: ConversationDetail | undefined, next: ConversationDetail) {
  if (current?.conversation.id !== next.conversation.id || !next.next_before ||
      !current.messages.length || !next.messages.length) return next;
  const firstUpdated = next.messages[0].id;
  const overlap = current.messages.findIndex((message) => message.id === firstUpdated);
  if (overlap <= 0) return next;
  return { ...next, messages: [...current.messages.slice(0, overlap), ...next.messages], next_before: current.next_before };
}

export function useWorkspaceChat(sessionId: string, initialChat?: string) {
  const [items, setItems] = useState<Conversation[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<ConversationDetail>();
  const [loading, setLoading] = useState(false);
  const [loadingOlder, setLoadingOlder] = useState(false);
  const [sending, setSending] = useState<PendingAttempt>();
  const [answeredRequestId, setAnsweredRequestId] = useState<string>();
  const [failed, setFailed] = useState<Attempt>();
  const [problem, setProblem] = useState<string>();
  const activeId = useRef<string | null>(null);
  const activeSend = useRef<AbortController | null>(null);
  const activeLoad = useRef<AbortController | null>(null);
  const activeOlder = useRef<AbortController | null>(null);
  const entryChat = useRef(initialChat);
  const path = sessionPath(sessionId) + "/conversations";

  const load = useCallback(async (id: string, keep = false) => {
    activeLoad.current?.abort();
    activeOlder.current?.abort();
    setLoadingOlder(false);
    const request = new AbortController();
    activeLoad.current = request;
    if (!keep) {
      setDetail(undefined);
      setLoading(true);
    }
    setProblem(undefined);
    try {
      const next = await fetchJson<ConversationDetail>(path + "/" + encodeURIComponent(id), { signal: request.signal });
      if (!request.signal.aborted && activeId.current === id) {
        setDetail((previous) => keep ? keepLoadedHistory(previous, next) : next);
      }
    } catch (error) {
      if (!request.signal.aborted && activeId.current === id) setProblem(errorMessage(error));
    } finally {
      if (!request.signal.aborted) setLoading(false);
    }
  }, [path]);

  const select = useCallback((id: string | null) => {
    if (activeSend.current) return;
    activeLoad.current?.abort();
    activeOlder.current?.abort();
    activeId.current = id;
    setSelected(id);
    setDetail(undefined);
    setLoading(false);
    setLoadingOlder(false);
    setProblem(undefined);
    setFailed(undefined);
    setAnsweredRequestId(undefined);
    remember(id);
    if (id) void load(id);
  }, [load]);

  useEffect(() => {
    const request = new AbortController();
    const chat = entryChat.current;
    if (chat && /^[a-zA-Z0-9_-]{1,80}$/.test(chat)) select(chat);
    void fetchJson<{ items: Conversation[] }>(path, { signal: request.signal })
      .then((result) => {
        if (!request.signal.aborted) setItems(result.items);
      })
      .catch((error: unknown) => {
        if (!request.signal.aborted) setProblem(errorMessage(error));
      });
    return () => {
      request.abort();
      activeLoad.current?.abort();
      activeOlder.current?.abort();
      activeSend.current?.abort();
    };
  }, [path, select]);

  const upsert = useCallback((next: Conversation) => {
    setItems((previous) => [next, ...previous.filter((item) => item.id !== next.id)]
      .sort((left, right) => right.updated_ms - left.updated_ms));
  }, []);

  async function loadOlder() {
    if (!detail?.next_before || activeOlder.current) return;
    const request = new AbortController();
    const id = detail.conversation.id;
    activeOlder.current = request;
    setLoadingOlder(true);
    try {
      const previous = await fetchJson<ConversationDetail>(
        path + "/" + encodeURIComponent(id) + "?before=" + detail.next_before, { signal: request.signal });
      if (!request.signal.aborted && activeId.current === id) {
        setDetail((current) => current?.conversation.id === id
          ? { ...current, messages: [...previous.messages, ...current.messages], next_before: previous.next_before }
          : current);
      }
    } catch (error) {
      if (!request.signal.aborted) setProblem(errorMessage(error));
    } finally {
      if (activeOlder.current === request) activeOlder.current = null;
      if (!request.signal.aborted) setLoadingOlder(false);
    }
  }

  async function submit(text: string, retry?: Attempt) {
    const value = text.trim();
    if (!value || value.length > 500 || activeSend.current || loading) return;
    activeLoad.current?.abort();
    const request = new AbortController();
    activeSend.current = request;
    const attempt: Attempt = retry ?? { text: value, requestId: crypto.randomUUID(), conversation: activeId.current };
    const answerPhase = retry ? "retrying" : "answering";
    setFailed(undefined);
    setProblem(undefined);
    setAnsweredRequestId(undefined);
    setSending({ ...attempt, phase: attempt.conversation ? answerPhase : "opening" });
    try {
      if (!attempt.conversation) {
        const thread = await fetchJson<Conversation>(path, {
          method: "POST", headers: { "Content-Type": "application/json" }, body: "{}", signal: request.signal,
        });
        if (request.signal.aborted) return;
        attempt.conversation = thread.id;
        activeId.current = thread.id;
        setSelected(thread.id);
        remember(thread.id);
        upsert(thread);
        setSending({ ...attempt, phase: answerPhase });
      }
      const next = await fetchJson<ConversationDetail>(path + "/" + encodeURIComponent(attempt.conversation) + "/messages", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: attempt.text, request_id: attempt.requestId }),
        signal: request.signal,
      });
      if (!request.signal.aborted) {
        setDetail((previous) => keepLoadedHistory(previous, next));
        setAnsweredRequestId(attempt.requestId);
        upsert(next.conversation);
      }
    } catch (error) {
      if (!request.signal.aborted) {
        setProblem(errorMessage(error));
        setFailed(attempt);
      }
    } finally {
      if (activeSend.current === request) activeSend.current = null;
      if (!request.signal.aborted) setSending(undefined);
    }
  }

  return {
    items, selected, detail, loading, loadingOlder, sending, answeredRequestId, failed, problem, select, submit, loadOlder,
    reload: () => { if (activeId.current) void load(activeId.current, Boolean(detail)); },
    discardFailure: () => { setFailed(undefined); setProblem(undefined); },
  };
}
