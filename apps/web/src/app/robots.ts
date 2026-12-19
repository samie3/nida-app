import type { MetadataRoute } from "next";
import { siteUrl } from "@/components/site/seo";

export default function robots(): MetadataRoute.Robots {
  // Only the public site is indexed; the dashboard needs a login anyway.
  const privatePaths = ["/api/", "/*/leads", "/*/settings", "/*/billing", "/*/console", "/*/onboarding", "/*/verify-email"];
  return {
    rules: [{ userAgent: "*", allow: "/", disallow: privatePaths }],
    sitemap: siteUrl("/sitemap.xml"),
    host: siteUrl(),
  };
}
