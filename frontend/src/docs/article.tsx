import { t } from "@/i18n";
import Link from "next/link";
import { ArrowLeft, ArrowRight, ChevronDown } from "lucide-react";
import { notFound } from "next/navigation";

import { Card } from "@/components/ui/card";
import { SiteNav } from "@/site-nav";
import { docsHref, guideGroupLabels, guideGroups, guides } from "./guides";
import { getDocument, type DocHeading } from "./markdown";

function GuideNav({ current, session, run }: { current: string; session?: string; run?: string }) {
  const overview = guides[0];
  const guideLink = (guide: (typeof guides)[number]) => (
    <Link href={docsHref(guide.slug, session, run)} aria-current={guide.slug === current ? "page" : undefined}
      className="block rounded-md px-3 py-2 text-sm leading-5 text-muted-foreground hover:bg-muted hover:text-foreground aria-[current=page]:bg-accent aria-[current=page]:font-medium aria-[current=page]:text-foreground">
      {guide.label}
    </Link>
  );

  return (
    <nav aria-label={t("docs.navigation")} className="grid gap-5">
      <div>{guideLink(overview)}</div>
      {guideGroups.map((group) => (
        <div key={group} className="grid gap-1.5">
          <h2 className="px-3 text-xs font-semibold text-foreground">{guideGroupLabels[group]}</h2>
          <ul>
            {guides.filter((guide) => guide.group === group).map((guide) => <li key={guide.slug}>{guideLink(guide)}</li>)}
          </ul>
        </div>
      ))}
    </nav>
  );
}

function SectionLinks({ headings }: { headings: DocHeading[] }) {
  return (
    <ul className="grid gap-0.5">
      {headings.map(({ id, label, depth }) => (
        <li key={id} className={depth === 3 ? "pl-3" : ""}>
          <a href={"#" + id} className="block rounded-md px-2.5 py-1.5 text-sm leading-5 text-muted-foreground hover:bg-muted hover:text-foreground">
            {label}
          </a>
        </li>
      ))}
    </ul>
  );
}

export async function DocsArticle({ slug, session, run }: { slug: string; session?: string; run?: string }) {
  const document = await getDocument(slug, session, run);
  if (!document) notFound();
  const { guide, content, headings } = document;
  const index = guides.indexOf(guide);
  const previous = guides[index - 1];
  const next = guides[index + 1];

  return (
    <>
      <SiteNav current="docs" currentHref={docsHref(guide.slug, session, run)} session={session} run={run} />
      <main className="mx-auto grid max-w-[90rem] items-start gap-5 px-4 pt-6 pb-16 sm:px-7 sm:pt-8 lg:grid-cols-[12rem_minmax(0,1fr)] lg:gap-10 xl:grid-cols-[13rem_minmax(0,1fr)_13rem] xl:gap-12">
        <aside className="fs-enter-late hidden lg:sticky lg:top-[4.75rem] lg:block lg:max-h-[calc(100dvh-5.5rem)] lg:overflow-y-auto lg:p-1">
          <GuideNav current={guide.slug} session={session} run={run} />
        </aside>

        <article className="fs-enter min-w-0 max-w-3xl">
          <details key={guide.slug} className="fs-disclosure group mb-5 rounded-lg border bg-card lg:hidden">
            <summary className="flex cursor-pointer list-none items-center justify-between gap-3 rounded-lg px-3.5 py-3 text-sm font-medium [&::-webkit-details-marker]:hidden">
              {t("docs.browse")} <ChevronDown className="size-4 transition-transform group-open:rotate-180 motion-reduce:transition-none" aria-hidden="true" />
            </summary>
            <div className="border-t px-2 py-3">
              <GuideNav current={guide.slug} session={session} run={run} />
            </div>
          </details>

          <header className="space-y-3 border-b pb-6">
            {guide.slug !== "overview" && (
              <nav aria-label={t("docs.breadcrumb")} className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
                <Link href={docsHref("overview", session, run)} className="rounded-sm hover:text-foreground hover:underline">{t("nav.docs")}</Link>
                <span aria-hidden="true">/</span>
                <span aria-current="page" className="text-foreground">{guide.label}</span>
              </nav>
            )}
            <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">{guide.title}</h1>
            <p className="max-w-[65ch] text-base leading-7 text-muted-foreground">{guide.description}</p>
          </header>

          <details key={guide.slug + "-sections"} className="fs-disclosure group mt-5 rounded-lg border bg-card xl:hidden">
            <summary className="flex cursor-pointer list-none items-center justify-between gap-3 rounded-lg px-3.5 py-3 text-sm font-medium [&::-webkit-details-marker]:hidden">
              {t("docs.onThisPage")} <ChevronDown className="size-4 transition-transform group-open:rotate-180 motion-reduce:transition-none" aria-hidden="true" />
            </summary>
            <nav aria-label={t("docs.sections")} className="border-t p-2">
              <SectionLinks headings={headings} />
            </nav>
          </details>

          <div className="fs-doc-content min-w-0 space-y-4 pt-6 text-sm leading-7 text-muted-foreground sm:text-base
            [&_h2]:mt-9 [&_h2]:scroll-mt-20 [&_h2]:text-xl [&_h2]:font-semibold [&_h2]:tracking-tight [&_h2]:text-foreground [&_h2:first-child]:mt-0
            [&_h3]:mt-6 [&_h3]:scroll-mt-20 [&_h3]:font-semibold [&_h3]:text-foreground
            [&_ol]:list-decimal [&_ol]:space-y-2 [&_ol]:pl-6 [&_ul]:list-disc [&_ul]:space-y-2 [&_ul]:pl-6
            [&_strong]:font-semibold [&_strong]:text-foreground
            [&_:not(pre)>code]:rounded [&_:not(pre)>code]:bg-muted [&_:not(pre)>code]:px-1.5 [&_:not(pre)>code]:py-0.5 [&_:not(pre)>code]:font-mono [&_:not(pre)>code]:text-[0.86em]">
            {content}
          </div>

          <nav aria-label={t("docs.adjacent")} className="mt-9 grid gap-3 border-t pt-6 sm:grid-cols-2">
            {previous && (
              <Card className="gap-0 p-0 shadow-none">
                <Link href={docsHref(previous.slug, session, run)} className="flex items-center gap-2 rounded-xl p-4 hover:bg-muted/70">
                  <ArrowLeft className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                  <span className="grid gap-1">
                    <span className="text-xs text-muted-foreground">{t("docs.previous")}</span>
                    <span className="text-sm font-medium">{previous.label}</span>
                  </span>
                </Link>
              </Card>
            )}
            {next && (
              <Card className="gap-0 p-0 shadow-none sm:col-start-2">
                <Link href={docsHref(next.slug, session, run)} className="flex items-center justify-between gap-2 rounded-xl p-4 hover:bg-muted/70">
                  <span className="grid gap-1">
                    <span className="text-xs text-muted-foreground">{t("docs.next")}</span>
                    <span className="text-sm font-medium">{next.label}</span>
                  </span>
                  <ArrowRight className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
                </Link>
              </Card>
            )}
          </nav>
        </article>

        <aside className="fs-enter-late sticky top-[4.75rem] hidden max-h-[calc(100dvh-5.5rem)] overflow-y-auto p-1 xl:block">
          <nav aria-label={t("docs.sections")} className="grid gap-2">
            <h2 className="px-2.5 text-sm font-semibold">{t("docs.onThisPage")}</h2>
            <SectionLinks headings={headings} />
          </nav>
        </aside>
      </main>
    </>
  );
}
