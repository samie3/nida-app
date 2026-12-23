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

