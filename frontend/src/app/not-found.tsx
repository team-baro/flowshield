import Link from "next/link";
import { Button } from "@/components/ui/button";
import { SiteNav } from "@/site-nav";

export default function NotFound() {
  return (
    <>
      <SiteNav current="chat" />
      <main className="mx-auto grid min-h-[65vh] max-w-xl content-center justify-items-start gap-3 px-6">
        <h1 className="text-3xl font-semibold tracking-tight">Page not found</h1>
        <p className="text-muted-foreground">Open the workspace to return to your market session.</p>
        <Button asChild><Link href="/">Open workspace</Link></Button>
      </main>
    </>
  );
}
