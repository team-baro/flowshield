import { RunView } from "@/runs/run-view";
import { TradingWorkspace } from "@/trading-workspace";

export default async function Page({ searchParams }: { searchParams: Promise<{ chat?: string; legacy?: string }> }) {
  const { chat, legacy } = await searchParams;
  if (chat || legacy === "1") return <TradingWorkspace initialChat={chat} />;
  return <RunView view="chat" />;
}
