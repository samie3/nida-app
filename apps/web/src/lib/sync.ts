/** Sync card data (GET /platform/sync) and where each problem is fixed. */
export type SyncCounts = { applied: number; deleted: number; errors: number; conflicts: number; missing_parent: number };
export type SyncProblem = { code: string; at?: string | null; count?: number };
export type SyncStatus = {
  enabled: boolean;
  role: "primary" | "standby";
  peer_configured: boolean;
  last_ok_at: string | null;
  last_error: string;
  peer_last_seen_at: string | null;
  pulled: SyncCounts;
  pushed: SyncCounts;
  seconds: number | null;
  online_url: string;
  online_up: boolean | null;
  render_env_url: string;
  can_run: boolean;
  problems: SyncProblem[];
};

export type SyncFix =
  | { kind: "sync"; label: "syncNow" }
  | { kind: "external"; href: string; label: "openOnline" | "openRender" }
  | { kind: "help"; label: "howTo" };

const HELP = { kind: "help", label: "howTo" } as const;

/** Every problem the card shows opens its fix: retry, wake the online copy, the host's settings, or a short how-to. */
export function syncFix(code: string, s: Pick<SyncStatus, "online_url" | "render_env_url" | "can_run">): SyncFix {
  switch (code) {
    case "peer_unreachable":
    case "online_asleep":
      return s.online_url ? { kind: "external", href: s.online_url, label: "openOnline" } : HELP;
    case "bad_token":
    case "peer_sync_off":
    case "schema_mismatch":
      return s.render_env_url ? { kind: "external", href: s.render_env_url, label: "openRender" } : HELP;
    case "peer_error":
    case "rows_pull":
    case "rows_push":
      return s.can_run ? { kind: "sync", label: "syncNow" } : HELP;
    default:
      return HELP;
  }
}
