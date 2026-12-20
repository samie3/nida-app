import type { Metadata } from "next";
import { brand, brandName } from "@/config/brand";
import type { Plan } from "@/lib/billing";

/** Absolute URL on the public site (canonical links, sitemap, JSON-LD). */
export const siteUrl = (path = "") => `${brand.siteUrl.replace(/\/$/, "")}${path}`;

/** Canonical + hreflang alternates for a public page. `path` is without the locale, e.g. "/pricing". */
export function pageMeta(locale: string, path: string, title: string, description: string): Metadata {
  const url = siteUrl(`/${locale}${path}`);
  return {
    title,
    description,
    alternates: {
      canonical: url,
      languages: { ar: siteUrl(`/ar${path}`), en: siteUrl(`/en${path}`), "x-default": siteUrl(`/ar${path}`) },
    },
    openGraph: {
      type: "website",
      url,
      title,
      description,
      siteName: brandName(locale),
      locale: locale === "ar" ? "ar_SA" : "en_US",
      images: [{ url: siteUrl("/icons/icon-512.png"), width: 512, height: 512 }],
    },
    twitter: { card: "summary", title, description },
  };
}

export function organizationLd(locale: string) {
  return {
    "@context": "https://schema.org",
    "@type": "Organization",
    name: brandName(locale),
    url: siteUrl(`/${locale}`),
    logo: siteUrl("/icons/icon-512.png"),
    ...(brand.contact.email ? { email: brand.contact.email } : {}),
    areaServed: "SA",
  };
}

export function softwareLd(locale: string, description: string, plans: Plan[] | null) {
  const priced = (plans ?? []).filter((p) => p.price_monthly !== null);
  return {
    "@context": "https://schema.org",
    "@type": "SoftwareApplication",
    name: brandName(locale),
    applicationCategory: "BusinessApplication",
    operatingSystem: "Web, iOS, Android, Windows, macOS",
    inLanguage: ["ar", "en"],
    description,
    url: siteUrl(`/${locale}`),
    ...(priced.length
      ? {
          offers: priced.map((p) => ({
            "@type": "Offer",
            name: locale === "ar" ? p.name_ar : p.name_en,
            price: ((p.price_monthly ?? 0) / 100).toFixed(2),
            priceCurrency: p.currency || "SAR",
            url: siteUrl(`/${locale}/pricing`),
          })),
        }
      : {}),
  };
}

export function faqLd(items: { q: string; a: string }[]) {
  return {
    "@context": "https://schema.org",
    "@type": "FAQPage",
    mainEntity: items.map(({ q, a }) => ({ "@type": "Question", name: q, acceptedAnswer: { "@type": "Answer", text: a } })),
  };
}
