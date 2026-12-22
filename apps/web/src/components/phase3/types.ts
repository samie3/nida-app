export type Channel = "sms" | "whatsapp" | "email";
export const CHANNELS: Channel[] = ["whatsapp", "sms", "email"];
/** Channels a message can arrive on: the sending channels plus social DMs (replied to from Social). */
export type MessageChannel = Channel | "instagram" | "tiktok" | "x";

export type Message = {
  id: string;
  contact_id: string | null;
  channel: MessageChannel;
  direction: "in" | "out";
  status: "queued" | "sending" | "sent" | "delivered" | "read" | "failed" | "received" | "blocked";
  purpose: string;
  provider: string;
  to_addr: string;
  from_addr: string;
  subject: string;
  body: string;
  media_type: string | null;
  error: string | null;
  sent_by: string;
  scheduled_at: string | null;
  sent_at: string | null;
  seen_at: string | null;
  created_at: string;
};

export type Conversation = {
  contact_id: string;
  name: string;
  phone: string | null;
  email: string | null;
  opted_out: boolean;
  owner_user_id?: string | null;
  last_at: string | null;
  unread: number;
  last: Message | null;
};

export type ConversationPage = { items: Conversation[]; total: number; unread_total: number };

export type Thread = {
  contact: { id: string; name: string; phone: string | null; email: string | null; opted_out: boolean; owner_user_id?: string | null };
  whatsapp_window_open: boolean;
  messages: Message[];
};

export type Template = {
  id: string;
  name: string;
  channel: Channel;
  language: "ar" | "en";
  subject: string;
  body: string;
  purpose: "service" | "promo";
  wa_template_name: string;
  wa_language: string;
  wa_params: string[];
  enabled: boolean;
};

export type ChannelState = { enabled: boolean; ready: boolean; health: "green" | "yellow" | "red" | "unknown" };
export type ChannelStatus = Record<Channel, ChannelState> & { fake: boolean };

export type Meeting = {
  id: string;
  contact_id: string | null;
  title: string;
  starts_at: string;
  ends_at: string;
  status: "booked" | "canceled" | "done" | "no_show";
  location: string;
  notes: string;
  provider: string;
  meet_url: string;
  html_link: string;
  attendees: string[];
  booked_by: string; // user | ai | automation | google
  call_id: string | null;
  confirmation: { channel?: Channel | null; tried?: { channel: Channel; status: string; error: string | null }[] };
  created_at: string;
  contact_name: string;
  contact_phone: string | null;
};

export type CalendarSettings = {
  provider: string;
  providers: string[];
  slot_minutes: number;
  buffer_minutes: number;
  day_start: string;
  day_end: string;
  days: number[];
  min_notice_minutes: number;
  horizon_days: number;
  avoid_prayer: boolean;
  location: string;
  confirm_channels: Channel[];
  timezone: string;
};

export type Slot = { start: string; end: string };

export type AutomationAction = {
  type: string;
  delay_minutes?: number;
  template_id?: string;
  body?: string;
  subject?: string;
  text?: string;
  title?: string;
  stage_id?: string;
  tag_id?: string;
  user_id?: string;
  assignee_user_id?: string;
  purpose?: string;
  due_minutes?: number;
};
export type AutomationCondition = { field: string; op: string; value?: string | number | string[] };
export type Automation = {
  id: string;
  name: string;
  enabled: boolean;
  trigger: string;
  trigger_config: Record<string, unknown>;
  conditions: AutomationCondition[];
  actions: AutomationAction[];
  respect_hours: boolean;
  run_count: number;
  last_run_at: string | null;
  created_at: string;
};
export type AutomationRun = {
  id: string;
  contact_id: string | null;
  contact_name: string;
  status: "waiting" | "done" | "failed" | "canceled";
  step: number;
  next_run_at: string | null;
  log: { at: string; step: number; action: string; result: string; reason?: string }[];
  error: string | null;
  created_at: string;
};

export type Task = {
  id: string;
  title: string;
  body: string;
  contact_id: string | null;
  assignee_user_id: string | null;
  due_at: string | null;
  status: "open" | "done";
  source: string;
  created_at: string;
};
