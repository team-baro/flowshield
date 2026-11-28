import type { Metadata } from "next";
import { DocsArticle } from "@/docs/article";
import { parseSessionId } from "@/types";

export const metadata: Metadata = {
  title: "Docs",
  description: "Run FlowShield, change paper trading settings in chat, and inspect the market evidence behind a decision.",
};

export default async function DocsPage({ searchParams }: {
  searchParams: Promise<{ session?: string | string[]; run?: string | string[] }>;
}) {
  const { session, run } = await searchParams;
  return <DocsArticle slug="overview" session={parseSessionId(session)} run={parseSessionId(run)} />;
}
