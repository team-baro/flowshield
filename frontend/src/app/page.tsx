import { TradingWorkspace } from "@/trading-workspace";

export default async function Page({ searchParams }: { searchParams: Promise<{ chat?: string }> }) {
  const { chat } = await searchParams;
  return <TradingWorkspace initialChat={chat} />;
}
