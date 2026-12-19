import { defineRouting } from "next-intl/routing";

export const routing = defineRouting({
  locales: ["ar", "en"],
  defaultLocale: "ar", // Arabic first
  localePrefix: "always",
});

export type Locale = (typeof routing.locales)[number];

export const rtlLocales: readonly string[] = ["ar"];
export const dirFor = (locale: string) => (rtlLocales.includes(locale) ? "rtl" : "ltr");
