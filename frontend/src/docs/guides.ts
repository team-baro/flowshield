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
    description: "Run paper trading sessions, configure the agent in chat, and trace its decisions to market evidence.",
  },
  {
    slug: "quickstart", label: "Quickstart", title: "Quickstart",
    description: "Start FlowShield locally and follow a trade decision from the workspace to its observation.",
    group: "Getting started",
  },
  {
    slug: "session-modes", label: "Session modes", title: "Session modes",
    description: "Choose between synthetic data, recorded observations, and public-market paper trading.",
    group: "Getting started",
  },
  {
    slug: "chat-controls", label: "Chat and risk controls", title: "Chat and risk controls",
    description: "Ask why the agent acted and apply changes to paper settings through a confirmation.",
    group: "Using FlowShield",
  },
  {
    slug: "dashboard-evidence", label: "Dashboard and evidence", title: "Dashboard and evidence",
    description: "Compare strategies, inspect source quotes, and export a session for review.",
    group: "Using FlowShield",
  },
  {
    slug: "execution-boundary", label: "DEX execution", title: "DEX execution boundary",
    description: "Understand what the workspace simulates and what the guarded executor can verify.",
    group: "Shipping and verification",
  },
  {
    slug: "deployment-security", label: "Deployment and security", title: "Deployment and security",
    description: "Run a local production build or configure authenticated access for a hosted preview.",
    group: "Shipping and verification",
  },
  {
    slug: "hackathon-track", label: "Hackathon Track 1", title: "Hackathon Track 1",
    description: "Map the AI Agent Trading track to the demo, code, and evidence available for review.",
    group: "Shipping and verification",
  },
];

export function findGuide(slug: string) {
  return guides.find((guide) => guide.slug === slug);
}

export function docsHref(slug: string, session?: string) {
  return withSessionQuery(slug === "overview" ? "/docs" : "/docs/" + slug, session);
}
