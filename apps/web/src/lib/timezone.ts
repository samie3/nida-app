/**
 * Company time zone helpers. Every date and time on screen follows the company's time zone
 * (Settings → Workspace → Time zone, `me.org.timezone`), not the browser's and not a fixed city.
 * Riyadh is only the fallback when a company has none saved or the saved name is not a real zone.
 */

export const DEFAULT_TIME_ZONE = "Asia/Riyadh";

const valid = new Map<string, boolean>();

/** The zone itself when the browser knows it, otherwise Riyadh. */
export function safeTimeZone(tz: string | null | undefined): string {
  const name = (tz ?? "").trim();
  if (!name) return DEFAULT_TIME_ZONE;
  let ok = valid.get(name);
  if (ok === undefined) {
    try {
      new Intl.DateTimeFormat("en", { timeZone: name });
      ok = true;
    } catch {
      ok = false;
    }
    valid.set(name, ok);
  }
  return ok ? name : DEFAULT_TIME_ZONE;
}

/** "YYYY-MM-DD" of `d` on the wall calendar of `tz`. */
export function ymdIn(d: Date, tz: string): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit" }).format(d);
}

/** How far `tz` is ahead of UTC at instant `d`, in milliseconds (+3 h for Riyadh, −5 h for New York in winter). */
export function tzOffsetMs(d: Date, tz: string): number {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: tz,
    hourCycle: "h23",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  }).formatToParts(d);
  const n = (type: string) => Number(parts.find((p) => p.type === type)?.value ?? 0);
  const asUtc = Date.UTC(n("year"), n("month") - 1, n("day"), n("hour") % 24, n("minute"), n("second"));
  return asUtc - (d.getTime() - d.getMilliseconds());
}

/** The instant of 00:00 on calendar day y-m-d in `tz` (handles daylight-saving days). */
export function zonedMidnight(y: number, m: number, day: number, tz: string): Date {
  const guess = Date.UTC(y, m - 1, day);
  let t = guess - tzOffsetMs(new Date(guess), tz);
  // A second pass settles days where the offset changes between the guess and the answer.
  t = guess - tzOffsetMs(new Date(t), tz);
  return new Date(t);
}
