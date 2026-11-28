import { notFound } from "next/navigation";
import { RunView } from "@/runs/run-view";
import { parseSessionId } from "@/types";

export default async function RunPage({ params }: { params: Promise<{ id: string }> }) {
  const id = parseSessionId((await params).id);
  if (!id) notFound();
  return <RunView key={id} id={id} view="chat" />;
}
