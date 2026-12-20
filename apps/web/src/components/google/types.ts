export type GoogleFeature = "calendar" | "gmail" | "contacts" | "sheets" | "drive";
export const FEATURES: GoogleFeature[] = ["calendar", "gmail", "contacts", "sheets", "drive"];

export type GoogleStatus = {
  configured: boolean;
  platform_ready: boolean;
  own_client: boolean;
  can_set_platform: boolean;
  uses_platform_client: boolean;
  client_id: string;
  has_secret: boolean;
  status: "connected" | "not_connected" | "error";
  account_email: string;
  features: GoogleFeature[];
  scopes: string[];
  last_error: string | null;
  connected_at: string | null;
  redirect_uri: string;
  all_features: GoogleFeature[];
  calendar: {
    calendar_id: string;
    add_meet: boolean;
    provider: string;
    last_sync_at: string | null;
    last_sync_error: string | null;
  };
  gmail: { last_poll_at: string | null; last_poll_error: string | null };
  drive: {
    enabled: boolean;
    hour: number;
    retention_days: number;
    include_recordings: boolean;
    last_backup_at: string | null;
    last_backup_error: string | null;
  };
};

export type SheetLink = {
  id: string;
  spreadsheet_id: string;
  sheet_name: string;
  title: string;
  kind: "leads" | "products";
  mapping: Record<string, string>;
  auto_sync: boolean;
  interval_minutes: number;
  last_synced_at: string | null;
  last_status: "never" | "ok" | "error";
  last_error: string | null;
  last_stats: Record<string, number | string>;
};

export type BackupRun = {
  id: string;
  trigger: "nightly" | "manual";
  status: "running" | "ok" | "error";
  started_at: string | null;
  finished_at: string | null;
  file_name: string;
  size_bytes: number;
  rows: number;
  recordings_uploaded: number;
  deleted_old: number;
  error: string | null;
};

/** Human file size (B / KB / MB / GB) with the locale's digits. */
export function fileSize(bytes: number, number: (n: number) => string): string {
  const units = ["B", "KB", "MB", "GB"];
  let v = bytes;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return `${number(Math.round(v * 10) / 10)} ${units[i]}`;
}
