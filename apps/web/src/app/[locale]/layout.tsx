import type { Metadata, Viewport } from "next";
import { notFound } from "next/navigation";
import { NextIntlClientProvider, hasLocale } from "next-intl";
import { getMessages, getTranslations, setRequestLocale } from "next-intl/server";
import { Providers } from "@/components/providers/providers";
import { ServiceWorkerRegister } from "@/components/pwa/pwa";
import { brand, brandName } from "@/config/brand";
import { ROOT_NAMESPACES, pickMessages } from "@/i18n/namespaces";
import { dirFor, routing } from "@/i18n/routing";
import "../globals.css";

export function generateStaticParams() {
  return routing.locales.map((locale) => ({ locale }));
}

export async function generateMetadata({ params }: { params: Promise<{ locale: string }> }): Promise<Metadata> {
  const { locale } = await params;
  const t = await getTranslations({ locale, namespace: "common" });
  const name = brandName(locale);
  return {
    metadataBase: new URL(brand.siteUrl),
    applicationName: name,
    title: { default: name, template: `%s · ${name}` },
    description: t("tagline"),
    manifest: "/manifest.webmanifest",
    icons: { icon: "/icon.svg", apple: "/icons/apple-touch-icon.png" },
    appleWebApp: { capable: true, title: t("appName"), statusBarStyle: "default" },
  };
}

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#f3f5f9" },
    { media: "(prefers-color-scheme: dark)", color: "#0b0f17" },
  ],
};

export default async function LocaleLayout({
  children,
  params,
}: {
  children: React.ReactNode;
  params: Promise<{ locale: string }>;
}) {
  const { locale } = await params;
  if (!hasLocale(routing.locales, locale)) notFound();
  setRequestLocale(locale);
  // Only the shared namespaces here; each route group adds its own (src/i18n/namespaces.ts).
  const messages = pickMessages(await getMessages({ locale }), ROOT_NAMESPACES);
  return (
    <html lang={locale} dir={dirFor(locale)} suppressHydrationWarning>
      <head>
        {/* Brand colours from src/config/brand.ts (single place to rebrand). */}
        <style>{`:root{--accent:${brand.colors.accentLight};--brand-from:${brand.colors.gradientFrom};--brand-to:${brand.colors.gradientTo}}.dark{--accent:${brand.colors.accentDark}}`}</style>
      </head>
      <body className="min-h-dvh">
        <NextIntlClientProvider messages={messages}>
          <Providers>
            {children}
            <ServiceWorkerRegister />
          </Providers>
        </NextIntlClientProvider>
      </body>
    </html>
  );
}
