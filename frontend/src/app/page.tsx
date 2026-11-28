import { PreferRun } from "@/runs/run-directory";
import { TradingWorkspace } from "@/trading-workspace";

export default async function Page({ searchParams }: { searchParams: Promise<{ chat?: string }> }) {
  const { chat } = await searchParams;
  if (chat) return <TradingWorkspace initialChat={chat} />;
  return <PreferRun><TradingWorkspace /></PreferRun>;
}
