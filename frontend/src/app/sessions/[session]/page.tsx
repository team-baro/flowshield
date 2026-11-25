import { TradingWorkspace } from "@/trading-workspace";

export default async function SessionPage({ params, searchParams }: {
  params: Promise<{ session: string }>;
  searchParams: Promise<{ chat?: string }>;
}) {
  const [{ session }, { chat }] = await Promise.all([params, searchParams]);
  return <TradingWorkspace key={session} sessionId={session} initialChat={chat} />;
}
