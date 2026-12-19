/** Tiny fetch wrapper for the same-origin /api proxy. */

export class ApiError extends Error {
  constructor(
    public status: number,
    public detail: string,
    public body?: unknown,
  ) {
    super(detail);
  }
}

type Options = Omit<RequestInit, "body"> & { body?: unknown; form?: FormData };

/** Pull a short error code out of FastAPI's error shapes. */
function errorCode(data: unknown, status: number): string {
  const d = (data as { detail?: unknown } | null)?.detail;
  if (typeof d === "string") return d;
  if (d && typeof d === "object" && "code" in d && typeof (d as { code: unknown }).code === "string") return (d as { code: string }).code;
  if (Array.isArray(d) && typeof d[0]?.msg === "string") {
    // Pydantic: "Value error, invalid_phone" -> "invalid_phone"
    const m = /Value error, ([a-z_]+)/.exec(d[0].msg);
    if (m) return m[1];
  }
  return status === 422 ? "invalid_input" : "error";
}

export async function api<T = unknown>(path: string, opts: Options = {}): Promise<T> {
  const { body, form, headers, ...rest } = opts;
  const init: RequestInit = {
    credentials: "same-origin",
    cache: "no-store",
    ...rest,
    headers: { Accept: "application/json", "X-Requested-With": "nida", ...(headers ?? {}) },
  };
  if (form) init.body = form;
  else if (body !== undefined) {
    init.body = JSON.stringify(body);
    (init.headers as Record<string, string>)["Content-Type"] = "application/json";
  }
  const res = await fetch(`/api${path}`, init);
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const detail = errorCode(data, res.status);
    if (res.status === 401 && typeof window !== "undefined" && !path.startsWith("/auth/")) {
      const locale = window.location.pathname.split("/")[1] || "ar";
      // Full reload on purpose: clears any cached data from the previous session.
      window.location.replace(`/${locale}/login`);
    }
    throw new ApiError(res.status, detail, data);
  }
  return data as T;
}

export type Me = {
  user: {
    id: string;
    email: string;
    full_name: string;
    role: Role;
    is_platform_owner: boolean;
    locale: string | null;
    email_verified_at?: string | null;
  };
  org: {
    id: string;
    name: string;
    locale: string;
    timezone: string;
    sector?: string;
    onboarding_completed_at?: string | null;
  };
  /** Subscription + onboarding facts for banners and the wizard (Phase 5). */
  account?: {
    subscription_status: "trialing" | "active" | "past_due" | "canceled" | "expired" | "none";
    plan_code: string | null;
    trial_ends_at: string | null;
    trial_days_left: number | null;
    current_period_end: string | null;
    onboarding_step: string;
    needs_onboarding: boolean;
    email_verified: boolean;
    is_suspended: boolean;
  };
};
export type Role = "owner" | "admin" | "agent" | "viewer";
export const ROLE_RANK: Record<Role, number> = { viewer: 0, agent: 1, admin: 2, owner: 3 };

/** POST JSON and get audio back (voice previews). Returns an object URL; revoke it when done. */
export async function fetchAudio(path: string, body: unknown): Promise<string> {
  const res = await fetch(`/api${path}`, {
    method: "POST",
    credentials: "same-origin",
    cache: "no-store",
    headers: { "Content-Type": "application/json", Accept: "audio/*,application/json", "X-Requested-With": "nida" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const data = await res.json().catch(() => null);
    throw new ApiError(res.status, errorCode(data, res.status), data);
  }
  return URL.createObjectURL(await res.blob());
}
