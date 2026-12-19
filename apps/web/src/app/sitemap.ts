import type { MetadataRoute } from "next";
import { SITE_SECTORS, sectorSlug } from "@/components/site/sectors";
import { siteUrl } from "@/components/site/seo";
import { routing } from "@/i18n/routing";

/** Public pages in both languages, each with its hreflang alternates. */
export default function sitemap(): MetadataRoute.Sitemap {
  const paths: { path: string; priority: number; freq: "weekly" | "monthly" }[] = [
    { path: "", priority: 1, freq: "weekly" },
    { path: "/pricing", priority: 0.9, freq: "weekly" },
    ...SITE_SECTORS.map((s) => ({ path: `/sectors/${sectorSlug(s)}`, priority: 0.7, freq: "monthly" as const })),
    { path: "/signup", priority: 0.6, freq: "monthly" },
  ];
  const now = new Date().toISOString();
  return paths.flatMap(({ path, priority, freq }) =>
    routing.locales.map((locale) => ({
      url: siteUrl(`/${locale}${path}`),
      lastModified: now,
      changeFrequency: freq,
      priority,
      alternates: { languages: Object.fromEntries(routing.locales.map((l) => [l, siteUrl(`/${l}${path}`)])) },
    })),
  );
}
