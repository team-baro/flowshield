import { t } from "@/i18n";
import { PreferRun } from "@/runs/run-directory";
import type { Metadata } from "next";
import { RunView } from "@/runs/run-view";
import { DashboardView } from "@/dashboard-view";
import { parseSessionId } from "@/types";

export const metadata: Metadata = { title: t("nav.dashboard") };

export default async function DashboardPage({ searchParams }: {
  searchParams: Promise<{ session?: string | string[]; view?: string | string[]; event?: string | string[]; run?: string | string[]; plan?: string | string[] }>;
}) {
  const { session, view, run, event, plan } = await searchParams;
  const runId = parseSessionId(run);
  const requested = parseSessionId(session);
  const section = view === "strategies" || view === "ledger" ? view : "overview";
  const initialEvent = typeof event === "string" && /^[1-9][0-9]{0,14}$/.test(event) ? Number(event) : undefined;
  const initialPlan = typeof plan === "string" && /^[0-9a-f]{32}$/.test(plan) ? plan : undefined;
  if (view === "live" || view === "testnet") return <RunView id={runId} legacySession={requested} view="dashboard" section={view} />;
  if (!requested && !runId && (view === "ledger" || view === "strategies" || view === "overview")) return <RunView view="dashboard" section={section} />;
  if (runId) return <RunView key={runId} id={runId} view="dashboard" section={section} initialEvent={initialEvent} initialPlan={initialPlan} />;
  if (!requested && !view) return <PreferRun dashboard><DashboardView /></PreferRun>;
  return <DashboardView key={requested} requested={requested} section={section} />;
}
