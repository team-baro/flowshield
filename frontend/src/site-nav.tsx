import Link from "next/link";
import { Waves } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "@/lib/utils";
import { SiteSwitch } from "./site-switch";
import { withSessionQuery } from "./types";

const pages = [
  { id: "chat", label: "Workspace" },
  { id: "dashboard", label: "Dashboard" },
  { id: "docs", label: "Docs" },
] as const;

export function SiteNav({ current, currentHref, session, run, sidebar, leading, trailing }: {
  current: (typeof pages)[number]["id"];
  currentHref?: string;
  session?: string;
  run?: string;
  sidebar?: boolean;
  leading?: ReactNode;
  trailing?: ReactNode;
}) {
  const workspace = run ? "/runs/" + encodeURIComponent(run) : session ? "/sessions/" + encodeURIComponent(session) : "/";
  const hrefs = { chat: workspace, dashboard: withSessionQuery("/dashboard", session, run), docs: withSessionQuery("/docs", session, run) };

  return (
    <header className="sticky top-0 z-30 h-14 shrink-0 border-b bg-background/95 backdrop-blur">
      <div className="grid h-full grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-1 px-2 sm:gap-3 sm:px-4 lg:px-5">
        <div className="flex min-w-0 items-center gap-1 sm:gap-2">
          {leading}
          <Link href={workspace} aria-label="FlowShield workspace"
            className={cn("shrink-0 items-center gap-2 rounded-md text-sm font-semibold tracking-tight",
              leading ? "hidden sm:inline-flex" : "inline-flex")}>
            <span className="grid size-7 place-items-center rounded-md bg-primary text-primary-foreground">
              <Waves size={15} strokeWidth={2.15} aria-hidden="true" />
            </span>
            <span className="hidden md:inline">FlowShield</span>
          </Link>
        </div>
        <SiteSwitch sidebar={sidebar} links={pages.map(({ id, label }) => ({
          label,
          href: id === current && currentHref ? currentHref : hrefs[id],
          active: id === current,
        }))} />
        <div className="flex min-w-0 items-center justify-end gap-1 sm:gap-2">{trailing}</div>
      </div>
    </header>
  );
}
