import type { Metadata } from "next";
import { connection } from "next/server";
import type { ReactNode } from "react";
import { SwitchMotionProvider } from "@/site-switch";

import "@fontsource-variable/geist";
import "@fontsource-variable/geist-mono";
import "../index.css";

export const metadata: Metadata = {
  title: { default: "FlowShield", template: "%s | FlowShield" },
  description: "A conversational workspace for HSK market signals and paper trading.",
};

export default async function RootLayout({ children }: { children: ReactNode }) {
  await connection();
  return (
    <html lang="en">
      <body><SwitchMotionProvider>{children}</SwitchMotionProvider></body>
    </html>
  );
}
