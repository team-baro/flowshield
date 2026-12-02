"use client";

import { t } from "@/i18n";
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, fetchJson, sessionPath, type Dashboard, type LedgerEvent } from "./types";

export function useMarket(requested?: string) {
  const [dashboard, setDashboard] = useState<Dashboard>();
  const [events, setEvents] = useState<LedgerEvent[]>([]);
  const [problem, setProblem] = useState<string>();
  const [loading, setLoading] = useState(true);
  const currentRequest = useRef<AbortController | null>(null);

  const refresh = useCallback(async () => {
    currentRequest.current?.abort();
    const controller = new AbortController();
    currentRequest.current = controller;
    try {
      const next = await fetchJson<Dashboard>(requested ? sessionPath(requested) : "/api/sessions/latest",
        { signal: controller.signal });
      if (controller.signal.aborted) return;
      setDashboard(next);
      const result = await fetchJson<{ items: LedgerEvent[] }>(sessionPath(next.session.id) + "/events?limit=100",
        { signal: controller.signal });
      if (controller.signal.aborted) return;
      setEvents(result.items);
      setProblem(undefined);
    } catch (error) {
      if (controller.signal.aborted) return;
      setProblem(error instanceof ApiError ? error.message : t("workspace.market.connectionError"));
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }, [requested]);

  const sessionStatus = dashboard?.session.status;
  useEffect(() => {
    void refresh();
    return () => currentRequest.current?.abort();
  }, [refresh]);

  useEffect(() => {
    if (sessionStatus && sessionStatus !== "RUNNING") return;
    const timer = window.setInterval(() => {
      if (!document.hidden) void refresh();
    }, 5000);
    return () => window.clearInterval(timer);
  }, [refresh, sessionStatus]);

  return { dashboard, events, problem, loading, refresh };
}
