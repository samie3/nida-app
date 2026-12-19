import type { BillingSummary, Invoice, Plan } from "@/lib/billing";

export type Overview = {
  orgs: number;
  suspended: number;
  signups_7d: number;
  signups_30d: number;
  by_status: Record<string, number>;
  mrr: number;
  revenue_30d: number;
  minutes_this_month: number;
  new_demo_requests: number;
  health: {
    database: boolean;
    redis: boolean;
    billing_provider: string;
    billing_configured: boolean;
    mailer: string;
    failed_webhooks_24h: number;
    environment: string;
  };
};

export type OrgRow = {
  id: string;
  name: string;
  slug: string;
  locale: string;
  is_active: boolean;
  sector: string;
  users: number;
  created_at: string | null;
  plan_code: string | null;
  status: BillingSummary["status"];
  minutes_used: number;
  suspended_reason: string | null;
  signup_source: string;
  owner_email: string | null;
};

export type OrgDetail = {
  org: OrgRow & { suspended_at: string | null; onboarding_completed_at: string | null };
  users: {
    id: string;
    email: string;
    full_name: string;
    role: string;
    is_active: boolean;
    email_verified: boolean;
    last_login_at: string | null;
  }[];
  billing: Omit<BillingSummary, "provider" | "vat_percent" | "email_verified" | "sandbox"> & {
    limit_overrides: Record<string, number | null>;
  };
  invoices: Invoice[];
  audit: { action: string; created_at: string; meta: Record<string, unknown>; ip: string | null }[];
};

export type AdminPlan = Plan & { is_public: boolean; is_active: boolean };

export type Demo = {
  id: string;
  name: string;
  company: string;
  email: string;
  phone: string;
  sector: string;
  message: string;
  locale: string;
  status: "new" | "contacted" | "closed";
  created_at: string;
};

export type PaymentRow = {
  id: string;
  provider: string;
  event_id: string;
  type: string;
  outcome: string;
  org_id: string | null;
  created_at: string;
};
