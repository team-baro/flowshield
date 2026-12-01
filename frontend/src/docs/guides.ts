import { withSessionQuery } from "@/types";

export const guideGroups = ["Getting started", "Using FlowShield", "Shipping and verification"] as const;

interface GuideInfo {
  slug: string;
  label: string;
  title: string;
  description: string;
  group?: (typeof guideGroups)[number];
}

export const guides: readonly GuideInfo[] = [
  {
    slug: "overview", label: "Overview", title: "FlowShield documentation",
    description: "Follow one recorded BTC trade from its HSKSwap quote to the hedge and settled paper result.",
  },
  {
    slug: "hackathon-track", label: "Hackathon Track 1", title: "Hackathon Track 1",
    description: "Review Track 1 in three minutes using a recorded BTC trade, an ETH stop-loss and a confirmed size change.",
    group: "Getting started",
  },
  {
    slug: "quickstart", label: "Quickstart", title: "Quickstart",
    description: "Try the hosted recording, seed both local demos and collect a fresh market window.",
    group: "Getting started",
  },
  {
    slug: "dex-first-trading", label: "ETH and BTC runs", title: "ETH and BTC trading runs",
    description: "Price both directions, check costs and compare the AI selector with two independent controls.",
    group: "Using FlowShield",
  },
  {
    slug: "session-modes", label: "Session modes", title: "Session modes",
    description: "Choose a market source and see how a bounded paper run becomes a replay.",
    group: "Getting started",
  },
  {
    slug: "chat-controls", label: "Chat and risk controls", title: "Chat and risk controls",
    description: "Read venue inventory and settled P&L, then confirm and replay a change to the agent's limits.",
    group: "Using FlowShield",
  },
  {
    slug: "dashboard-evidence", label: "Dashboard and evidence", title: "Dashboard and evidence",
    description: "Inspect a source block, compare paper accounts and follow open exposure to the decision ledger.",
    group: "Using FlowShield",
  },
  {
    slug: "execution-boundary", label: "DEX execution", title: "DEX execution boundary",
    description: "Trace the private operator path and see which mainnet, local-chain and exchange artifacts are available.",
    group: "Shipping and verification",
  },
  {
    slug: "deployment-security", label: "Deployment and security", title: "Deployment and security",
    description: "Configure the gateway, run the bounded worker and keep the ledger and market recordings together.",
    group: "Shipping and verification",
  },
];

export function findGuide(slug: string) {
  return guides.find((guide) => guide.slug === slug);
}

export function docsHref(slug: string, session?: string, run?: string) {
  return withSessionQuery(slug === "overview" ? "/docs" : "/docs/" + slug, session, run);
}
