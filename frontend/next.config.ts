import type { NextConfig } from "next";

const config: NextConfig = {
  agentRules: false,
  poweredByHeader: false,
  productionBrowserSourceMaps: false,
  outputFileTracingIncludes: {
    "/docs": ["./content/docs/*/*.md"],
    "/docs/*": ["./content/docs/*/*.md"],
  },
};

export default config;
