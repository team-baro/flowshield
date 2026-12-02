"use client";

import { t } from "@/i18n";
import { useEffect, useState, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import {
  Select,
  SelectTrigger,
  SelectValue,
  SelectContent,
  SelectItem,
  SelectGroup,
  SelectLabel,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { fetchJson, parseSessionId } from "@/types";
import { label, type RunInfo } from "./types";

function destination(id: string, modern: boolean, dashboard: boolean) {
  const value = encodeURIComponent(id);
  if (dashboard) return "/dashboard?" + (modern ? "run=" : "session=") + value;
  return (modern ? "/runs/" : "/sessions/") + value;
}

export function preferredRun(items: RunInfo[]) {
  const selected =
    items.find((item) => item.source === "live" && item.status === "RUNNING") ??
    items.find((item) => item.id === "market-replay") ??
    items[0];
  return parseSessionId(selected?.id);
}

export function PreferRun({ children, dashboard = false }: { children: ReactNode; dashboard?: boolean }) {
  const router = useRouter();
  const [legacy, setLegacy] = useState(false);
  useEffect(() => {
    const request = new AbortController();
    fetchJson<{ items: RunInfo[] }>("/api/v3/sessions", { signal: request.signal })
      .then(({ items }) => {
        if (request.signal.aborted) return;
        const id = preferredRun(items);
        if (id) router.replace(destination(id, true, dashboard));
        else setLegacy(true);
      })
      .catch(() => {
        if (!request.signal.aborted) setLegacy(true);
      });
    return () => request.abort();
  }, [router, dashboard]);
  if (legacy) return children;
  return (
    <div className="mx-auto max-w-2xl px-4 pt-[40dvh]" role="status" aria-label={t("runs.directory.opening")}>
      <Skeleton className="mx-auto h-8 w-44" />
      <Skeleton className="mt-6 h-14 w-full" />
    </div>
  );
}

export function MarketPicker({
  id,
  modern = false,
  dashboard = false,
}: {
  id?: string;
  modern?: boolean;
  dashboard?: boolean;
}) {
  const router = useRouter();
  const [runs, setRuns] = useState<RunInfo[]>([]);
  const [legacy, setLegacy] = useState<{ id: string }[]>([]);
  const [opened, setOpened] = useState(false);
  useEffect(() => {
    if (!opened) return;
    const request = new AbortController();
    const options = { signal: request.signal };
    fetchJson<{ items: RunInfo[] }>("/api/v3/sessions", options)
      .then((data) => setRuns(data.items))
      .catch(() => {});
    fetchJson<{ items: { id: string }[] }>("/api/sessions", options)
      .then((data) => setLegacy(data.items))
      .catch(() => {});
    return () => request.abort();
  }, [opened]);
  const value = (modern ? "run/" : "legacy/") + (id ?? "");
  return (
    <div className="grid min-w-0 gap-2">
      <span className="text-xs font-medium text-muted-foreground">{t("runs.directory.session")}</span>
      <Select
        value={value}
        onOpenChange={setOpened}
        onValueChange={(next) => {
          const [kind, selected] = next.split("/");
          if (parseSessionId(selected)) router.push(destination(selected, kind === "run", dashboard));
        }}
      >
        <SelectTrigger className="w-full" aria-label={t("runs.directory.session")}>
          <SelectValue>
            <span className="truncate">{id ?? t("runs.directory.latest")}</span>
          </SelectValue>
        </SelectTrigger>
        <SelectContent position="popper" className="max-w-[min(22rem,92vw)]">
          {Boolean(runs.length) && (
            <SelectGroup>
              <SelectLabel>{t("runs.directory.majorMarkets")}</SelectLabel>
              {runs.map((run) => (
                <SelectItem key={run.id} value={"run/" + run.id}>
                  {t("runs.directory.option", { id: run.id, mode: label(run.mode) })}
                </SelectItem>
              ))}
            </SelectGroup>
          )}
          {Boolean(legacy.length) && (
            <SelectGroup>
              <SelectLabel>{t("runs.directory.hskMarket")}</SelectLabel>
              {legacy.map((item) => (
                <SelectItem key={item.id} value={"legacy/" + item.id}>
                  {item.id}
                </SelectItem>
              ))}
            </SelectGroup>
          )}
        </SelectContent>
      </Select>
    </div>
  );
}
