/** Which validation message (key in the "validation" messages) fits a field's validity state. */
export type ValidityLike = {
  validity: Pick<ValidityState, "valueMissing" | "customError" | "typeMismatch" | "tooShort" | "tooLong" | "rangeUnderflow" | "rangeOverflow" | "badInput" | "patternMismatch">;
  type: string;
  tagName: string;
};

export function validityKey(el: ValidityLike): { key: string; arg?: "min" | "max" | "minLength" | "maxLength" } {
  const v = el.validity;
  if (v.valueMissing) {
    if (el.type === "checkbox") return { key: "check" };
    if (el.type === "radio" || el.tagName === "SELECT") return { key: "choose" };
    if (el.type === "file") return { key: "file" };
    return { key: "required" };
  }
  if (v.customError) return { key: "required" };
  if (v.typeMismatch) return { key: el.type === "email" ? "email" : el.type === "url" ? "url" : "format" };
  if (v.tooShort) return { key: "tooShort", arg: "minLength" };
  if (v.tooLong) return { key: "tooLong", arg: "maxLength" };
  if (v.rangeUnderflow) return { key: "min", arg: "min" };
  if (v.rangeOverflow) return { key: "max", arg: "max" };
  if (v.badInput) return { key: el.type === "number" ? "number" : "format" };
  if (v.patternMismatch) return { key: "pattern" };
  return { key: "format" };
}


type Checkable = HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement;

/**
 * Check fields the way a form submit would, for screens that save with a plain button (no <form>).
 * Each target is an element or an element id; a container checks every field inside it. Invalid fields
 * fire "invalid", so ValidationLayer marks them and shows the first one's message in the app's language.
 */
export function fieldsOk(...targets: (Element | string | null | undefined)[]): boolean {
  if (typeof document === "undefined") return true;
  let ok = true;
  for (const target of targets) {
    const root = typeof target === "string" ? document.getElementById(target) : target;
    if (!root) continue;
    const els: Checkable[] = root.matches("input,select,textarea") ? [root as Checkable] : Array.from(root.querySelectorAll<Checkable>("input,select,textarea"));
    for (const el of els) {
      if (el.disabled || el.type === "hidden") continue;
      if (!el.checkValidity()) ok = false;
    }
  }
  return ok;
}
