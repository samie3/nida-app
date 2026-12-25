/** Company setting for which language quote PDFs are written in (customer-care add-on). */
export const QUOTE_LANGUAGES = ["auto", "ar", "en"] as const;
export type QuoteLanguage = (typeof QUOTE_LANGUAGES)[number];

export const QUOTE_SETTINGS_PATH = "/api/v1/customer-care/settings";

/** Anything the API sends back that is not a known value reads as "auto" (follow the client), like the API itself. */
export function normalizeQuoteLanguage(v: unknown): QuoteLanguage {
  const s = typeof v === "string" ? v.trim().toLowerCase() : "";
  return (QUOTE_LANGUAGES as readonly string[]).includes(s) ? (s as QuoteLanguage) : "auto";
}

/** The body POSTed to save it: only this one key, so other customer-care settings are left alone. */
export function quoteLanguageBody(v: QuoteLanguage): { quote_language: QuoteLanguage } {
  return { quote_language: normalizeQuoteLanguage(v) };
}
