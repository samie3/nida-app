import type { ContactRow, Stage } from "@/components/leads/types";

export type BoardColumn = { stage: Stage | null; count: number; items: ContactRow[] };
export type BoardData = { columns: BoardColumn[]; total: number };

export type Deal = {
  id: string;
  title: string;
  status: "open" | "won" | "lost";
  value_sar: string | null;
  stage_id: string | null;
  contact_id: string | null;
  contact_name: string | null;
  company_id: string | null;
  company_name: string | null;
  created_at: string;
  updated_at: string;
};
export type DealTotals = {
  count: number;
  open_count: number;
  open_value: string;
  won_count: number;
  won_value: string;
  lost_count: number;
};
export type DealList = { items: Deal[]; totals: DealTotals };

export type Company = {
  id: string;
  name: string;
  website: string;
  industry: string;
  phone: string;
  contacts: number;
  open_deals: number;
  open_value: string;
  created_at: string;
};
export type CompanyDetail = Company & { people: ContactRow[]; deals: Deal[] };
