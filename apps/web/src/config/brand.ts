/**
 * THE one place to rename the product.
 *
 * Change the name, colours, logo and contact details here and every page, email link, SEO tag and
 * the app name inside the dashboard follow (the \`common.appName\` message is filled from this file).
 * The API's emails use BRAND_NAME from .env; keep both in sync.
 */
export const brand = {
  name: { ar: "نداء الذكي", en: "Nida AI" },
  shortName: "Nida",
  /** Public site address, used for canonical URLs, sitemap and social cards. */
  siteUrl: process.env.NEXT_PUBLIC_SITE_URL ?? "http://localhost:3000",
  /** Square logo in /public. Replace the file (SVG recommended) to rebrand. */
  logo: "/icon.svg",
  colors: {
    /** Architectural deep teal-slate accent used for buttons, links and highlights. */
    accentLight: "#0f5c6e",
    accentDark: "#2dd4bf",
    /** Brand gradient (midnight teal -> crisp teal). */
    gradientFrom: "#0f4c5c",
    gradientTo: "#0d9488",
  },
  contact: {
    /** Support address shown on the site and in Help. Leave empty to hide (set NEXT_PUBLIC_SUPPORT_EMAIL). */
    email: process.env.NEXT_PUBLIC_SUPPORT_EMAIL ?? "",
    /** International format without +, e.g. 9665XXXXXXXX. Leave empty to hide. */
    whatsapp: "",
    city: { ar: "الرياض، المملكة العربية السعودية", en: "Riyadh, Saudi Arabia" },
  },
  social: { x: "", linkedin: "" },
} as const;

export type BrandLocale = keyof typeof brand.name;
export const brandName = (locale: string) => brand.name[(locale === "ar" ? "ar" : "en") as BrandLocale];
