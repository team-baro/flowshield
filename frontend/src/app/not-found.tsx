import { t } from "@/i18n";
import Link from "next/link";
import { Button } from "@/components/ui/button";
import { SiteNav } from "@/site-nav";

export default function NotFound() {
  return (
    <>
      <SiteNav current="chat" />
      <main className="mx-auto grid min-h-[65vh] max-w-xl content-center justify-items-start gap-3 px-6">
        <h1 className="text-3xl font-semibold tracking-tight">{t("notFound.title")}</h1>
        <p className="text-muted-foreground">{t("notFound.description")}</p>
        <Button asChild><Link href="/">{t("notFound.action")}</Link></Button>
      </main>
    </>
  );
}
