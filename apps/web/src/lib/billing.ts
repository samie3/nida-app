/** Billing types shared by the public pricing page, the billing screen and the owner console. */

export type Plan = {
  code: string;
  name_ar: string;
  name_en: string;
  description_ar: string;
  description_en: string;
  price_monthly: number | null; // halalas, excluding VAT
  price_yearly: number | null;
  currency: string;
  minutes: number | null;
  lines: number | null;
  seats: number | null;
  features: string[];
  trial_days: number;
  is_featured: boolean;
  sort: number;
  is_public?: boolean;
  is_active?: boolean;
};

export type Interval = "month" | "year";
export type SubStatus = "trialing" | "active" | "past_due" | "canceled" | "expired" | "none";
export type Usage = { minutes: number; lines: number; seats: number };
export type Limits = { minutes: number | null; lines: number | null; seats: number | null };

export type BillingSummary = {
  status: SubStatus;
  plan: Plan | null;
  interval: Interval | null;
  trial_ends_at: string | null;
  trial_days_left: number | null;
  current_period_end: string | null;
  cancel_at_period_end: boolean;
  limits: Limits;
  usage: Usage;
  provider: string;
  vat_percent: number;
  email_verified: boolean;
  sandbox: boolean;
};

export type Invoice = {
  id: string;
  number: string;
  status: "open" | "paid" | "failed" | "void";
  interval: Interval;
  currency: string;
  subtotal: number;
  vat: number;
  total: number;
  description: string;
  provider: string;
  period_start: string | null;
  period_end: string | null;
  paid_at: string | null;
  created_at: string;
  failure_reason: string | null;
  checkout_url?: string | null;
};

export const planName = (p: Pick<Plan, "name_ar" | "name_en">, locale: string) => (locale === "ar" ? p.name_ar : p.name_en);
export const planDescription = (p: Plan, locale: string) => (locale === "ar" ? p.description_ar : p.description_en);
export const priceFor = (p: Plan, interval: Interval) => (interval === "year" ? p.price_yearly : p.price_monthly);

/** Halalas -> "799" or "799.50" in the user's digits. */
export function formatSar(halalas: number, locale: string) {
  const tag = locale === "ar" ? "ar-SA" : "en-SA";
  return new Intl.NumberFormat(tag, { maximumFractionDigits: 2, minimumFractionDigits: halalas % 100 ? 2 : 0 }).format(
    halalas / 100,
  );
}
