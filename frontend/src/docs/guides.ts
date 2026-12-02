import { t } from "@/i18n";
import { withSessionQuery } from "@/types";

export const guideGroups = ["gettingStarted", "usingFlowShield", "shipping"] as const;

export const guideGroupLabels = {
  gettingStarted: t("docs.group.gettingStarted"),
  usingFlowShield: t("docs.group.usingFlowShield"),
  shipping: t("docs.group.shipping"),
} as const;

interface GuideInfo {
  slug: string;
  label: string;
  title: string;
  description: string;
  group?: (typeof guideGroups)[number];
}

export const guides: readonly GuideInfo[] = [
  {
    slug: "overview", label: t("docs.guide.overview.label"), title: t("docs.guide.overview.title"),
    description: t("docs.guide.overview.description"),
  },
  {
    slug: "hackathon-track", label: t("docs.guide.hackathon.track.label"), title: t("docs.guide.hackathon.track.label"),
    description: t("docs.guide.hackathon.track.description"),
    group: "gettingStarted",
  },
  {
    slug: "quickstart", label: t("docs.guide.quickstart.label"), title: t("docs.guide.quickstart.label"),
    description: t("docs.guide.quickstart.description"),
    group: "gettingStarted",
  },
  {
    slug: "session-modes", label: t("docs.guide.session.modes.label"), title: t("docs.guide.session.modes.label"),
    description: t("docs.guide.session.modes.description"),
    group: "gettingStarted",
  },
  {
    slug: "dex-first-trading", label: t("docs.guide.dex.first.trading.label"), title: t("docs.guide.dex.first.trading.title"),
    description: t("docs.guide.dex.first.trading.description"),
    group: "usingFlowShield",
  },
  {
    slug: "chat-controls", label: t("docs.guide.chat.controls.label"), title: t("docs.guide.chat.controls.label"),
    description: t("docs.guide.chat.controls.description"),
    group: "usingFlowShield",
  },
  {
    slug: "dashboard-evidence", label: t("docs.guide.dashboard.evidence.label"), title: t("docs.guide.dashboard.evidence.label"),
    description: t("docs.guide.dashboard.evidence.description"),
    group: "usingFlowShield",
  },
  {
    slug: "execution-boundary", label: t("docs.guide.execution.boundary.label"), title: t("docs.guide.execution.boundary.title"),
    description: t("docs.guide.execution.boundary.description"),
    group: "shipping",
  },
  {
    slug: "funded-setup", label: t("docs.guide.funded.label"), title: t("docs.guide.funded.title"),
    description: t("docs.guide.funded.description"),
    group: "shipping",
  },
  {
    slug: "deployment-security", label: t("docs.guide.deployment.security.label"), title: t("docs.guide.deployment.security.label"),
    description: t("docs.guide.deployment.security.description"),
    group: "shipping",
  },
];

export function findGuide(slug: string) {
  return guides.find((guide) => guide.slug === slug);
}

export function docsHref(slug: string, session?: string, run?: string) {
  return withSessionQuery(slug === "overview" ? "/docs" : "/docs/" + slug, session, run);
}
