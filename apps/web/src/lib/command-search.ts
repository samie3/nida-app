/**
 * Search for the command palette (⌘K / Ctrl+K). Arabic-aware: harakat, tatweel and letter shapes
 * people type interchangeably (أ إ آ ا · ة ه · ى ي · ؤ و · ئ ي) all match, Arabic-Indic digits read as
 * 0-9, and every item can carry extra keywords (e.g. its English name, so "leads" works on the
 * Arabic screen too).
 */

export type Searchable = { id: string; label: string; keywords?: string[] };

const AR_DIGITS = "٠١٢٣٤٥٦٧٨٩";
const FA_DIGITS = "۰۱۲۳۴۵۶۷۸۹";

/** Lower-case, accent-free, Arabic letter shapes unified, spaces collapsed. */
export function normalize(s: string): string {
  return s
    .toLowerCase()
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "") // Latin accents
    .replace(/[\u064B-\u065F\u0670\u0640]/g, "") // harakat, superscript alef, tatweel
    .replace(/[أإآٱ]/g, "ا")
    .replace(/ة/g, "ه")
    .replace(/ى/g, "ي")
    .replace(/ؤ/g, "و")
    .replace(/ئ/g, "ي")
    .replace(/[٠-٩]/g, (d) => String(AR_DIGITS.indexOf(d)))
    .replace(/[۰-۹]/g, (d) => String(FA_DIGITS.indexOf(d)))
    .replace(/\s+/g, " ")
    .trim();
}

/** Arabic "the" (ال) is optional when searching: "عملاء" finds "العملاء". */
function stripAl(word: string): string {
  return word.length > 3 && word.startsWith("ال") ? word.slice(2) : word;
}

/** How well `query` matches one text: 0 = no match, higher = better. */
function scoreText(query: string, text: string): number {
  if (!text) return 0;
  if (text === query) return 100;
  if (text.startsWith(query)) return 80;
  const words = text.split(" ");
  if (words.some((w) => w.startsWith(query) || stripAl(w).startsWith(query))) return 60;
  if (text.includes(query)) return 40;
  // Every typed word starts some word of the text ("agent stu" -> "Agent Studio").
  const parts = query.split(" ").map(stripAl);
  if (parts.length > 1 && parts.every((p) => words.some((w) => w.startsWith(p) || stripAl(w).startsWith(p)))) return 30;
  return 0;
}

/** Score of an item: its label counts more than its keywords. */
export function score(query: string, item: Searchable): number {
  const q = normalize(query);
  if (!q) return 1;
  const label = scoreText(q, normalize(item.label));
  const kw = Math.max(0, ...(item.keywords ?? []).map((k) => scoreText(q, normalize(k)))) * 0.9;
  return Math.max(label, kw);
}

/** Items that match, best first; ties keep their original order. An empty query keeps everything. */
export function rank<T extends Searchable>(items: T[], query: string, limit = 50): T[] {
  if (!normalize(query)) return items.slice(0, limit);
  return items
    .map((item, i) => ({ item, i, s: score(query, item) }))
    .filter((x) => x.s > 0)
    .sort((a, b) => b.s - a.s || a.i - b.i)
    .slice(0, limit)
    .map((x) => x.item);
}

/** True when a key press happened inside something you type into (shortcuts must not fire there). */
export function isTypingTarget(el: EventTarget | null): boolean {
  if (!el || typeof (el as HTMLElement).tagName !== "string") return false;
  const node = el as HTMLElement;
  const tag = node.tagName.toLowerCase();
  return tag === "input" || tag === "textarea" || tag === "select" || node.isContentEditable === true;
}
