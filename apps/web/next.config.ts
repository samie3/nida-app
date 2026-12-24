import type { NextConfig } from "next";
import createNextIntlPlugin from "next-intl/plugin";

const withNextIntl = createNextIntlPlugin("./src/i18n/request.ts");

const securityHeaders = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(), geolocation=(), microphone=(self)" },
];

const nextConfig: NextConfig = {
  output: "standalone", // small Docker image
  poweredByHeader: false,
  async headers() {
    // Hashed build files (/_next/static) are already cached for a year by Next itself.
    // Icons rarely change: a day fresh, then served from cache while the browser re-checks (no flash, no stale week).
    const icons = [{ key: "Cache-Control", value: "public, max-age=86400, stale-while-revalidate=604800" }];
    return [
      { source: "/:path*", headers: securityHeaders },
      { source: "/icons/:file*", headers: icons },
      { source: "/icon.svg", headers: icons },
      { source: "/offline.html", headers: [{ key: "Cache-Control", value: "public, max-age=3600" }] },
      // The service worker must always be re-checked, or an update could be stuck for days.
      { source: "/sw.js", headers: [{ key: "Cache-Control", value: "no-cache" }] },
    ];
  },
};

export default withNextIntl(nextConfig);
