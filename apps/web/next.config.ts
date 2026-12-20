import type { NextConfig } from "next";
import { MOVED_PAGES } from "./lib/navigation";

const nextConfig: NextConfig = {
  // Keeps generated agent instruction files out of the repository.
  agentRules: false,
  experimental: { agentUpgrade: false },
  devIndicators: false,
  redirects: async () => MOVED_PAGES.map(([source, destination]) => ({ source, destination, permanent: false })),
  turbopack: {
    rules: {
      "*.css": { loaders: ["@tailwindcss/turbopack"], as: "*.css" },
    },
  },
};

export default nextConfig;
