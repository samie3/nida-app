/** Magic fill: pure helpers shared by the profile form and onboarding (tested in tests/magic-fill.test.ts). */

export type MagicKind = "maps" | "social" | "website" | "text";
export type MagicHours = Record<string, [string, string] | null>;
export type MagicProduct = { name: string; description: string; price_sar: string | null };
export type MagicFields = {
  name: string;
  description: string;
  phone: string;
  website: string;
  locations: string[];
  hours: MagicHours;
  tone: string;
};
export type MagicResult = {
  kind: MagicKind;
  mode: "ai" | "basic";
  notice: null | "no_ai_key" | "ai_unavailable";
  /** "add_website": a Maps/social link only shared the name and address. */
  tip?: null | "add_website";
  fields: MagicFields;
  filled: (keyof MagicFields)[];
  products: MagicProduct[];
  sources: string[];
};

const URL_RE = /https?:\/\/[^\s"'<>]+/i;
const DOMAIN_RE = /^(?:www\.)?[a-z0-9\u0600-\u06ff-]+(?:\.[a-z0-9\u0600-\u06ff-]+)+(?:[/?#].*)?$/i;
const SOCIAL = ["instagram.com", "tiktok.com", "x.com", "twitter.com", "facebook.com", "fb.com", "snapchat.com", "linktr.ee", "linkedin.com", "youtube.com", "threads.net"];

function hostOf(url: string): { host: string; path: string } {
  try {
    const u = new URL(url);
    return { host: u.hostname.toLowerCase().replace(/^www\./, ""), path: u.pathname };
  } catch {
    return { host: "", path: "" };
  }
}

/** What the user pasted, as the server will read it (drives the icon inside the box). */
export function inputKind(raw: string): MagicKind | "empty" {
  const text = raw.trim();
  if (!text) return "empty";
  let url = URL_RE.exec(text)?.[0] ?? "";
  if (!url && !/\s/.test(text) && !text.startsWith("@") && DOMAIN_RE.test(text)) url = `https://${text}`;
  if (!url) return "text";
  const { host, path } = hostOf(url);
  if (
    ["maps.app.goo.gl", "g.page", "maps.google.com", "share.google"].includes(host) ||
    host.startsWith("maps.google.") ||
    (host === "goo.gl" && path.startsWith("/maps")) ||
    (/^google\.[a-z.]{2,6}$/.test(host) && path.startsWith("/maps"))
  )
    return "maps";
  if (SOCIAL.some((d) => host === d || host.endsWith(`.${d}`))) return "social";
  return "website";
}

export type FillTarget = {
  name: string;
  description: string;
  tone: string;
  website: string;
  phone: string;
  hours: MagicHours;
  locations: string[];
};

/**
 * Put the found values into the form. Only non-empty values replace what is there (an empty result
 * never wipes what the user typed). Returns the new form and the fields that changed (to highlight).
 */
export function applyMagic<T extends Partial<FillTarget>>(form: T, f: MagicFields): { next: T; changed: (keyof FillTarget)[] } {
  const next = { ...form };
  const changed: (keyof FillTarget)[] = [];
  const put = <K extends keyof FillTarget>(k: K, v: FillTarget[K], has: boolean) => {
    if (!has || !(k in form)) return;
    if (JSON.stringify(form[k]) === JSON.stringify(v)) return;
    (next as Record<string, unknown>)[k] = v;
    changed.push(k);
  };
  put("name", f.name, !!f.name.trim());
  put("description", f.description, !!f.description.trim());
  put("tone", f.tone, !!f.tone.trim());
  put("website", f.website, !!f.website.trim());
  put("phone", f.phone, !!f.phone.trim());
  put("hours", f.hours, Object.keys(f.hours ?? {}).length > 0);
  put("locations", f.locations, (f.locations ?? []).length > 0);
  return { next, changed };
}

/** What the error box offers: fix the link, try again, or describe the business in words instead. */
export type MagicFix = "edit" | "retry" | "words";
export function magicErrorFix(code: string): MagicFix {
  if (["magic_fill_bad_link", "magic_fill_blocked", "magic_fill_social_wall", "invalid_input"].includes(code)) return "edit";
  if (code === "magic_fill_nothing" || code === "magic_fill_unreachable") return "words";
  return "retry";
}

/** The reviewed products, in the shape POST /workspace/products/bulk takes. */
export function productsToSave(products: MagicProduct[], picked: ReadonlySet<number>) {
  return products
    .map((p, i) => ({ p, i }))
    .filter(({ i, p }) => picked.has(i) && p.name.trim())
    .map(({ p }) => ({
      name: p.name.trim().slice(0, 200),
      description: (p.description || "").slice(0, 5000),
      price_sar: p.price_sar === null || p.price_sar === "" ? null : Number(p.price_sar),
    }));
}

/** "a، b، c" for the comma-separated branches input (Arabic comma in Arabic). */
export const joinList = (items: string[], locale: string) => items.join(locale === "ar" ? "، " : ", ");
