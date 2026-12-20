/**
 * Phone numbers while typing / pasting. The server (services/api app/services/phone.py) has the final say;
 * this mirrors its common cases so the field can show the clean number at once:
 * Arabic-Indic / Persian / full-width digits, spaces, dashes, brackets, "tel:", trailing words,
 * 05XXXXXXXX, 5XXXXXXXX (lost leading 0), 9665..., 009665..., +966 05... (extra 0).
 * Non-Saudi regions are checked loosely (8–15 digits); the server checks them properly.
 */

const ARABIC = "٠١٢٣٤٥٦٧٨٩";
const PERSIAN = "۰۱۲۳۴۵۶۷۸۹";
const INVISIBLE = /[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff\u00ad]/g;

/** Country calling codes for the regions a company can pick (Workspace → profile). */
export const REGIONS: Record<string, { cc: string; trunk: string; nsn: number[] }> = {
  SA: { cc: "966", trunk: "0", nsn: [9] },
  AE: { cc: "971", trunk: "0", nsn: [8, 9] },
  KW: { cc: "965", trunk: "", nsn: [8] },
  QA: { cc: "974", trunk: "", nsn: [8] },
  BH: { cc: "973", trunk: "", nsn: [8] },
  OM: { cc: "968", trunk: "", nsn: [8] },
  EG: { cc: "20", trunk: "0", nsn: [9, 10] },
  JO: { cc: "962", trunk: "0", nsn: [8, 9] },
  US: { cc: "1", trunk: "", nsn: [10] },
  GB: { cc: "44", trunk: "0", nsn: [9, 10] },
};

/** ٠٥٠ → 050, ۰۵۰ → 050, ０５０ → 050; drops invisible direction marks. */
export function asciiDigits(raw: string): string {
  let out = "";
  for (const ch of raw.normalize("NFKC")) {
    const a = ARABIC.indexOf(ch);
    const p = PERSIAN.indexOf(ch);
    out += a >= 0 ? String(a) : p >= 0 ? String(p) : ch;
  }
  return out.replace(INVISIBLE, "");
}

export type PhoneFix = "digits" | "junk" | "missing_zero" | "trunk_zero" | "several";
export type PhoneResult = { e164: string | null; fixes: PhoneFix[] };

function saudi(nsn: string): boolean {
  return /^5\d{8}$/.test(nsn) || /^1[1-7]\d{7}$/.test(nsn);
}

function one(run: string, region: string): PhoneResult {
  const r = REGIONS[region] ?? REGIONS.SA;
  let plus = run.trim().startsWith("+");
  let d = run.replace(/\D/g, "");
  const fixes: PhoneFix[] = [];
  if (d.length < 7 || d.length > 17) return { e164: null, fixes };
  if (d.startsWith("00")) {
    d = d.slice(2);
    plus = true;
  }
  // International form: +CC... or CC... (without +) for the company's own country.
  let cc = "";
  let nsn = "";
  if (plus) {
    const known = Object.values(REGIONS).find((x) => d.startsWith(x.cc));
    if (!known) return d.length >= 8 && d.length <= 15 ? { e164: `+${d}`, fixes } : { e164: null, fixes };
    cc = known.cc;
    nsn = d.slice(cc.length);
  } else if (d.startsWith(r.cc) && d.length - r.cc.length >= Math.min(...r.nsn)) {
    cc = r.cc;
    nsn = d.slice(cc.length);
  } else {
    cc = r.cc;
    if (r.trunk && d.startsWith(r.trunk)) nsn = d.slice(r.trunk.length);
    else {
      nsn = d;
      if (r.trunk === "0") fixes.push("missing_zero");
    }
  }
  const reg = Object.values(REGIONS).find((x) => x.cc === cc) ?? r;
  if (reg.trunk && nsn.startsWith(reg.trunk) && !reg.nsn.includes(nsn.length) && reg.nsn.includes(nsn.length - 1)) {
    nsn = nsn.slice(reg.trunk.length);
    fixes.push("trunk_zero");
  }
  const ok = cc === "966" ? saudi(nsn) : reg.nsn.includes(nsn.length);
  return ok ? { e164: `+${cc}${nsn}`, fixes } : { e164: null, fixes: [] };
}

/** Read a typed / pasted value. `e164` is null when it is not a phone number (yet). */
export function parsePhone(raw: string | null | undefined, region = "SA"): PhoneResult {
  if (!raw) return { e164: null, fixes: [] };
  const fixes: PhoneFix[] = [];
  if ([...raw].some((ch) => /\p{Nd}/u.test(ch) && !/[0-9]/.test(ch))) fixes.push("digits");
  let text = asciiDigits(raw).trim();
  if (/^\d+\.0+$/.test(text)) text = text.split(".")[0];
  const runs = (text.match(/\+?\d[\d \-.()\u00a0]*\d/g) ?? []).filter((x) => x.replace(/\D/g, "").length >= 7);
  if (!runs.length) return { e164: null, fixes: [] };
  let left = text;
  for (const x of runs) left = left.replace(x, " ");
  if (left.replace(/tel:/i, "").replace(/[\s,;/|:+\-.()[\]]/g, "")) fixes.push("junk");
  for (const run of runs) {
    const res = one(run, region.toUpperCase());
    if (res.e164) {
      if (runs.length > 1) fixes.push("several");
      return { e164: res.e164, fixes: [...new Set([...fixes, ...res.fixes])] };
    }
  }
  return { e164: null, fixes: [] };
}

/** +966501234567 → "+966 50 123 4567" (other countries: "+CC rest"). */
export function formatPhone(e164: string | null | undefined): string {
  if (!e164) return "";
  const m = /^\+966(5\d)(\d{3})(\d{4})$/.exec(e164) ?? /^\+966(1\d)(\d{3})(\d{4})$/.exec(e164);
  if (m) return `+966 ${m[1]} ${m[2]} ${m[3]}`;
  const cc = Object.values(REGIONS).find((x) => e164.startsWith(`+${x.cc}`));
  return cc ? `+${cc.cc} ${e164.slice(cc.cc.length + 1)}` : e164;
}

/** What the field shows while the user types: digits converted, junk dropped, nothing reformatted. */
export function typingValue(raw: string): string {
  return asciiDigits(raw).replace(/[^\d+\s\-()]/g, "").replace(/(?!^)\+/g, "");
}
