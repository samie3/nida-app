/**
 * "Open Nida" launcher: try the copy on this PC first (fast when you are at home), then the online
 * copy (it may need up to a minute to wake), and open the first one that answers.
 */
export type Target = { id: "home" | "online"; url: string; timeoutMs: number };
export type Probe = (url: string, timeoutMs: number) => Promise<boolean>;

const clean = (u: string | undefined | null) => (u ?? "").trim().replace(/\/+$/, "");

/** Home first, then online; empty or duplicate addresses are dropped. */
export function targets(home: string | undefined, online: string | undefined): Target[] {
  const out: Target[] = [];
  const h = clean(home);
  const o = clean(online);
  if (/^https?:\/\//.test(h)) out.push({ id: "home", url: h, timeoutMs: 2500 });
  if (/^https?:\/\//.test(o) && o !== h) out.push({ id: "online", url: o, timeoutMs: 75000 });
  return out;
}

/**
 * Reachability check from the browser. `no-cors` gives an opaque answer, which is enough: a network
 * error (nothing listening, no internet) rejects, anything else means the copy is up.
 */
export const browserProbe: Probe = async (url, timeoutMs) => {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), timeoutMs);
  try {
    await fetch(`${url}/ar/health`, { mode: "no-cors", cache: "no-store", signal: ctl.signal });
    return true;
  } catch {
    return false;
  } finally {
    clearTimeout(timer);
  }
};

/** The first target that answers, reporting each result as it comes. */
export async function pickTarget(
  list: Target[],
  probe: Probe,
  onResult?: (id: Target["id"], up: boolean) => void,
): Promise<Target | null> {
  for (const t of list) {
    const up = await probe(t.url, t.timeoutMs);
    onResult?.(t.id, up);
    if (up) return t;
  }
  return null;
}

/** Where to land on the chosen copy, keeping the language. */
export const landing = (t: Target, locale: string) => `${t.url}/${locale === "en" ? "en" : "ar"}`;
