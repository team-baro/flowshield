import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { DocsArticle } from "@/docs/article";
import { findGuide } from "@/docs/guides";
import { parseSessionId } from "@/types";

type GuidePageProps = {
  params: Promise<{ slug: string }>;
  searchParams: Promise<{ session?: string | string[]; run?: string | string[] }>;
};

export async function generateMetadata({ params }: GuidePageProps): Promise<Metadata> {
  const { slug } = await params;
  const guide = slug === "overview" ? undefined : findGuide(slug);
  if (!guide) notFound();
  return { title: guide.title, description: guide.description };
}

export default async function GuidePage({ params, searchParams }: GuidePageProps) {
  const [{ slug }, { session, run }] = await Promise.all([params, searchParams]);
  if (slug === "overview") notFound();
  return <DocsArticle slug={slug} session={parseSessionId(session)} run={parseSessionId(run)} />;
}
