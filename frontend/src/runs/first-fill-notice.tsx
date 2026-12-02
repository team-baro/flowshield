"use client";

import { Bell, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { locale, t } from "@/i18n";
import { fetchJson } from "@/types";
import { label, runApi } from "./types";

type Notice = {
  display_key: string;
  event_id: number;
  at_ms: number;
  session: string;
  plan_id: string;
  asset: string;
  policy: string;
  delay_seconds: number;
  quantity: string;
  settled_pnl: string;
  net_after_reserve: string;
};

function wasShown(key: string) {
  try { return localStorage.getItem(key) === "1"; } catch { return false; }
}

function remember(key: string) {
  try { localStorage.setItem(key, "1"); } catch { /* Server receipts also deduplicate the event. */ }
}

function signed(value: string) {
  return value.startsWith("-") ? value : "+" + value;
}

const stamp = new Intl.DateTimeFormat(locale, { timeZone: "UTC", dateStyle: "medium", timeStyle: "medium" });

export function FirstFillNotice({ id }: { id: string }) {
  const [notice, setNotice] = useState<Notice | null>(null);
  const [display, setDisplay] = useState(false);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const delivery = useRef("");
  const base = runApi(id) + "/notifications";
  useEffect(() => {
    if (notice) return;
    if (!delivery.current) delivery.current = crypto.randomUUID().replaceAll("-", "");
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      let done = false;
      try {
        const claim = () => fetchJson<{ notification: Notice | null; done: boolean }>(base + "/claim", {
          method: "POST", signal: controller.signal, headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ delivery: delivery.current }),
        });
        // On a visitor's first visit the gateway establishes its HttpOnly cookie.
        // Serialize this request across tabs before competing for the same lease.
        const result = navigator.locks ? await navigator.locks.request("flowshield-notifications", { signal: controller.signal }, claim) : await claim();
        if (controller.signal.aborted) return;
        setFailed(false);
        done = result.done || Boolean(result.notification);
        if (result.notification) {
          setDisplay(!wasShown("flowshield-first-fill/" + result.notification.display_key));
          setNotice(result.notification);
        }
      } catch {
        if (!controller.signal.aborted) setFailed(true);
      }
      if (!controller.signal.aborted && !done) timer = setTimeout(() => void poll(), 15000);
    }
    void poll();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [base, notice, attempt]);

  useEffect(() => {
    if (!notice) return;
    const event = notice;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    // Acknowledge from an effect after React commits the notification to the page.
    // A lost ACK must not announce the same settlement after navigation or reload.
    remember("flowshield-first-fill/" + event.display_key);
    async function receive() {
      try {
        await fetchJson(base + "/ack", {
          method: "POST", signal: controller.signal, headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ delivery: delivery.current, event_id: event.event_id }),
        });
        if (!controller.signal.aborted) setFailed(false);
      } catch {
        if (controller.signal.aborted) return;
        setFailed(true);
        timer = setTimeout(() => {
          // Reacquire the lease if a competing tab recovered an expired delivery.
          setNotice(null);
          setDisplay(false);
          setAttempt((n) => n + 1);
        }, 15000);
      }
    }
    void receive();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [base, notice, attempt]);

  return (
    <>
      {notice && display && (
        <Card className="gap-2 p-4 shadow-none sm:p-5">
          <div className="flex items-start gap-3">
            <Bell aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
            <div role="status" className="min-w-0 flex-1 text-sm">
              <h2 className="font-semibold">{t("runs.notice.title")}</h2>
              <p className="mt-1">{t("runs.notice.scenario", {
                asset: notice.asset, policy: label(notice.policy), delay: notice.delay_seconds, quantity: notice.quantity,
              })}</p>
              <p className="mt-1 break-words">{t(Number(notice.settled_pnl) < 0 ? "runs.notice.loss" : "runs.notice.pnl",
                { value: signed(notice.settled_pnl) })}{" "}
                {t("runs.notice.afterReserve", { value: signed(notice.net_after_reserve) })}</p>
              <p className="mt-1 text-xs text-muted-foreground">{t("runs.format.utcTime", { time: stamp.format(notice.at_ms) })}</p>
            </div>
            <Button variant="ghost" size="icon-sm" aria-label={t("runs.notice.dismiss")} onClick={() => setDisplay(false)}>
              <X aria-hidden="true" />
            </Button>
          </div>
          <Button variant="link" size="sm" asChild className="ml-7 h-auto w-fit p-0">
            <Link href={"/dashboard?run=" + encodeURIComponent(notice.session) + "&view=ledger&plan=" + encodeURIComponent(notice.plan_id)}>
              {t("runs.notice.open", { id: notice.event_id })}
            </Link>
          </Button>
        </Card>
      )}
      {failed && (
        <p className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          {t(notice ? "runs.notice.receiptRetry" : "runs.notice.checkRetry")}
          <Button variant="link" size="sm" className="h-auto p-0 text-xs" onClick={() => setAttempt((n) => n + 1)}>{t("runs.retry")}</Button>
        </p>
      )}
    </>
  );
}
