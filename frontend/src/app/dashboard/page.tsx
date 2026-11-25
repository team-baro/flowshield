import type { Metadata } from "next";
import { DashboardView } from "@/dashboard-view";
import { parseSessionId } from "@/types";

export const metadata: Metadata = { title: "Dashboard" };

export default async function DashboardPage({ searchParams }: {
  searchParams: Promise<{ session?: string | string[]; view?: string | string[] }>;
}) {
  const { session, view } = await searchParams;
  const requested = parseSessionId(session);
  const section = view === "strategies" || view === "ledger" ? view : "overview";
  return <DashboardView key={requested} requested={requested} section={section} />;
}
