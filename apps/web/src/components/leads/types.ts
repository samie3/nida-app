export type Tag = { id: string; name: string; color: string };
export type Stage = { id: string; key: string; name: string; position: number; is_won: boolean; is_lost: boolean };
export type ContactRow = {
  id: string;
  full_name: string;
  phone: string | null;
  email: string | null;
  city: string;
  source: string;
  score: number;
  stage_id: string | null;
  company_id: string | null;
  company_name: string | null;
  created_at: string;
  last_contacted_at: string | null;
  tags: Tag[];
  has_consent: boolean;
  on_dnc: boolean;
};
export type ContactPage = { items: ContactRow[]; total: number; page: number; page_size: number };
export type ContactEvent = { id: string; kind: string; title: string; body: string; meta: Record<string, unknown>; created_at: string };
export type Consent = { id: string; channel: string; status: string; source: string; proof: string; captured_at: string | null; created_at: string };
export type ContactDetail = ContactRow & {
  notes: string;
  custom: Record<string, string>;
  events: ContactEvent[];
  consents: Consent[];
  memory: { summary: string; facts: unknown[]; updated_at: string } | null;
};

export function stageTone(stage?: Stage): "success" | "danger" | "accent" | "neutral" {
  if (!stage) return "neutral";
  if (stage.is_won) return "success";
  if (stage.is_lost) return "danger";
  return stage.position === 0 ? "neutral" : "accent";
}
