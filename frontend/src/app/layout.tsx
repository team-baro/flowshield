import { locale, t } from "@/i18n";
import type { Metadata } from "next";
import { connection } from "next/server";
import type { ReactNode } from "react";
import { SwitchMotionProvider } from "@/site-switch";

import "@fontsource-variable/geist";
import "@fontsource-variable/geist-mono";
import "../index.css";

export const metadata: Metadata = {
  title: { default: t("app.name"), template: t("app.titleTemplate") },
  description: t("app.description"),
  icons: {
    icon: { url: "/brand/flowshield-mark.svg", type: "image/svg+xml", sizes: "any" },
    apple: { url: "/apple-icon.png", type: "image/png", sizes: "180x180" },
  },
};

export default async function RootLayout({ children }: { children: ReactNode }) {
  await connection();
  return (
    <html lang={locale}>
      <body><SwitchMotionProvider>{children}</SwitchMotionProvider></body>
    </html>
  );
}
